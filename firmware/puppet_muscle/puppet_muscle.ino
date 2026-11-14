// puppet_muscle: the Arduino Uno side of PuppetSoftware.
//
// Reads newline-terminated text commands at 115200 baud and drives four
// servos plus a 60-LED WS2812B strip. See src/puppet/output/protocol.py.
//
// HEAD, LARM and RARM are MG996Rs pulling strings on spools. JAW is an
// SG90-class micro servo inside the head that drives the jaw directly (no
// spool); its rest angle is "closed". A fourth MG996R is a spare and isn't
// connected.
//
//   HEAD:<0-180>  LARM:<0-180>  RARM:<0-180>  JAW:<0-180>
//   LED:<RRGGBB>
//   FX:FIZZLE | FX:RAINBOW | FX:FLASH <RRGGBB> | FX:OFF
//   PING                     -> PONG
//
// Prints READY after setup, ERR <line> for anything it can't parse, and
// WATCHDOG when commands stop arriving. The loop never blocks: no delay(),
// no String.

#include <Servo.h>
#include <FastLED.h>

// ---------------------------------------------------------------- pins
const uint8_t PIN_HEAD = 3;   // MG996R, head-tilt spool
const uint8_t PIN_LARM = 5;   // MG996R, left-arm spool
const uint8_t PIN_RARM = 9;   // MG996R, right-arm spool
const uint8_t PIN_JAW  = 10;  // SG90 micro servo, direct drive
const uint8_t PIN_LEDS = 6;
const uint8_t NUM_LEDS = 60;

// ---------------------------------------------------------------- rest angles
// Keep in sync with servos.<name>.rest in config/hardware.yaml
// (tools/calibrate.py prints these lines for you). REST_JAW must be the
// jaw's closed angle: the jaw starts closed on boot and the watchdog eases it
// back to closed.
const uint8_t REST_HEAD = 90;
const uint8_t REST_LARM = 20;
const uint8_t REST_RARM = 20;
const uint8_t REST_JAW  = 90;  // closed

// ---------------------------------------------------------------- timing / limits
const unsigned long WATCHDOG_MS  = 1500; // no valid line for this long -> ease to rest
const unsigned long EASE_STEP_MS = 20;   // watchdog easing: 1 degree per step (~50 deg/s)
const unsigned long FRAME_MS     = 33;   // LED frame interval (~30 fps)
const unsigned long FLASH_MS     = 120;  // FX:FLASH on/off half-period
const uint8_t       FLASH_COUNT  = 3;
const unsigned long FIZZLE_MS    = 1500;
const uint8_t       FIZZLE_SPARKS = NUM_LEDS / 10;  // new sparks per frame
const uint8_t BRIGHTNESS     = 102;      // ~40% of 255
const uint8_t DIM_BRIGHTNESS = 25;       // while the watchdog is tripped
const uint8_t LINE_MAX       = 32;       // longest accepted command line

// ---------------------------------------------------------------- servos
const uint8_t NUM_SERVOS = 4;
const char* const SERVO_NAMES[NUM_SERVOS] = {"HEAD", "LARM", "RARM", "JAW"};
const uint8_t SERVO_PINS[NUM_SERVOS] = {PIN_HEAD, PIN_LARM, PIN_RARM, PIN_JAW};
const uint8_t SERVO_REST[NUM_SERVOS] = {REST_HEAD, REST_LARM, REST_RARM, REST_JAW};
Servo servos[NUM_SERVOS];
uint8_t angles[NUM_SERVOS];  // last angle written to each servo

// ---------------------------------------------------------------- LEDs
enum Effect : uint8_t { FX_NONE, FX_FLASH, FX_FIZZLE, FX_RAINBOW };
CRGB leds[NUM_LEDS];         // frame being rendered
CRGB shown[NUM_LEDS];        // frame last sent to the strip
uint8_t shownBrightness = 0;
CRGB baseColor = CRGB::Black;
CRGB flashColor = CRGB::Black;
Effect effect = FX_NONE;
unsigned long effectStart = 0;
unsigned long lastFrame = 0;

// ---------------------------------------------------------------- serial / watchdog
char line[LINE_MAX + 1];
uint8_t lineLen = 0;
bool lineTooLong = false;
unsigned long lastValidMs = 0;
unsigned long lastEaseMs = 0;
bool watchdogTripped = true;  // nothing has talked to us yet; servos are at rest anyway

void setServo(uint8_t i, int angle) {
  angle = constrain(angle, 0, 180);
  if (angle != angles[i]) {
    angles[i] = angle;
    servos[i].write(angle);
  }
}

// ---------------------------------------------------------------- parsing helpers

// If s starts with prefix, return the rest of s; otherwise NULL.
const char* after(const char* s, const char* prefix) {
  size_t n = strlen(prefix);
  return strncmp(s, prefix, n) == 0 ? s + n : NULL;
}

// Parse exactly six hex digits (any case) and nothing else.
bool parseHex(const char* s, CRGB& out) {
  if (strlen(s) != 6) return false;
  for (uint8_t i = 0; i < 6; i++) {
    if (!isxdigit(s[i])) return false;
  }
  uint32_t v = strtoul(s, NULL, 16);
  out = CRGB((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF);
  return true;
}

// Parse a whole decimal integer; out-of-range values are clamped by setServo.
bool parseAngle(const char* s, int& out) {
  if (*s == '\0') return false;
  char* end;
  long v = strtol(s, &end, 10);
  if (*end != '\0') return false;
  out = constrain(v, -1, 181);  // keep it in int range; setServo does the real clamp
  return true;
}

void startEffect(Effect e) {
  effect = e;
  effectStart = millis();
}

// Apply one complete line. Returns false if it couldn't be parsed.
bool handleLine(const char* s) {
  const char* arg;
  int angle;

  if (strcmp(s, "PING") == 0) {
    Serial.println(F("PONG"));
    return true;
  }
  for (uint8_t i = 0; i < NUM_SERVOS; i++) {
    if ((arg = after(s, SERVO_NAMES[i])) && *arg == ':') {
      if (!parseAngle(arg + 1, angle)) return false;
      setServo(i, angle);
      return true;
    }
  }
  if ((arg = after(s, "LED:"))) {
    if (!parseHex(arg, baseColor)) return false;
    effect = FX_NONE;  // a solid color replaces any running effect
    return true;
  }
  if ((arg = after(s, "FX:"))) {
    if (strcmp(arg, "OFF") == 0)     { effect = FX_NONE; return true; }
    if (strcmp(arg, "RAINBOW") == 0) { startEffect(FX_RAINBOW); return true; }
    if (strcmp(arg, "FIZZLE") == 0)  { startEffect(FX_FIZZLE); return true; }
    if ((arg = after(arg, "FLASH "))) {
      if (!parseHex(arg, flashColor)) return false;
      startEffect(FX_FLASH);
      return true;
    }
  }
  return false;
}

// Read whatever has arrived, one char at a time, and handle complete lines.
void readSerial() {
  while (Serial.available() > 0) {
    char c = Serial.read();
    if (c == '\r') continue;  // tolerate CRLF from the Serial Monitor
    if (c != '\n') {
      if (lineLen < LINE_MAX) line[lineLen++] = c;
      else lineTooLong = true;
      continue;
    }
    line[lineLen] = '\0';
    if (lineLen > 0) {
      if (!lineTooLong && handleLine(line)) {
        lastValidMs = millis();
        watchdogTripped = false;
      } else {
        Serial.print(F("ERR "));
        Serial.println(line);
      }
    }
    lineLen = 0;
    lineTooLong = false;
  }
}

// No valid line for WATCHDOG_MS: walk every servo back to rest, 1 degree per step.
void updateWatchdog(unsigned long now) {
  if (!watchdogTripped && now - lastValidMs > WATCHDOG_MS) {
    watchdogTripped = true;
    Serial.println(F("WATCHDOG"));
  }
  if (!watchdogTripped || now - lastEaseMs < EASE_STEP_MS) return;
  lastEaseMs = now;
  for (uint8_t i = 0; i < NUM_SERVOS; i++) {
    if (angles[i] < SERVO_REST[i]) setServo(i, angles[i] + 1);
    else if (angles[i] > SERVO_REST[i]) setServo(i, angles[i] - 1);
  }
}

// Render one LED frame at most every FRAME_MS, and only push it to the strip
// if it differs from what's shown: FastLED.show() blocks interrupts (~30 us
// per LED, so ~1.8 ms for 60 LEDs), which makes the servos twitch if it runs
// constantly. This function is the only caller of show() after setup.
void updateLeds(unsigned long now) {
  if (now - lastFrame < FRAME_MS) return;
  lastFrame = now;
  unsigned long t = now - effectStart;

  switch (effect) {
    case FX_FLASH:
      if (t >= 2UL * FLASH_COUNT * FLASH_MS) {
        effect = FX_NONE;
        fill_solid(leds, NUM_LEDS, baseColor);
      } else {
        fill_solid(leds, NUM_LEDS, (t / FLASH_MS) % 2 == 0 ? flashColor : CRGB::Black);
      }
      break;
    case FX_FIZZLE:
      if (t >= FIZZLE_MS) {
        effect = FX_NONE;
        fill_solid(leds, NUM_LEDS, baseColor);
      } else {
        // Fading sparks in the base color (white if the base is off).
        fadeToBlackBy(leds, NUM_LEDS, 60);
        CRGB spark = baseColor;
        if (!spark) spark = CRGB::White;
        for (uint8_t k = 0; k < FIZZLE_SPARKS; k++) leds[random8(NUM_LEDS)] = spark;
      }
      break;
    case FX_RAINBOW:
      fill_rainbow(leds, NUM_LEDS, (now / 10) & 0xFF, 255 / NUM_LEDS);
      break;
    default:
      fill_solid(leds, NUM_LEDS, baseColor);
  }

  uint8_t brightness = watchdogTripped ? DIM_BRIGHTNESS : BRIGHTNESS;
  if (brightness != shownBrightness || memcmp(leds, shown, sizeof(leds)) != 0) {
    memcpy(shown, leds, sizeof(leds));
    shownBrightness = brightness;
    FastLED.setBrightness(brightness);
    FastLED.show();
  }
}

void setup() {
  // Write the rest angle before attach() so the first pulse is already at
  // rest instead of the library's default 90.
  for (uint8_t i = 0; i < NUM_SERVOS; i++) {
    angles[i] = SERVO_REST[i];
    servos[i].write(SERVO_REST[i]);
    servos[i].attach(SERVO_PINS[i]);
  }

  // Works the same with no strip connected: show() just clocks out data.
  FastLED.addLeds<WS2812B, PIN_LEDS, GRB>(leds, NUM_LEDS);
  FastLED.setBrightness(DIM_BRIGHTNESS);
  FastLED.clear(true);

  Serial.begin(115200);
  Serial.println(F("READY"));
}

void loop() {
  readSerial();
  unsigned long now = millis();  // after readSerial, so now >= lastValidMs
  updateWatchdog(now);
  updateLeds(now);
}

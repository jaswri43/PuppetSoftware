// puppet_muscle: the Arduino Uno side of PuppetSoftware.
//
// Reads newline-terminated text commands at 115200 baud and drives five
// servos plus a 60-LED WS2812B strip. See src/puppet/output/protocol.py.
//
// LEAR and REAR are micro servos on the roof, each pulling a string tied to
// one of the puppet's ears: together they raise and tilt the head (the
// laptop does the mixing). LARM and RARM are MG996Rs pulling strings on
// spools. JAW is an SG90-class micro servo inside the head that drives the
// jaw directly (no spool); its rest angle is "closed". The other two MG996Rs
// are spares and aren't connected.
//
//   LEAR:<0-180>  REAR:<0-180>  LARM:<0-180>  RARM:<0-180>  JAW:<0-180>
//   LED:<RRGGBB>
//   FX:FIZZLE | FX:RAINBOW | FX:FLASH <RRGGBB> | FX:OFF
//   PING                     -> PONG
//
// Prints READY after setup, ERR <line> for anything it can't parse (or that
// may have lost bytes, see flushLeds), and WATCHDOG when commands stop
// arriving. The loop never blocks: no delay(), no String.

#include <Servo.h>
#include <FastLED.h>

// ---------------------------------------------------------------- pins
// Servo pins match the puppet as wired (the ears are the other way round
// from the wiring team's bench test sketch).
const uint8_t PIN_LEAR = 10;  // micro servo, string to the left ear
const uint8_t PIN_REAR = 9;   // micro servo, string to the right ear (mounted mirrored)
const uint8_t PIN_JAW  = 11;  // micro servo, direct drive
const uint8_t PIN_LARM = 12;  // MG996R, left-arm spool
const uint8_t PIN_RARM = 13;  // MG996R, right-arm spool (mounted mirrored). D13 is
                              // also the onboard LED, which the bootloader blinks on
                              // reset, so this arm may twitch once at startup.
const uint8_t PIN_LEDS = 6;   // WS2812B data, through a 330 ohm resistor
const uint8_t NUM_LEDS = 60;
const uint8_t NUM_SERVOS = 5;

// ---------------------------------------------------------------- rest angles
// Keep in sync with servos.<name>.rest in config/hardware.yaml
// (tools/calibrate.py prints these lines for you). REST_JAW must be the
// jaw's closed angle: the jaw starts closed on boot and the watchdog eases it
// back to closed.
const uint8_t REST_LEAR = 0;
const uint8_t REST_REAR = 180;  // mirrored: slack is 180
const uint8_t REST_LARM = 0;
const uint8_t REST_RARM = 180;  // mirrored: slack is 180
const uint8_t REST_JAW  = 90;   // closed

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

// ---------------------------------------------------------------- LED / servo timing
// FastLED.show() turns interrupts off for ~30 us per LED. That can stretch a
// servo pulse (a twitch) and drop serial bytes. The Servo library (AVR,
// Timer1, prescaler 8) restarts TCNT1 at 0 at the start of each 20 ms frame
// and then pulses the servos one after another, at most 2400 us each, so
// after SERVO_PULSES_END_US nothing is pulsing until the next frame. show()
// only runs in that gap.
const uint16_t SERVO_FRAME_US      = 20000;                   // Servo's REFRESH_INTERVAL
const uint16_t SERVO_PULSES_END_US = NUM_SERVOS * 2400 + 400; // last pulse has ended by now
const uint16_t SHOW_US             = NUM_LEDS * 30 + 300;     // show() plus margin
const uint8_t  TIMER1_TICKS_PER_US = F_CPU / 8000000UL;
static_assert(SERVO_PULSES_END_US + SHOW_US <= SERVO_FRAME_US,
              "LED strip too long to update between servo frames");

// ---------------------------------------------------------------- servos
const char* const SERVO_NAMES[NUM_SERVOS] = {"LEAR", "REAR", "LARM", "RARM", "JAW"};
const uint8_t SERVO_PINS[NUM_SERVOS] = {PIN_LEAR, PIN_REAR, PIN_LARM, PIN_RARM, PIN_JAW};
const uint8_t SERVO_REST[NUM_SERVOS] = {REST_LEAR, REST_REAR, REST_LARM, REST_RARM, REST_JAW};
Servo servos[NUM_SERVOS];
uint8_t angles[NUM_SERVOS];  // last angle written to each servo

// ---------------------------------------------------------------- LEDs
enum Effect : uint8_t { FX_NONE, FX_FLASH, FX_FIZZLE, FX_RAINBOW };
CRGB leds[NUM_LEDS];         // frame being rendered
CRGB shown[NUM_LEDS];        // frame last sent to the strip
uint8_t frameBrightness = 0; // brightness for the rendered frame
uint8_t shownBrightness = 0;
bool ledsDirty = false;      // rendered frame differs from the strip; waiting for a servo gap
CRGB baseColor = CRGB::Black;
CRGB flashColor = CRGB::Black;
Effect effect = FX_NONE;
unsigned long effectStart = 0;
unsigned long lastFrame = 0;

// ---------------------------------------------------------------- serial / watchdog
char line[LINE_MAX + 1];
uint8_t lineLen = 0;
bool lineTooLong = false;
bool lineDamaged = false;    // bytes of this line may have been lost during show()
bool rxGapPending = false;   // show() ran while bytes were arriving...
int rxGapAt = 0;             // ...and the gap comes after this many more buffered bytes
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
    if (rxGapPending) {
      // The next byte is the first one after a possible gap: whatever line it
      // belongs to may be missing bytes (even its newline), so don't trust it.
      if (rxGapAt == 0) {
        lineDamaged = true;
        rxGapPending = false;
      } else {
        rxGapAt--;
      }
    }
    char c = Serial.read();
    if (c == '\r') continue;  // tolerate CRLF from the Serial Monitor
    if (c != '\n') {
      if (lineLen < LINE_MAX) line[lineLen++] = c;
      else lineTooLong = true;
      continue;
    }
    line[lineLen] = '\0';
    if (lineLen > 0) {
      if (!lineTooLong && !lineDamaged && handleLine(line)) {
        lastValidMs = millis();
        watchdogTripped = false;
      } else {
        Serial.print(F("ERR "));
        Serial.println(line);
      }
    }
    lineLen = 0;
    lineTooLong = false;
    lineDamaged = false;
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

// Render one LED frame at most every FRAME_MS and mark it for flushLeds() if
// it differs from what's shown. FastLED.show() blocks interrupts (~1.8 ms for
// 60 LEDs), so it should run as rarely as possible.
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

  frameBrightness = watchdogTripped ? DIM_BRIGHTNESS : BRIGHTNESS;
  ledsDirty = frameBrightness != shownBrightness || memcmp(leds, shown, sizeof(leds)) != 0;
}

// True when no servo pulse is running and none starts for at least SHOW_US.
bool inServoGap() {
  noInterrupts();  // 16-bit timer reads aren't atomic
  uint16_t ticks = TCNT1;
  interrupts();
  uint16_t us = ticks / TIMER1_TICKS_PER_US;
  return us >= SERVO_PULSES_END_US && us + SHOW_US <= SERVO_FRAME_US;
}

// Push a pending frame to the strip, but only between servo pulses, so
// show() can't stretch one (waits at most one 20 ms servo frame). This is
// the only caller of show() after setup.
//
// Serial bytes that arrive during show() can be lost, and a line with bytes
// missing can still parse ("LEAR:120\nLARM:45" -> "LEAR:15"). If anything
// arrived, readSerial() discards the line spanning the gap with ERR; the
// laptop re-sends servo angles and the LED color periodically.
void flushLeds() {
  if (!ledsDirty || !inServoGap()) return;
  ledsDirty = false;
  memcpy(shown, leds, sizeof(leds));
  shownBrightness = frameBrightness;
  FastLED.setBrightness(frameBrightness);
  int before = Serial.available();
  FastLED.show();
  if (Serial.available() > before && !rxGapPending) {
    rxGapPending = true;
    rxGapAt = before;
  }
}

void setup() {
  // LEDs first: clear(true) calls show(), which would stretch a servo pulse
  // if the servos were already running.
  // Works the same with no strip connected: show() just clocks out data.
  FastLED.addLeds<WS2812B, PIN_LEDS, GRB>(leds, NUM_LEDS);
  FastLED.setBrightness(DIM_BRIGHTNESS);
  FastLED.clear(true);

  // Write the rest angle before attach() so the first pulse is already at
  // rest instead of the library's default 90.
  for (uint8_t i = 0; i < NUM_SERVOS; i++) {
    angles[i] = SERVO_REST[i];
    servos[i].write(SERVO_REST[i]);
    servos[i].attach(SERVO_PINS[i]);
  }

  Serial.begin(115200);
  Serial.println(F("READY"));
}

void loop() {
  readSerial();
  unsigned long now = millis();  // after readSerial, so now >= lastValidMs
  updateWatchdog(now);
  updateLeds(now);
  flushLeds();
}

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
//   FX:FIZZLE | FX:RAINBOW | FX:FLASH <RRGGBB> | FX:FADE <RRGGBB> | FX:FADETO <RRGGBB>
//   FX:FADEAMBIENT <RRGGBB> | FX:CANDLE <RRGGBB> | FX:CANDLEOUT <RRGGBB>
//   FX:CANDLEIN <RRGGBB> | FX:SOLID <RRGGBB> | FX:EDGEOUT <RRGGBB> | FX:BATTLE | FX:MOON
//   FX:LIGHTNING <RRGGBB> | FX:AMBIENT <RRGGBB> | FX:SWEEP <RRGGBB> | FX:OFF
//   PING                     -> PONG
//
// The laptop prefixes commands with @<id>; accepted commands receive ACK <id>.
// Repeated IDs are acknowledged without applying the command twice. The board
// also prints READY, ERR <line>, and WATCHDOG. No delay(), no String.

#include <Servo.h>
#include <FastLED.h>

// ---------------------------------------------------------------- pins
// Servo pins match the puppet as wired (the ears are the other way round
// from the wiring team's bench test sketch).
const uint8_t PIN_LEAR = 10;  // micro servo, string to the left ear (mounted mirrored)
const uint8_t PIN_REAR = 9;   // micro servo, string to the right ear
const uint8_t PIN_JAW  = 11;  // micro servo, direct drive
const uint8_t PIN_LARM = 12;  // MG996R, left-arm spool
const uint8_t PIN_RARM = 13;  // MG996R, right-arm spool (mounted mirrored). D13 is
                              // also the onboard LED, which the bootloader blinks on
                              // reset, so this arm may twitch once at startup.
const uint8_t PIN_LEDS = 6;   // WS2812B data, through a 330 ohm resistor
const uint8_t NUM_LEDS = 60;
const uint8_t CENTER_LED_INDEX = 27; // the 28th physical LED
const uint8_t NUM_SERVOS = 5;
static_assert(CENTER_LED_INDEX < NUM_LEDS, "center LED must be on the strip");

// ---------------------------------------------------------------- rest angles
// Keep in sync with servos.<name>.rest in config/hardware.yaml
// (tools/calibrate.py prints these lines for you). REST_JAW must be the
// jaw's closed angle: the jaw starts closed on boot and the watchdog eases it
// back to closed.
const uint8_t REST_LEAR = 130;
const uint8_t REST_REAR = 40;
const uint8_t REST_LARM = 15;
const uint8_t REST_RARM = 170;
const uint8_t REST_JAW  = 90;

// ---------------------------------------------------------------- timing / limits
const unsigned long WATCHDOG_MS  = 1500; // no valid line for this long -> ease to rest
const unsigned long EASE_STEP_MS = 20;   // watchdog easing: 1 degree per step (~50 deg/s)
const unsigned long FRAME_MS     = 33;   // LED frame interval (~30 fps)
const unsigned long FLASH_MS     = 120;  // FX:FLASH on/off half-period
const uint8_t       FLASH_COUNT  = 3;
const unsigned long LIGHTNING_MS = 360;
const unsigned long AMBIENT_FADE_MS = 2500;
const unsigned long FADE_TO_MS = 1000;
const unsigned long FADE_TO_AMBIENT_MS = 3000;
const unsigned long EDGEOUT_MS = 8000;
const unsigned long CANDLE_FADE_IN_MS = 1000;
const unsigned long CANDLE_OUT_SWEEP_MS = 5000;
const unsigned long CANDLE_CENTER_FADE_MS = 1500;
const unsigned long CANDLE_OUT_MS = CANDLE_OUT_SWEEP_MS + CANDLE_CENTER_FADE_MS;
const unsigned long CANDLE_IN_MS = 2000;
const unsigned long BATTLE_FADE_IN_MS = 350;
const unsigned long BATTLE_PHASE_STEP_MS = 26; // a full push-and-return cycle takes about 6.7 s
const unsigned long MOON_STEP_MS = 300;   // one LED per step; one lap takes about 18 s
const unsigned long SWEEP_STEP_MS = 120;  // one LED per step; one lap takes about 7 s
const unsigned long AMBIENT_PATCH_STEP_MS = 500;  // one LED per step; one lap takes about 30 s
const uint8_t MOON_PATCH_CORE_WIDTH = 3;
const uint8_t MOON_PATCH_FADE_WIDTH = 1;
const uint8_t AMBIENT_PATCH_CORE_WIDTH = 20;
const uint8_t AMBIENT_PATCH_FADE_WIDTH = 20;
const uint8_t EDGEOUT_FADE_WIDTH = 4;
const uint8_t BATTLE_FRONT_WIDTH = 6;
const uint8_t BATTLE_PUSH_RANGE = CENTER_LED_INDEX - 5;
const unsigned long FIZZLE_MS    = 1500;
const uint8_t       FIZZLE_SPARKS = NUM_LEDS / 10;  // new sparks per frame
const uint8_t BRIGHTNESS     = 102;      // ~40% of 255
const uint8_t AMBIENT_BRIGHTNESS = 64;   // 25% for the demo scene's blue fill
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
const uint16_t SERIAL_QUIET_US     = SHOW_US + 1000;          // avoid dropping UART bytes during show()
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
enum Effect : uint8_t {
  FX_NONE, FX_FLASH, FX_FADE, FX_FADETO, FX_FADEAMBIENT, FX_CANDLE, FX_CANDLEOUT, FX_CANDLEIN,
  FX_EDGEOUT, FX_BATTLE, FX_FIZZLE, FX_RAINBOW, FX_MOON, FX_LIGHTNING, FX_AMBIENT, FX_SWEEP
};
CRGB leds[NUM_LEDS];         // frame being rendered
CRGB shown[NUM_LEDS];        // frame last sent to the strip
CRGB fadeFrom[NUM_LEDS];
uint8_t frameBrightness = 0; // brightness for the rendered frame
uint8_t fadeBrightnessStart = 0;
uint8_t shownBrightness = 0;
bool ledsDirty = false;      // rendered frame differs from the strip; waiting for a servo gap
CRGB baseColor = CRGB::Black;
CRGB effectColor = CRGB::Black;
Effect effect = FX_NONE;
bool flashReturnsAmbient = false;
unsigned long effectStart = 0;
unsigned long lastFrame = 0;

// ---------------------------------------------------------------- serial / watchdog
char line[LINE_MAX + 1];
uint8_t lineLen = 0;
bool lineTooLong = false;
bool lineDamaged = false;    // bytes of this line may have been lost during show()
bool rxGapPending = false;   // show() ran while bytes were arriving...
int rxGapAt = 0;             // ...and the gap comes after this many more buffered bytes
const uint8_t SEEN_SEQUENCE_COUNT = 96;
uint16_t seenSequences[SEEN_SEQUENCE_COUNT] = {0};
uint8_t seenSequenceValid[(SEEN_SEQUENCE_COUNT + 7) / 8] = {0};
uint8_t nextSeenSequence = 0;
unsigned long lastValidMs = 0;
unsigned long lastRxByteUs = 0;
unsigned long lastEaseMs = 0;
bool watchdogTripped = true;  // nothing has talked to us yet; servos are at rest anyway

void setServo(uint8_t i, int angle) {
  angle = constrain(angle, 0, 180);
  if (angle != angles[i]) {
    angles[i] = angle;
    servos[i].write(angle);
  }
}

bool sequenceSeen(uint16_t sequence) {
  for (uint8_t i = 0; i < SEEN_SEQUENCE_COUNT; i++) {
    uint8_t mask = (uint8_t)(1U << (i % 8));
    if ((seenSequenceValid[i / 8] & mask) && seenSequences[i] == sequence) return true;
  }
  return false;
}

void rememberSequence(uint16_t sequence) {
  seenSequences[nextSeenSequence] = sequence;
  seenSequenceValid[nextSeenSequence / 8] |= (uint8_t)(1U << (nextSeenSequence % 8));
  nextSeenSequence = (nextSeenSequence + 1) % SEEN_SEQUENCE_COUNT;
}

void acknowledgeSequence(uint16_t sequence) {
  Serial.print(F("ACK "));
  Serial.println(sequence);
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
  lastFrame = effectStart - FRAME_MS;
}

void startFade(Effect e) {
  memcpy(fadeFrom, leds, sizeof(leds));
  fadeBrightnessStart = frameBrightness;
  startEffect(e);
}

CRGB ambientPixel(uint8_t i, unsigned long now, CRGB color) {
  const float center = (now % (AMBIENT_PATCH_STEP_MS * NUM_LEDS))
                     / (float)AMBIENT_PATCH_STEP_MS;
  const CRGB darkBlue(0, 0, 70);
  const float coreRadius = AMBIENT_PATCH_CORE_WIDTH / 2.0;
  const float fadeRadius = coreRadius + AMBIENT_PATCH_FADE_WIDTH;
  float distance = (float)i - center;
  if (distance < 0.0) distance = -distance;
  if (distance > NUM_LEDS / 2.0) distance = NUM_LEDS - distance;
  float amount = distance <= coreRadius ? 1.0 : (fadeRadius - distance) / AMBIENT_PATCH_FADE_WIDTH;
  if (amount < 0.0) amount = 0.0;
  return blend(color, darkBlue, (uint8_t)(amount * 255));
}

CRGB candlePixel(uint8_t i, unsigned long now, CRGB color) {
  const uint8_t heat = 72 + scale8(sin8(now / 19 + i * 31), 105)
                            + scale8(sin8(now / 4 + i * 67), 78);
  const uint8_t flicker = 112 + scale8(sin8(now / 11 + i * 47), 90)
                               + scale8(sin8(now / 3 + i * 83), 53);
  CRGB flame = blend(CRGB(75, 12, 0), color, heat);
  flame.nscale8_video(flicker);
  return flame;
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
  const char* fxArg = after(s, "FX:");
  if (fxArg != NULL) {
    const char* colorArg;
    if (strcmp(fxArg, "OFF") == 0)     { effect = FX_NONE; return true; }
    if (strcmp(fxArg, "RAINBOW") == 0) { startEffect(FX_RAINBOW); return true; }
    if (strcmp(fxArg, "FIZZLE") == 0)  { startEffect(FX_FIZZLE); return true; }
    if (strcmp(fxArg, "BATTLE") == 0)  { startEffect(FX_BATTLE); return true; }
    if (strcmp(fxArg, "MOON") == 0)    { startEffect(FX_MOON); return true; }
    if ((colorArg = after(fxArg, "SOLID "))) {
      if (!parseHex(colorArg, effectColor)) return false;
      baseColor = effectColor;
      effect = FX_NONE;
      return true;
    }
    if ((colorArg = after(fxArg, "LIGHTNING "))) {
      if (!parseHex(colorArg, effectColor)) return false;
      baseColor = effectColor;
      startEffect(FX_LIGHTNING);
      return true;
    }
    if ((colorArg = after(fxArg, "AMBIENT "))) {
      if (!parseHex(colorArg, effectColor)) return false;
      baseColor = effectColor;
      startEffect(FX_AMBIENT);
      return true;
    }
    if ((colorArg = after(fxArg, "FLASH "))) {
      if (!parseHex(colorArg, effectColor)) return false;
      flashReturnsAmbient = effect == FX_AMBIENT;
      startEffect(FX_FLASH);
      return true;
    }
    if ((colorArg = after(fxArg, "FADE "))) {
      if (!parseHex(colorArg, effectColor)) return false;
      startEffect(FX_FADE);
      return true;
    }
    if ((colorArg = after(fxArg, "FADETO "))) {
      if (!parseHex(colorArg, effectColor)) return false;
      startFade(FX_FADETO);
      return true;
    }
    if ((colorArg = after(fxArg, "FADEAMBIENT "))) {
      if (!parseHex(colorArg, effectColor)) return false;
      startFade(FX_FADEAMBIENT);
      return true;
    }
    if ((colorArg = after(fxArg, "CANDLE "))) {
      if (!parseHex(colorArg, effectColor)) return false;
      startFade(FX_CANDLE);
      return true;
    }
    if ((colorArg = after(fxArg, "CANDLEOUT "))) {
      if (!parseHex(colorArg, effectColor)) return false;
      baseColor = effectColor;
      startEffect(FX_CANDLEOUT);
      return true;
    }
    if ((colorArg = after(fxArg, "CANDLEIN "))) {
      if (!parseHex(colorArg, effectColor)) return false;
      startEffect(FX_CANDLEIN);
      return true;
    }
    if ((colorArg = after(fxArg, "EDGEOUT "))) {
      if (!parseHex(colorArg, effectColor)) return false;
      baseColor = effectColor;
      startEffect(FX_EDGEOUT);
      return true;
    }
    if ((colorArg = after(fxArg, "SWEEP "))) {
      if (!parseHex(colorArg, effectColor)) return false;
      startEffect(FX_SWEEP);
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
    lastRxByteUs = micros();
    if (c == '\r') continue;  // tolerate CRLF from the Serial Monitor
    if (c != '\n') {
      if (lineLen < LINE_MAX) line[lineLen++] = c;
      else lineTooLong = true;
      continue;
    }
    line[lineLen] = '\0';
    if (lineLen > 0) {
      char* command = line;
      bool sequenced = line[0] == '@';
      bool sequenceValid = true;
      uint16_t sequence = 0;
      if (sequenced) {
        char* digits = line + 1;
        char* end;
        unsigned long parsed = strtoul(digits, &end, 10);
        sequenceValid = end != digits && *end == ' ' && parsed <= 65535;
        if (sequenceValid) {
          sequence = (uint16_t)parsed;
          command = end + 1;
        }
      }
      bool duplicate = sequenced && sequenceValid && sequenceSeen(sequence);
      bool accepted = !lineTooLong && !lineDamaged && sequenceValid
                   && (duplicate || handleLine(command));
      if (accepted) {
        lastValidMs = millis();
        watchdogTripped = false;
        if (sequenced) {
          if (!duplicate) rememberSequence(sequence);
          acknowledgeSequence(sequence);
        }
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
        if (flashReturnsAmbient) {
          effect = FX_AMBIENT;
          effectColor = baseColor;
          for (uint8_t i = 0; i < NUM_LEDS; i++) leds[i] = ambientPixel(i, now, effectColor);
        } else {
          effect = FX_NONE;
          fill_solid(leds, NUM_LEDS, baseColor);
        }
        flashReturnsAmbient = false;
      } else {
        fill_solid(leds, NUM_LEDS, (t / FLASH_MS) % 2 == 0 ? effectColor : CRGB::Black);
      }
      break;
    case FX_FADE:
      if (t >= AMBIENT_FADE_MS) {
        effect = FX_AMBIENT;
        effectColor = baseColor;
        fill_solid(leds, NUM_LEDS, baseColor);
      } else {
        CRGB color = blend(effectColor, baseColor, (uint8_t)(t * 255UL / AMBIENT_FADE_MS));
        fill_solid(leds, NUM_LEDS, color);
      }
      break;
    case FX_FADETO:
      if (t >= FADE_TO_MS) {
        effect = FX_NONE;
        baseColor = effectColor;
        fill_solid(leds, NUM_LEDS, baseColor);
      } else {
        const uint8_t amount = (uint8_t)(t * 255UL / FADE_TO_MS);
        for (uint8_t i = 0; i < NUM_LEDS; i++) leds[i] = blend(fadeFrom[i], effectColor, amount);
      }
      break;
    case FX_FADEAMBIENT:
      {
        const uint8_t amount = t >= FADE_TO_AMBIENT_MS
                             ? 255 : (uint8_t)(t * 255UL / FADE_TO_AMBIENT_MS);
        if (t >= FADE_TO_AMBIENT_MS) {
          effect = FX_AMBIENT;
          baseColor = effectColor;
        }
        for (uint8_t i = 0; i < NUM_LEDS; i++) {
          leds[i] = blend(fadeFrom[i], ambientPixel(i, now, effectColor), amount);
        }
      }
      break;
    case FX_CANDLE:
      {
        const uint8_t amount = t >= CANDLE_FADE_IN_MS
                             ? 255 : (uint8_t)(t * 255UL / CANDLE_FADE_IN_MS);
        for (uint8_t i = 0; i < NUM_LEDS; i++) {
          leds[i] = blend(fadeFrom[i], candlePixel(i, now, effectColor), amount);
        }
      }
      break;
    case FX_CANDLEOUT:
      if (t >= CANDLE_OUT_MS) {
        effect = FX_NONE;
        baseColor = CRGB::Black;
        fill_solid(leds, NUM_LEDS, CRGB::Black);
      } else {
        const uint8_t center = CENTER_LED_INDEX;
        for (uint8_t i = 0; i < NUM_LEDS; i++) {
          CRGB flame = candlePixel(i, now, effectColor);
          if (t < CANDLE_OUT_SWEEP_MS) {
            if (i == center) {
              leds[i] = flame;
            } else {
              const float front = t * (NUM_LEDS / 2.0 + EDGEOUT_FADE_WIDTH)
                                / CANDLE_OUT_SWEEP_MS - EDGEOUT_FADE_WIDTH;
              uint8_t distance = min(i, NUM_LEDS - 1 - i);
              float darkness = (front + EDGEOUT_FADE_WIDTH - distance) / EDGEOUT_FADE_WIDTH;
              if (darkness < 0.0) darkness = 0.0;
              if (darkness > 1.0) darkness = 1.0;
              leds[i] = blend(flame, CRGB::Black, (uint8_t)(darkness * 255));
            }
          } else if (i == center) {
            const uint8_t darkness = (uint8_t)((t - CANDLE_OUT_SWEEP_MS) * 255UL
                                                / CANDLE_CENTER_FADE_MS);
            leds[i] = blend(flame, CRGB::Black, darkness);
          } else {
            leds[i] = CRGB::Black;
          }
        }
      }
      break;
    case FX_CANDLEIN:
      if (t >= CANDLE_IN_MS) {
        effect = FX_NONE;
        baseColor = effectColor;
        fill_solid(leds, NUM_LEDS, baseColor);
      } else {
        const float front = t * (NUM_LEDS / 2.0 + EDGEOUT_FADE_WIDTH) / CANDLE_IN_MS;
        const uint8_t center = CENTER_LED_INDEX;
        for (uint8_t i = 0; i < NUM_LEDS; i++) {
          int16_t distance = (int16_t)i - center;
          if (distance < 0) distance = -distance;
          float amount = (front - distance) / EDGEOUT_FADE_WIDTH;
          if (amount < 0.0) amount = 0.0;
          if (amount > 1.0) amount = 1.0;
          leds[i] = blend(CRGB::Black, candlePixel(i, now, effectColor), (uint8_t)(amount * 255));
        }
      }
      break;
    case FX_EDGEOUT:
      if (t >= EDGEOUT_MS) {
        effect = FX_NONE;
        baseColor = CRGB::Black;
        fill_solid(leds, NUM_LEDS, CRGB::Black);
      } else {
        for (uint8_t i = 0; i < NUM_LEDS; i++) {
          const bool leftOfCenter = i <= CENTER_LED_INDEX;
          const uint8_t distance = leftOfCenter ? i : NUM_LEDS - 1 - i;
          const uint8_t sideLength = leftOfCenter
                                   ? CENTER_LED_INDEX : NUM_LEDS - 1 - CENTER_LED_INDEX;
          const float front = t * sideLength / (float)EDGEOUT_MS;
          float darkness = (front + EDGEOUT_FADE_WIDTH - distance) / EDGEOUT_FADE_WIDTH;
          if (darkness < 0.0) darkness = 0.0;
          if (darkness > 1.0) darkness = 1.0;
          leds[i] = blend(effectColor, CRGB::Black, (uint8_t)(darkness * 255));
        }
      }
      break;
    case FX_BATTLE:
      {
        const uint8_t reveal = t >= BATTLE_FADE_IN_MS
                             ? 255 : (uint8_t)(t * 255UL / BATTLE_FADE_IN_MS);
        const int16_t push = (int16_t)sin8(t / BATTLE_PHASE_STEP_MS) - 128;
        const int16_t surge = (int16_t)sin8(t / 9) - 128;
        const int16_t pushRange = BATTLE_PUSH_RANGE + surge * 2 / 128;
        const float boundary = CENTER_LED_INDEX
                             + push * pushRange / 128.0;
        const CRGB green(30, 205, 48);
        const CRGB purple(132, 32, 205);
        const CRGB clash(190, 135, 255);
        for (uint8_t i = 0; i < NUM_LEDS; i++) {
          float blendAmount = ((float)i - boundary + BATTLE_FRONT_WIDTH / 2.0)
                            / BATTLE_FRONT_WIDTH;
          if (blendAmount < 0.0) blendAmount = 0.0;
          if (blendAmount > 1.0) blendAmount = 1.0;
          CRGB color = blend(green, purple, (uint8_t)(blendAmount * 255));
          if (blendAmount > 0.0 && blendAmount < 1.0) {
            const float centerDistance = 2.0 * blendAmount - 1.0;
            const float glow = 1.0 - (centerDistance < 0.0 ? -centerDistance : centerDistance);
            color = blend(color, clash, (uint8_t)(glow * 80));
          }
          leds[i] = blend(CRGB::Black, color, reveal);
        }
      }
      break;
    case FX_LIGHTNING:
      if (t >= LIGHTNING_MS) {
        effect = FX_AMBIENT;
        effectColor = baseColor;
        fill_solid(leds, NUM_LEDS, effectColor);
      } else {
        bool flash = (t < 100) || (t >= 150 && t < 250);
        if (!flash) {
          fill_solid(leds, NUM_LEDS, CRGB::Black);
        } else {
          fill_solid(leds, NUM_LEDS, CRGB::White);
        }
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
    case FX_MOON:
      {
        const float center = (now % (MOON_STEP_MS * NUM_LEDS)) / (float)MOON_STEP_MS;
        const float coreRadius = MOON_PATCH_CORE_WIDTH / 2.0;
        const float fadeRadius = coreRadius + MOON_PATCH_FADE_WIDTH;
        for (uint8_t i = 0; i < NUM_LEDS; i++) {
          float distance = (float)i - center;
          if (distance < 0.0) distance = -distance;
          if (distance > NUM_LEDS / 2.0) distance = NUM_LEDS - distance;
          float amount = distance <= coreRadius ? 1.0 : (fadeRadius - distance) / MOON_PATCH_FADE_WIDTH;
          if (amount < 0.0) amount = 0.0;
          leds[i] = CRGB(0, 0, (uint8_t)(70 * amount));
        }
      }
      break;
    case FX_AMBIENT:
      for (uint8_t i = 0; i < NUM_LEDS; i++) leds[i] = ambientPixel(i, now, effectColor);
      break;
    case FX_SWEEP:
      for (uint8_t i = 0; i < NUM_LEDS; i++) {
        uint8_t center = (now / SWEEP_STEP_MS) % NUM_LEDS;
        uint8_t distance = min((i + NUM_LEDS - center) % NUM_LEDS, (center + NUM_LEDS - i) % NUM_LEDS);
        uint8_t highlight = distance == 0 ? 160 : distance == 1 ? 110 : distance == 2 ? 60 : distance == 3 ? 25 : 0;
        leds[i] = blend(effectColor, CRGB::White, highlight);
      }
      break;
    default:
      fill_solid(leds, NUM_LEDS, baseColor);
  }

  if (watchdogTripped) {
    frameBrightness = DIM_BRIGHTNESS;
  } else if (effect == FX_FADETO || effect == FX_FADEAMBIENT) {
    const uint8_t target = effect == FX_FADETO ? BRIGHTNESS : AMBIENT_BRIGHTNESS;
    const unsigned long duration = effect == FX_FADETO ? FADE_TO_MS : FADE_TO_AMBIENT_MS;
    const uint8_t amount = t >= duration ? 255 : (uint8_t)(t * 255UL / duration);
    frameBrightness = (uint8_t)(((uint16_t)fadeBrightnessStart * (255 - amount)
                                 + (uint16_t)target * amount) / 255);
  } else if (effect == FX_CANDLE && t < CANDLE_FADE_IN_MS) {
    const uint8_t amount = (uint8_t)(t * 255UL / CANDLE_FADE_IN_MS);
    frameBrightness = (uint8_t)(((uint16_t)fadeBrightnessStart * (255 - amount)
                                 + (uint16_t)BRIGHTNESS * amount) / 255);
  } else {
    frameBrightness = (effect == FX_AMBIENT || effect == FX_FADE)
                      ? AMBIENT_BRIGHTNESS : BRIGHTNESS;
  }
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
// laptop retries any command that doesn't receive its sequence ACK.
void flushLeds() {
  unsigned long nowUs = micros();
  if (!ledsDirty || lineLen > 0 || rxGapPending || Serial.available() > 0
      || nowUs - lastRxByteUs < SERIAL_QUIET_US || !inServoGap()) return;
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

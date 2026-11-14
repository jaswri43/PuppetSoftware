# PuppetSoftware

Laptop "brain" for a marionette-style animatronic in a ride queue. A webcam
watches guests; MediaPipe pose detection drives presence tracking and gesture
classification; events turn into simple text commands sent over USB serial to
an Arduino that pulls three strings (head, left arm, right arm), opens and
closes the jaw with a micro servo in the head, and runs a 60-LED WS2812B strip.

**Milestone 1** runs entirely on the laptop: webcam → pose → presence +
gestures → events → temporary reaction mapper → rig → **mock** serial backend,
with a debug overlay showing exactly what would be sent.

```
camera ─► pose (worker thread) ─► presence ─┐
                                 gestures ──┴► events ─► reactions ─► rig ─► backend (mock | serial)
```

## Setup

Python 3.11 or 3.12 (developed on 3.11.9 with mediapipe 1.0.1).

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate      macOS/Linux:  source .venv/bin/activate
pip install -e ".[dev]"
python tools/download_model.py               # models/pose_landmarker_full.task
python tools/download_model.py --variant lite  # optional, faster
```

`models/` and `logs/` are gitignored.

## Running

```bash
python -m puppet                          # default webcam, mock backend, debug window
python -m puppet --source 1               # another webcam
python -m puppet --source clips/wave.mp4  # recorded clip (loops)
python -m puppet --no-window              # headless; Ctrl+C to quit
python -m puppet --backend serial              # real Arduino (see Hardware bring-up)
python -m puppet --backend serial --port COM3   # ...on a specific port
```

Video files loop and use their own timeline (frame index / fps), and every
processed frame goes through the logic, so the same clip produces the same
events every run. Record a few clips of each gesture and use them to tune
thresholds.

Every command line is validated and logged to the console and
`logs/serial_<timestamp>.log`. Invalid lines are logged as errors and never sent.

### Debug window

| Key | Action |
|-----|--------|
| `q` | quit |
| `m` | toggle mirrored display (display only; classification never mirrors) |
| `d` | toggle the gesture-metrics panel |

- **Top left:** vision FPS, main loop FPS, presence state with time in that state,
  live gesture metrics against their thresholds, and recent events. Events
  highlighted in yellow fired within the last second.
- **Main view:** the primary guest's skeleton in green, other people faded,
  center-band lines (cyan), the shoulder midpoint, and the estimated head-top
  line used by `arms_up`. A red border means the guest is currently past the
  too-close width.
- **Top right:** the virtual rig. One bar per servo, with red ticks at min/max
  and a cyan tick at rest, plus the current LED color and the last FX.
- **Bottom right:** the last 10 serial lines: sent in green, received from the
  Arduino (`<- ...`) in cyan, and `ERR` replies or invalid lines in red.

## Where every setting lives

| What | File | Key |
|------|------|-----|
| Theme (character), backend, log dir | `config/app.yaml` | `theme`, `backend`, `log_dir`, `recent_lines` |
| Serial port / baud / READY wait | `config/hardware.yaml` | `serial.*` |
| Loop rate, servo deadband, periodic re-send | `config/hardware.yaml` | `output.rate_hz`, `output.min_change_deg`, `output.resend_s` |
| Servo rest / min / max / direction | `config/hardware.yaml` | `servos.<channel>.*` (**calibrate me**) |
| Camera index or file, resolution, mirror | `config/vision.yaml` | `camera.*` |
| Model file (full / lite), people tracked, visibility cutoff | `config/vision.yaml` | `pose.*` |
| Primary-guest matching, dropout grace, switch margin/time, center preference | `config/vision.yaml` | `tracking.*` |
| Arrive time, center band, leave time, linger time | `config/vision.yaml` | `presence.*` |
| Wave window / reversals / amplitude / cooldown | `config/vision.yaml` | `gestures.wave.*` |
| Arms-up head-top offset / hold / cooldown | `config/vision.yaml` | `gestures.arms_up.*` |
| Too-close width / hold / cooldown | `config/vision.yaml` | `gestures.too_close.*` |
| LED colors, event → action reactions | `content/<theme>/character.yaml` | `colors`, `reactions` |

All config is loaded at startup by `src/puppet/config.py`. A missing or invalid
key stops the program with a message naming the file and key.

## How detection works

Coordinates are MediaPipe-normalized and unmirrored, and y increases downward,
so "above" means smaller y. Landmarks below `pose.min_visibility` are dropped.
Distances are measured in the guest's **shoulder widths**, so thresholds hold
up as people move nearer or farther.

- **Primary guest** (`PrimaryTracker` in `vision/pose.py`): with several people
  in view, the first guest is the one with the best score, which is shoulder
  width (closeness) reduced by distance from the center band (`center_weight`).
  After that the tracker sticks with that person by matching each frame's
  shoulder midpoint to where the guest was last seen (`match_distance`). It
  keeps the lock through dropouts up to `lost_seconds`. Someone else takes
  over only after scoring `switch_margin` times higher for `switch_seconds`.
  Each new lock gets a new guest number (shown as `#N` in the overlay), and
  the gesture detectors reset when it changes, so one person's motion never
  counts toward another person's gesture.

- **Presence:** *absent → arriving* when a pose's shoulder midpoint is in
  `center_band`. *arriving → present* after `arrive_seconds` (`guest_arrived`).
  Losing the pose or leaving the band while arriving resets to absent. Once
  present, `guest_lingering` fires once after `linger_seconds`. `guest_left`
  fires after `leave_seconds` with no pose.
- **Gestures** are checked only while a guest is present. Each has a hold time
  and a cooldown. Holding a gesture re-fires it once per cooldown.
  - `wave`: with a wrist above its elbow, the code tracks the wrist's x offset
    from the elbow. A direction reversal counts only after the wrist swings
    back at least `min_amplitude` from its last extreme, which filters out
    jitter. The event fires at `min_reversals` reversals within `window_s`.
  - `arms_up`: both wrists above the head top (nose y − `head_top_offset` ×
    shoulder width) for `hold_s`.
  - `too_close`: shoulder width ≥ `shoulder_width_frac` of the frame width for `hold_s`.
- A frame where a detector can't see what it needs (for example, the nose is
  hidden) is skipped without resetting that detector's hold timer.

Known limitations: tracking uses position only, so if two people cross
very close together the tracker can end up following the wrong one. Presence
also still means "the tracked guest or whoever replaced them", so if the guest
leaves while someone else stays in view, that person takes over without a
`guest_left` / `guest_arrived` pair.

## Output

- `output/protocol.py` builds and validates the wire format
  (`HEAD|LARM|RARM|JAW:<0-180>`, `LED:<RRGGBB>`,
  `FX:FIZZLE|RAINBOW|FLASH <RRGGBB>|OFF`, `PING`; newline-terminated, 115200 baud).
- `output/rig.py` maps a normalized position (0 = rest, 1 = full pull) to an
  angle: linear from `rest` toward `max` (or toward `min` with `invert: true`),
  clamped to `[min, max]`. It sends at most one line per servo per tick, and
  only when the angle moves at least `min_change_deg`. Returning exactly to
  rest always sends. All servos are sent to rest on startup. Every
  `resend_s` it sends every servo angle and the LED color again, which
  repairs any line the firmware discarded (see *LEDs and servo jitter*).
- `reactions.py` is the **temporary** milestone-1 event → action mapper. After
  a reaction's `hold_s`, the servos it moved return to rest. It will be
  replaced by the character state machine.
- `SerialBackend` auto-detects the port, waits for `READY`, and logs everything
  the Arduino sends back (`ERR <line>` as an error). It sends `PING` whenever it
  has been quiet for 0.5 s, so the firmware's 1.5 s watchdog only trips if the
  app stops or the cable is pulled. On exit (including Ctrl+C) all servos go to
  rest and the LEDs turn off before the port closes.

## Hardware bring-up

### Wiring

| Part | Arduino Uno pin |
|------|-----------------|
| Head tilt servo (MG996R, string spool) signal | D3 |
| Left arm servo (MG996R, string spool) signal | D5 |
| Right arm servo (MG996R, string spool) signal | D9 |
| Jaw servo (SG90-class micro servo, direct drive) signal | D10 |
| WS2812B data (60 LEDs) | D6, through a 330 Ω resistor |

- Three MG996Rs pull strings on spools (the head spool is 1 in diameter; the
  arm spool size isn't decided yet). The fourth MG996R is a spare and isn't
  connected.
- The jaw is an SG90-class micro servo inside the puppet's head that drives the
  jaw directly, with no spool or string. It's still controlled with
  `JAW:<angle>`. Its rest angle is **closed**, and its range is small and set by
  the head's geometry, so the shipped values are placeholders until calibrated.
  If it's mounted so that opening is a lower angle, set `invert: true` and make
  `rest` the `max` in `config/hardware.yaml`.

- The Uno is powered by the laptop's USB cable.
- The LED strip's 5V and GND come from the **servo supply**, not the Arduino.
  Its ground is the same shared ground. At the 40% brightness cap, 60 LEDs on
  full white draw roughly 1.4 A, so count that in the supply's budget.
- The 330 Ω resistor goes in the data line, close to the strip's DIN end. The
  strip has an arrow showing data direction; connect to the input end.
- The servos get their **own 5 V supply** (MG996Rs can draw over 1 A each when
  stalled). Servo red/brown go to that supply, not the Arduino.
- **Connect the supply's ground to an Arduino GND pin.** Without a shared
  ground the signal wires have no reference and the servos twitch or ignore commands.
- **Never power servos from the Arduino's 5V pin.** It can't supply the
  current, and the Uno will brown out and reset (or worse, so can the laptop port).
- The firmware runs fine with no LED strip connected.

### Upload the firmware

The sketch is `firmware/puppet_muscle/puppet_muscle.ino`. It needs the **Servo**
library and **FastLED 3.9.x**. FastLED 3.10 adds a Timer1 interrupt that
clashes with Servo, so the sketch won't link with it.

With arduino-cli:

```bash
arduino-cli core install arduino:avr
arduino-cli lib install Servo FastLED@3.9.20
arduino-cli board list                          # find the Uno's port
arduino-cli compile --fqbn arduino:avr:uno firmware/puppet_muscle
arduino-cli upload -p COM3 --fqbn arduino:avr:uno firmware/puppet_muscle
```

With the Arduino IDE: install **Servo** and **FastLED** (choose version 3.9.20
in the version dropdown) from the Library Manager, open the sketch, select
*Arduino Uno* and its port, and click Upload.

To check it by hand, open a serial monitor at 115200 baud with "Newline" line
endings. You should see `READY`. `PING` replies `PONG`, `HEAD:120` moves the
head, and `HEAD:abc` replies `ERR HEAD:abc`. After 1.5 s without a valid line it
prints `WATCHDOG`, eases every servo back to rest and dims the LEDs, and it
recovers as soon as a valid line arrives.

### Bench test and calibrate

Close anything else using the port first (serial monitor, the app).

```bash
python tools/servo_test.py          # pick a servo; sweep it slowly or send single angles
python tools/calibrate.py           # find rest / min / max and save them to config/hardware.yaml
python tools/led_test.py            # solid colors, each FX, and the servo jitter test
```

All three accept `--port COM3`. All three send every servo to rest on start and on exit.

`led_test.py` sets a solid color (RRGGBB or a color name from the character,
e.g. `idle`) and runs `FIZZLE`, `RAINBOW`, `FLASH` and `OFF`. If red and green
look swapped, the strip isn't GRB; change `GRB` in the sketch's
`FastLED.addLeds` line. The **jitter test** holds one servo at an angle you
pick, first with the LEDs still and then while `RAINBOW` redraws the strip at
about 30 fps, which is the worst case. The LEDs turn off on exit.

### LEDs and servo jitter

There's no servo driver board (PCA9685), so the Uno's Servo library times
the servo pulses with interrupts. FastLED turns interrupts off while it writes
the strip (about 1.8 ms for 60 LEDs). The firmware works around the two
problems that causes:

- **Stretched servo pulses (twitching).** The Servo library pulses the four
  servos one after another in the first ~10 ms of every 20 ms frame. The
  firmware only updates the strip in the quiet part after that, so an update
  can't overlap a pulse. LED updates may run up to 20 ms late, which isn't
  visible.
- **Lost serial bytes.** Bytes that arrive during an update can be lost, and a
  line with bytes missing can still look valid (`HEAD:120` + `LARM:45` could
  arrive as `HEAD:15`). If anything arrived during an update, the firmware
  discards the line that spans the gap and replies `ERR <line>`, so a few
  `ARDUINO REJECTED A LINE` errors in the log while effects run are expected.
  The app re-sends every servo angle and the LED color every `resend_s`, so a
  discarded line is corrected within a couple of seconds, or on the servo's
  next move. A discarded `FX:` line is not repeated.

If a servo still twitches during the jitter test, the cause is probably
power or grounding, not the LEDs. Check the shared ground and the supply.

In `calibrate.py`, `1`-`4` pick a servo, Left/Right nudge it 1°, Up/Down nudge
5° (2° for the jaw, so it isn't driven hard into the head's stops), and `r` / `n` / `x` save the current angle as that servo's rest / min / max.
Only that number changes in the file, so comments are kept. A save that would
break `min <= rest <= max` is refused, because the app wouldn't load. Set rest
first, then the limits. On exit it prints the `REST_*` lines for the
sketch. Paste them into `puppet_muscle.ino` and re-upload, so the firmware's
boot and watchdog rest positions match the YAML.

### Run it on the rig

```bash
python -m puppet --backend serial               # first Arduino-like port
python -m puppet --backend serial --port COM3
```

Or set `backend: serial` in `config/app.yaml`. Opening the port resets the Uno,
so the app waits up to `serial.ready_timeout_s` for `READY` before starting.


## Tests

```bash
pytest
```

The tests use synthetic poses with explicit timestamps and don't need a webcam.
They cover presence, primary-guest tracking, all three gestures, rig mapping/clamping/send-on-change,
the protocol, the reaction mapper, config validation and editing, and the serial
backend (against a fake port).

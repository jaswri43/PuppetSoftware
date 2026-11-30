# PuppetSoftware: Ulric the Unbound

**Ulric the Unbound** is a string-driven marionette animatronic for a ride
queue, built by The Puppet Masters (UF TPED Interactive Design team). Ulric
is a bitter sorcerer cursed into a puppet. He gives ride safety rules in
character and reacts to the guests in front of him.

This repository holds everything that makes him move:

- the laptop "brain" (Python): a webcam watches guests, MediaPipe pose
  detection works out who is there and what they're doing, and the show
  turns that into voice lines, motion and lights;
- the Arduino firmware: it pulls four strings (one on each ear, which raise
  and tilt the head, plus the left and right arms), opens and closes the jaw
  with a micro servo in the head, and runs a 60-LED WS2812B strip;
- the physical build guide for the puppet and booth.

## Start here

| You want to... | Read |
|---|---|
| Run the booth (set up a laptop, flash the Arduino, start the show) | [HOW_TO_RUN.md](HOW_TO_RUN.md) |
| Build the puppet, booth and electronics | [BUILD_INSTRUCTIONS.md](BUILD_INSTRUCTIONS.md) |
| Understand what was designed and why (character, hardware, decisions) | [ulric_project_spec.md](ulric_project_spec.md) |
| Change what Ulric says and does | [The show](#the-show) below, then `content/ulric/character.yaml` |
| Add or replace voice recordings | [content/ulric/audio/README.md](content/ulric/audio/README.md) |
| Understand or change the code | This README, then `src/puppet/__init__.py` (a module map in the order data flows) and `src/puppet/__main__.py` |

**Quickest way to see it working** (no Arduino needed): run `setup.bat`
(`./setup.sh` on a Mac), then `run.bat --auto` (`./run.sh --auto`), and stand
in front of the webcam. The debug window shows what the puppet would do.

## Project status (handoff, November 2026)

**Working:** the full show runs on the built rig: the scripted demo, the
sleep/wave/mimic interaction and the unattended automatic show, all with
Ulric's recorded voice lines, motion, jaw sync and lighting effects. The
servos are calibrated (`config/hardware.yaml`), and the 249 automated tests
pass.

**Known limitations and open items** (more in
[spec section 12](ulric_project_spec.md#12-open-decisions)):

- Vision thresholds were tuned in testing, not at the final booth. Retune
  `config/vision.yaml` at the real camera height and with kid-height guests.
- `arms_up` is detected but Ulric doesn't react to it yet (see
  `show.reacts` in `character.yaml`).
- With two people crossing very close, the tracker can follow the wrong
  person (see *How detection works*).
- The right arm is on D13, which twitches once when the Arduino resets
  (harmless; see *Wiring*).
- `content/ulric/audio/easter_egg.wav` is recorded but not used anywhere yet.

```
camera ─► pose (worker thread) ─► presence ─┐
                                 gestures ──┴► events ─► show ─► rig ─► backend (mock | serial)
                                                          └──► audio (laptop speakers)
```

## Project layout

```
README.md                this file: overview, how it works, settings reference
HOW_TO_RUN.md            step-by-step guide for whoever runs the booth
BUILD_INSTRUCTIONS.md    parts list and physical build (puppet, booth, electronics)
ulric_project_spec.md    the team's design decisions and open questions

setup.* run.* upload_firmware.*   the scripts you run (.bat on Windows, .sh on Mac/Linux)

config/            settings: app.yaml (which character, mock or real Arduino),
                   hardware.yaml (servo calibration), vision.yaml (detection thresholds)
content/ulric/     the character: character.yaml (lines, motions, colors, show timing)
                   and audio/ (voice recordings)
src/puppet/        the Python app (python -m puppet); see src/puppet/__init__.py for a module map
  vision/          camera, pose detection, presence, gestures, debug window
  show/            Ulric's state machine, motion, audio, mimic
  output/          servo mapping, the serial protocol, the Arduino connection
firmware/          the Arduino sketch (puppet_muscle/puppet_muscle.ino)
tools/             puppeteer (trigger Ulric's actions by hand, no camera),
                   mimic_test (just mimic mode, with the camera),
                   bench tools for the real rig: servo_test, servo_sliders,
                   calibrate, led_test, color_picker (they share _bench.py),
                   and download_model (fetches the pose model; setup runs it)
tests/             automated tests (no hardware or webcam needed)
scripts/           helpers the .bat files call; you don't run these directly
models/, logs/     created on first run; not in git
```

## Setup on a new laptop

Get the project folder onto the laptop (`git clone`, or copy it), then run
one script from inside it. Setup is safe to re-run, and it skips anything
already done.

| | Windows | macOS / Linux |
|---|---|---|
| Software only | double-click `setup.bat` | `./setup.sh` |
| Software + Arduino toolchain | `.\setup.bat -Firmware` | `./setup.sh --firmware` |
| Flash the Arduino | `upload_firmware.bat` | `./upload_firmware.sh` |
| Start the show | `run.bat` | `./run.sh` |

Setup does the following:

- Finds Python 3.11 or 3.12, and installs 3.11 if it's missing (winget on
  Windows, Homebrew on a Mac). mediapipe doesn't support newer Pythons yet.
- Creates `.venv` and installs the packages from `pyproject.toml`.
- Downloads the pose model into `models/`.
- Runs the tests as a self-check.
- With the firmware option, installs `arduino-cli`, the AVR core, Servo and
  FastLED 3.9.20, and compiles the sketch.

If an antivirus or school network intercepts HTTPS (pip then reports
`CERTIFICATE_VERIFY_FAILED`), `setup.bat` retries automatically using the
certificates Windows trusts. On Linux, also run `sudo apt install libportaudio2`
for audio.

## Running

`run.bat` / `./run.sh` pass their options through to `python -m puppet`:

```bash
run.bat                               # start resting; pick a mode with the keys below (mock backend)
run.bat --auto                        # start straight in the automatic show
run.bat --source 1                    # another webcam
run.bat --source clips/wave.mp4       # recorded clip (loops)
run.bat --no-window                   # headless; Ctrl+C to quit
run.bat --no-audio                    # don't play voice lines (timing and jaw still run)
run.bat --mic-device 2                # microphone for the jaw during demo mimic (default: system input)
run.bat --backend serial              # real Arduino (see Hardware bring-up)
run.bat --backend serial --port COM3  # ...on a specific port
```

While it runs, these keys (in the terminal or the debug window) switch modes:

| Key | Mode |
|---|---|
| `q` | Back to rest: the intro's still pose, blue moonlight and ambience. Camera off. |
| Enter | The full scripted demo, ending in sleep/wave/mimic |
| `1` / `2` / `3` | Just the greeting / backstory / ride-safety scene, then back to rest |
| `4` | Sleep/wave/mimic: asleep until a guest waves, then he copies their arms until they leave |
| `5` | Puppeteer (`tools/puppeteer.py`); quitting it returns to the show |
| `6` | Servo sliders (`tools/servo_sliders.py`); closing it returns to the show |
| `7` | **The automatic show**, for running the booth unattended (also `--auto`) |
| `8` | **Presenting mode**: head up, still and silent with the lights on, until another key |

The webcam is only switched on in the modes that need it (`4`, `7`, and the
end of the demo). Each mode is described under [The show](#the-show).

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
  the show state, live gesture metrics against their thresholds, and recent
  events. Events highlighted in yellow fired within the last second.
- **Bottom center:** the line Ulric is saying, as a subtitle.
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
| Loop rate, servo deadband, speed limit, periodic re-send | `config/hardware.yaml` | `output.*` |
| Servo rest / min / max / direction | `config/hardware.yaml` | `servos.<channel>.*` (**calibrate me**) |
| Which servos are the ears, how far a full tilt moves them | `config/hardware.yaml` | `head.*` |
| Camera index or file, resolution, mirror | `config/vision.yaml` | `camera.*` |
| Model file (full / lite), people tracked, visibility cutoff | `config/vision.yaml` | `pose.*` |
| Primary-guest matching, dropout grace, switch margin/time, center preference | `config/vision.yaml` | `tracking.*` |
| Arrive time, center band, leave time, linger time | `config/vision.yaml` | `presence.*` |
| Wave window / reversals / amplitude / cooldown | `config/vision.yaml` | `gestures.wave.*` |
| Arms-up head-top offset / hold / cooldown | `config/vision.yaml` | `gestures.arms_up.*` |
| Too-close width / hold / cooldown | `config/vision.yaml` | `gestures.too_close.*` |
| LED colors, motions, lines, show timing and reactions | `content/<theme>/character.yaml` | `colors`, `motions`, `situations`, `show` |
| Voice recordings (WAV) | `content/<theme>/audio/` | referenced by `file:` in a line |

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

## The show

`show/show.py` is Ulric's state machine. Everything he says and does is in
`content/ulric/character.yaml`, so the code holds no character content. To
change a line, a motion, a color or a timing, edit that file; you shouldn't
need to touch Python.

### The modes

The show starts **resting** (`IDLE`): Ulric hangs still under blue moonlight
with the ambience looping, and the camera is off. From there, the keys under
[Running](#running) pick a mode.

**The automatic show** (`7`, or `--auto`) is the one to use at the booth. It
runs unattended, one visit per guest:

```
SLEEP ─guest_arrived─► NOTICE ─► SAFETY ─► WATCHING ◄──► extra every 4-6 s:
  ▲                    lightning, one random  │  ▲        TIP / SPELL / STORY / MIMIC
  │                    then greeting  safety  │  │
  │                                    clip   ▼  │
  │                                wave, too_close ─► REACT
  └── FAREWELL ◄── guest_left (from any state)
```

- **Asleep** (the `asleep` situation): he slumps and snores, camera on.
- **A guest arrives** (stands in the middle of the view for about 1 s):
  lightning and thunder wake him (`notice`), he greets them (`greeting`,
  `UlricGreeting.wav`), then gives one safety clip picked at random
  (`safety`: `UlricSafety1Listen.wav` to `UlricSafety5Dark.wav`, all cut from
  `UlricRideSafety.wav`).
- **While the guest waits**, after a quiet 4-6 s (`extra_gap_s`) he does one
  of the `extras`, never the same one twice in a row:
  - `tip`: another safety clip (they share one rotation with `safety`, so no
    clip repeats until all five have played);
  - `spell`: one of two failed escape spells (`spell_moon`, `spell_voodoo`);
  - `story`: the backstory (`UlricBackstory.wav`);
  - `mimic`: a "voodoo curse" makes him copy the guest's arms (see *Mimic*
    below).
- **Reactions:** a wave gets `UlricHello.wav`; getting too close gets
  `BACKUP.wav` with a red flash.
- **The guest leaves** (nobody in view for about 2 s): `UlricGoodbye.wav`,
  then back to sleep.

**The scripted demo** (Enter) is a fixed, roughly two-minute performance for
presentations: 5 s of stillness and moonlight, a lightning strike that wakes
him, the greeting, the backstory, the full ride-safety speech, then he falls
asleep. The scenes are `demo_intro` → `demo_lightning` → `demo_greeting` →
`demo_backstory` → `demo_ride_safety` → `demo_sleep_transition`, chained with
`then:`. Keys `1`-`3` play one of the three speeches on its own.

**Sleep/wave/mimic** (`4`, and the end of the demo): he sleeps until a guest
waves, says hello (`demo_wave_back`), then copies their arms for as long as
they stay. In this mode the jaw follows the laptop microphone (the guest's
voice), so if the guest talks, Ulric "talks" too. When they leave he says
goodbye and goes back to sleep.

### Rules

- The guest leaving beats everything, and a new guest arriving cuts the
  farewell short.
- A safety clip (at the start, or as a `tip` extra) is only interrupted by
  the guest leaving.
- Gestures get a reaction from WATCHING. `too_close` may also cut short a
  story, a spell or a mimic (its `interrupts:` list).
- A gesture that can't be answered yet (he's mid-line) is remembered for
  `remember_s` and answered as soon as the line ends; then the show carries
  on. Only one is remembered at a time, and nothing is remembered during a
  mimic or a reaction.
- A reaction doesn't restart the wait for the next extra, so a guest who
  keeps waving can't hold the extras off.
- Dialogue lines never overlap; ambience and one-shot sounds can play underneath.
- `arms_up` is detected but ignored until a reaction is added for it under
  `show.reacts`.

### How the content works

- **Mimic** (`show.mimic`): Ulric copies the guest's arms (mirrored by
  default, arms only) for up to `duration_s`. In the automatic show it's one
  of the extras (`chance: 0`, so it never also starts on its own timer). It
  opens with `mimic_start`, ends early once the guest's wrists have stayed
  within `still_threshold_sw` for `still_s`, and closes with `mimic_end`. A
  guest who keeps their arms moving nonstop for `mad_busy_s` gets
  `mimic_mad` instead. Arm position comes from wrist height relative to the
  shoulder in shoulder widths (`wrist_range_sw`), smoothed by `smoothing_s`.
  A fully pulled arm puts Ulric's hand at about eye level, so the mapping's
  top end is the guest's wrist at about eye level; tune it with real guests.
- **Situations** are the beats of the show: optional dialogue, a motion, lights,
  a looping ambience bed and/or a one-shot sound effect. Timed cues inside a
  situation (`fx_cues`, `sound_cues`, `jaw_cues`) fire at a set number of
  seconds in, which is how the long speeches sync lights to the recording.
  A timed beat can use `duration_s` without dialogue, and `jaw_open_s` adds a
  timed full-open jaw cue. A situation ends when its dialogue, motion and
  timed holds finish. `then:` chains one situation into the next (spell_moon
  → spell_fail, notice → greeting, and the whole demo). The whole chain counts
  as one state. A situation with `one_of: [a, b, c]` plays one of those
  situations instead, in a shuffled rotation; choosers with the same list
  share it. Lines are picked at random, with no repeats until every line has
  been used.
- **Motions** are keyframes per channel (`[seconds, position]`), eased
  between keyframes. Each **stance** (idle, watching) has a pose, an optional
  looping motion for when nothing else is happening, and a light: one color,
  a list of colors (`led: [a, b, c]`) blended through on a loop every
  `led_cycle_s`, or a firmware effect. An idle stance can also loop ambience.
  It runs dimmed to `led_quiet` while he's quiet and fades up to the colors as
  written while he talks, unless the situation sets its own `led` or `fx`.
  The head hangs from a string on
  each ear, so content moves it with two channels: `head` (pitch, 0 = hanging
  to 1 = upright, facing forward) and `tilt` (-1 to 1, 0 = level, positive
  looks toward Ulric's left by raising his left ear). The torso is fixed.
  Asleep (idle) he slumps and breathes; awake, the watching pose holds the
  head nearly upright (0.9) so nods and sighs dip down from there, and he
  glances toward whichever hand he's moving.
- **The jaw** follows the loudness of dialogue, sampled every 30 ms.
  Ambience and one-shot sound effects can overlap dialogue but never affect
  the jaw. Two exceptions: a `sound_loop` (the snoring) moves it, and during
  the sleep/wave/mimic mode the microphone does. Loudness below
  `jaw.threshold` keeps it shut; `jaw_open_s` and `jaw_cues` hold it fully
  open for a set time (the yell, the scream).
- **Voice lines:** every line has a recording in `content/ulric/audio/`
  (`file: name.wav`); its `text` is the subtitle in the debug window. A line
  can also be just text, which makes it a silent stand-in: it's timed by word
  count, shown as a subtitle, and still moves the jaw. That's handy for
  drafting a new line before it's recorded. A missing file falls back to the
  stand-in with a warning. Use 16-bit PCM WAV files; see
  [the audio README](content/ulric/audio/README.md).

## Output

- `output/protocol.py` builds and validates the wire format
  (`LEAR|REAR|LARM|RARM|JAW:<0-180>`, `LED:<RRGGBB>`,
  `FX:FIZZLE|RAINBOW|FLASH <RRGGBB>|FADE <RRGGBB>|FADETO <RRGGBB>|FADEAMBIENT <RRGGBB>|CANDLE <RRGGBB>|CANDLEOUT <RRGGBB>|CANDLEIN <RRGGBB>|SOLID <RRGGBB>|EDGEOUT <RRGGBB>|BATTLE|MOON|LIGHTNING <RRGGBB>|AMBIENT <RRGGBB>|SWEEP <RRGGBB>|OFF`,
  `PING`; newline-terminated, 115200 baud. The serial backend wraps each
  command in a sequence ID and retries it until the board acknowledges it.
  `FADETO` transitions to a solid color over one second; `FADEAMBIENT`
  blends into the moving ambient gradient over three seconds. `CANDLE`,
  `CANDLEOUT` and `CANDLEIN` provide the demo's flickering and center-out
  candle transitions. `BATTLE` animates a shifting green-purple boundary at
  LED 28.
- `output/rig.py` maps a normalized position (0 = rest, 1 = full pull) to an
  angle: linear from `rest` toward `max` (or toward `min` with `invert: true`),
  clamped to `[min, max]`. It moves each servo at most `max_speed_dps`, and
  sends at most one line per servo per tick, only when the angle moves at least
  `min_change_deg`. Returning exactly to rest always sends. All servos are sent
  to rest on startup. With the serial backend, every `resend_s` it sends every
  servo angle and the LED color again as an additional safeguard (see
  *LEDs and servo jitter*). The LED color isn't re-sent while an FX is running,
  because that would end the effect.
- The ears aren't set directly. The rig mixes `head` and `tilt` into them
  (`head.*` in `config/hardware.yaml`): left ear = head + tilt × `tilt_range`,
  right ear = head − tilt × `tilt_range`. Near either end of travel both ears
  shift together so a tilt still shows. Each ear then maps to an angle like
  any other servo, so calibrate them so the head hangs level at rest.
- `SerialBackend` auto-detects the port, waits for `READY`, and logs Arduino
  errors. Every command is acknowledged and retried up to three times if the
  firmware drops a line during a strip update. Retries reuse their sequence ID,
  so the board won't apply a command twice if only its acknowledgment was lost.
  It sends `PING` whenever it has been quiet for 0.5 s, so the firmware's 1.5 s
  watchdog only trips if the app stops or the cable is pulled. On exit
  (including Ctrl+C) all servos go to rest and the LEDs turn off before the
  port closes.

## Hardware bring-up

### Wiring

| Part | Arduino Uno pin |
|------|-----------------|
| Left ear servo (micro servo, string, mounted mirrored) signal | D10 |
| Right ear servo (micro servo, string) signal | D9 |
| Jaw servo (micro servo, direct drive) signal | D11 |
| Left arm servo (MG996R, string spool) signal | D12 |
| Right arm servo (MG996R, string spool, mounted mirrored) signal | D13 |
| WS2812B data (60 LEDs) | D6, through a 330 Ω resistor |

- Two micro servos on the roof each pull a string tied to one of the
  puppet's ears. Pulling both lifts the head from slumped to upright (facing
  forward), and pulling the left ear more than the right makes him look left.
- Two MG996Rs pull the arm strings on spools. A full pull puts the hands at
  about eye level. The other two MG996Rs are spares and aren't connected.
- The left ear and right arm servos are mounted mirrored: they rest at a high
  angle and pull toward 0 (`invert: true`). The exact rest / min / max of every
  servo was calibrated on the built rig and lives in `config/hardware.yaml`;
  if you rebuild or re-string anything, recalibrate (see *Bench test and
  calibrate*).
- The right arm is on D13, which is also the Uno's onboard LED. The
  bootloader blinks it on every reset (including each time the app opens the
  port), so that arm may twitch once at startup. That's harmless; move it to
  D5 (and update `PIN_RARM`) if it bothers you.
- The jaw is an SG90-class micro servo inside the puppet's head that drives the
  jaw directly, with no spool or string. It's still controlled with
  `JAW:<angle>`. Its rest angle is **closed** (90), and it opens toward lower
  angles (`invert: true`): 45 is its natural full open and 40 a scream. Each
  line's loudest moment opens the jaw fully, so the range stops at 45.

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

The easy way: run `.\setup.bat -Firmware` once (`./setup.sh --firmware` on a Mac),
then `upload_firmware.bat` whenever you need to flash. On Windows, a successful
upload automatically launches the live show; press Enter on a blank line to
start the demo. It finds the Uno's port; pass `-Port COM3` if it picks the wrong
one. On Mac, `./upload_firmware.sh` flashes only; run `./run.sh --backend serial`
afterward.

By hand with arduino-cli:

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
endings. You should see `READY`. `PING` replies `PONG`, `LEAR:120` moves the
left ear, and `LEAR:abc` replies `ERR LEAR:abc`. After 1.5 s without a valid line it
prints `WATCHDOG`, eases every servo back to rest and dims the LEDs, and it
recovers as soon as a valid line arrives.

### Bench test and calibrate

Close anything else using the port first (serial monitor, the app). Run the
tools with the project's Python (on a Mac, `.venv/bin/python` instead):

```bash
.venv\Scripts\python tools/servo_test.py   # pick a servo; sweep it slowly or send single angles
.venv\Scripts\python tools/servo_sliders.py # a window with a slider for each servo
.venv\Scripts\python tools/calibrate.py    # find rest / min / max and save them to config/hardware.yaml
.venv\Scripts\python tools/led_test.py     # solid colors, each FX, and the servo jitter test
.venv\Scripts\python tools/color_picker.py # Ulric idles while the lights cycle; Space stops on a color
```

All of them accept `--port COM3`, and all of them send every servo to rest on start and on exit.

`servo_sliders.py` keeps each slider within that servo's min / max from
`hardware.yaml`. Untick *Limit to configured range* to reach the full 0-180.
Click a slider and use the arrow keys to nudge it 1°.

`led_test.py` sets a solid color (RRGGBB or a color name from the character,
e.g. `magic`) and runs `FIZZLE`, `RAINBOW`, `FLASH`, `FADE`, `FADETO`,
`FADEAMBIENT`, `CANDLE`, `CANDLEOUT`, `CANDLEIN`, `SOLID`, `EDGEOUT` and `OFF`.
If red and green
look swapped, the strip isn't GRB; change `GRB` in the sketch's
`FastLED.addLeds` line.

`color_picker.py` cycles the strip through every hue about once every 24 s while
Ulric does his idle breathing. Space stops on the current color and prints it
as RRGGBB, ready to paste into `colors:` in `character.yaml`. Space again carries
on, and Left/Right nudge the hue while it's stopped. The **jitter test** holds one servo at an angle you
pick, first with the LEDs still and then while `RAINBOW` redraws the strip at
about 30 fps, which is the worst case. The LEDs turn off on exit.

### LEDs and servo jitter

There's no servo driver board (PCA9685), so the Uno's Servo library times
the servo pulses with interrupts. FastLED turns interrupts off while it writes
the strip (about 1.8 ms for 60 LEDs). The firmware works around the two
problems that causes:

- **Stretched servo pulses (twitching).** The Servo library pulses the five
  servos one after another in the first ~12.5 ms of every 20 ms frame. The
  firmware only updates the strip in the quiet part after that, so an update
  can't overlap a pulse. LED updates may run up to 20 ms late, which isn't
  visible.
- **Lost serial bytes.** Bytes that arrive during an update can be lost, and a
  line with bytes missing can still look valid (`LEAR:120` + `LARM:45` could
  arrive as `LEAR:15`). If anything arrived during an update, the firmware
  discards the line that spans the gap and replies `ERR <line>`. The app retries
  every unacknowledged command with the same sequence ID. If the retry limit is
  reached, the overlay and log show an `ACK TIMEOUT`; flash the current sketch
  with `upload_firmware.bat` if the board does not support acknowledgments.

If a servo still twitches during the jitter test, the cause is probably
power or grounding, not the LEDs. Check the shared ground and the supply.

In `calibrate.py`, `1`-`5` pick a servo, Left/Right nudge it 1°, Up/Down nudge
5° (2° for the jaw, so it isn't driven hard into the head's stops), and `r` / `n` / `x` save the current angle as that servo's rest / min / max.
Only that number changes in the file, so comments are kept. A save that would
break `min <= rest <= max` is refused, because the app wouldn't load. Set rest
first, then the limits. On exit it prints the `REST_*` lines for the
sketch. Paste them into `puppet_muscle.ino` and re-upload, so the firmware's
boot and watchdog rest positions match the YAML.

### Trigger actions by hand (no camera)

```bash
.venv\Scripts\python tools/puppeteer.py                          # mock, no Arduino needed
.venv\Scripts\python tools/puppeteer.py --backend serial --port COM3
```

Type a number or name from its menu and press Enter. **Guest events** (`arrive`,
`leave`, `wave`, `too_close`) go through the show's normal rules, as if the camera
saw them. **Situations** play one beat (line, motion, lights) straight away.
**Motions** play just the movement once, which is handy when tuning
`character.yaml`. `idle` sends him back to sleep. The random extras are off
unless you pass `--extras`; mimic mode needs the camera, so it's off.

### Mimic only

```bash
.venv\Scripts\python tools/mimic_test.py                          # mock, no Arduino needed
.venv\Scripts\python tools/mimic_test.py --backend serial --port COM3
```

Ulric holds his watching pose and copies your arms through the camera for as long
as you like. It uses the same tracking and the same `show.mimic` settings
(`mirror`, `wrist_range_sw`, `smoothing_s`), with no lines and no time limit.
If nobody is in view for a second, the arms go back down. Press `q` in the
window, or Ctrl+C, to quit.

### Run it on the rig

```bash
run.bat --backend serial               # first Arduino-like port (./run.sh on a Mac)
run.bat --backend serial --port COM3
```

Or set `backend: serial` in `config/app.yaml`. Opening the port resets the Uno,
so the app waits up to `serial.ready_timeout_s` for `READY` before starting.


## Tests

```bash
.venv\Scripts\python -m pytest      # .venv/bin/python on a Mac; setup runs these too
```

The tests use synthetic poses and a fake clock with explicit timestamps, and
don't need a webcam, speakers or hardware. They cover presence, primary-guest
tracking, all three gestures, the show's states and interruption rules, motion
and audio envelopes, rig mapping/clamping/speed limit/send-on-change/ear mixing, the
protocol, config validation and editing, and the serial backend (against a
fake port).

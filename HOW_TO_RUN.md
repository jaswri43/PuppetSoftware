# How to run Ulric

A step-by-step guide for running the show on the booth laptop. For details on
how anything works, see [README.md](README.md).

**Windows:** run the commands below from a terminal opened in this folder (the
VS Code terminal is PowerShell, which needs the `./` in front), or
double-click the `.bat` files.
**Mac:** use the `.sh` version of each script (`./setup.sh`, `./run.sh`,
`./upload_firmware.sh`) and `.venv/bin/python` instead of `.venv\Scripts\python`.

---

## 1. First-time setup (once per laptop)

1. Copy this project folder onto the laptop (or `git clone` it).
2. Run:
   ```
   ./setup.bat -Firmware
   ```
3. Wait for **"Setup complete."** This takes a few minutes the first time.

If it says **SETUP FAILED**, read the message above it. It's usually the
internet connection. Run it again; it picks up where it left off.

---

## 2. Load the firmware onto the Arduino

Do this the first time, and again whenever the firmware changes (for example
after calibrating in step 3).

1. Plug the Arduino into the laptop with USB.
2. Close anything else using it (the show, the test tools, the Arduino IDE).
3. Run:
   ```
   ./upload_firmware.bat
   ```
4. Wait for **"Done."** The Windows `upload_firmware.bat` then starts the live
   show and leaves it waiting for a blank Enter to start the routine.

If it can't find the Arduino, check the cable, or name the port:
`./upload_firmware.bat -Port COM3`.

---

## 3. Check and calibrate the hardware (once the puppet is built)

Turn on the servo power supply first. Check each part with the test modes in
step 5: move every servo (**servo sliders**), check the lights (**LED test**),
then calibrate.

**Calibrating** (`.venv\Scripts\python tools\calibrate.py`):
1. Press `1`-`5` to pick a servo.
2. Use the arrow keys to move it.
3. Find **rest** first and press `r`. Then find the lowest safe angle and press
   `n` (min), then the highest safe angle and press `x` (max).
   - Ears and arms: rest = string slack but not loose. The shipped values
     come from the wiring team's bench test (rest 0, or 180 for the mirrored
     servos: left ear and right arm). If a servo buzzes or gets warm while resting, move
     its rest a few degrees off the end.
   - Ears: set both so the head hangs **level** at rest, and give both the
     same amount of lift at max, or every nod will also tilt.
   - Jaw: rest = **closed**.
4. Press `q` to quit. The summary shows each servo's min/rest/max; min and max
   are saved directly to `config/hardware.yaml` as you press `n` and `x`.
5. Only rest angles also need to be copied into firmware. Paste the printed
   `REST_...` lines over the matching ones in
   `firmware/puppet_muscle/puppet_muscle.ino`, then do step 2 again.

---

## 4. Run the show

1. Plug in the Arduino and turn on the servo power supply. The webcam starts
   only when the demo reaches its guest-interaction phase.
2. Run:
   ```
   ./run.bat --backend serial
   ```
   (Skip this if `upload_firmware.bat` has already launched the show.)
3. Ulric waits in the intro's still pose, with the three blue MOON lights and
   looping ambience. The camera remains off until sleep/wave/mimic mode.
4. Use these keys in the terminal or debug window:
   - `q`: return to the resting state from any live-show state.
   - Enter: play the full demo; when it finishes, webcam interaction begins.
   - `1`, `2`, `3`: play only the greeting, backstory, or Ride Safety scene,
     respectively; each returns to rest when finished.
   - `4`: enter sleep/wave/mimic mode directly. A guest wave wakes Ulric; he
     plays `UlricHello.wav`, mimics their arms, plays `UlricGoodbye.wav` when
     they leave, and returns to sleep.
   - `5`: open Puppeteer mode. Quit it with `q` to return to the live show.
   - `6`: open servo sliders. Press `q` or close the window to return.
   - `7`: the automatic show, for running the booth unattended. Ulric sleeps
     until a guest walks up, wakes with the lightning, greets them,
     gives a random safety rule, then mixes in more rules, a spell, his
     backstory and copying your arms while they wait. He goes back to sleep
     after they leave. `./run.bat --auto` starts straight into it.
5. To stop the live show entirely, press Ctrl+C in the terminal or close the
   debug window. The servos go to rest and the lights turn off.

**Other ways to run it:**

| Command | When |
|---|---|
| `./run.bat` | Test without the Arduino (pretends to send commands) |
| `./run.bat --backend serial --auto` | Run the booth unattended (the automatic show) |
| `./run.bat --backend serial --no-audio` | Run the show silently |
| `./run.bat --backend serial --source 1` | Use a different webcam |
| `./run.bat --backend serial --port COM3` | The Arduino isn't found automatically |
| `./run.bat --backend serial --mic-device 2` | Optional: override the default mic with input device 2 |

### Using an external webcam

Connect the webcam before starting the show and close other apps that may be
using it. To try the external camera, run `./run.bat --source 1`; camera indexes
depend on Windows device order, so try `2` or `3` if `1` opens the wrong camera.
The debug window shows the active feed. Once you find the right index, set
`camera.source` to that number in `config/vision.yaml` to make it the default.
If Windows blocks access, enable **Camera access** and **Let desktop apps access
your camera** in Windows Privacy & security settings.

### Mimic jaw microphone

Mimic mode uses local microphone loudness to move the jaw; it does not send
audio anywhere. By default, the show automatically uses the Windows default
recording device, so you only need to choose a device if the webcam microphone
isn't the default. List available input devices with:

```
.venv\Scripts\python -m sounddevice
```

If needed, pass the webcam microphone's device index with `--mic-device`, for
example `./run.bat --backend serial --mic-device 2`. The jaw remains still if no
usable microphone is available. The webcam pose landmarks do not provide
reliable mouth-opening data, so Ulric's head stays upright and gently nods
while mimicking. Blank Enter works in the terminal even with `--no-window`.

---

## Demo intro template

Puppeteer can play the demo routine too:

```
.venv\Scripts\python tools\puppeteer.py --backend serial
```

Upload the updated Arduino sketch with `./upload_firmware.bat` before testing;
the scene uses the new fade, candle, `BATTLE`, and `EDGEOUT` lighting effects.

Press Enter on a blank line to start the complete demo routine, or type
`demo_intro` to test only the timed scene chain. It starts with five seconds of
a slow, clustered blue light patch,
followed by a brief white lightning flash, thunder and Ulric's yell. His jaw
stays open for two seconds, then the greeting plays with volume-based lip sync
and timed gestures. After a two-second pause, the 34-second backstory plays:
gold fading in, timed gestures, an edge-to-center blackout, then a purple-green
battle effect that starts after a quarter-second blackout. It shifts to a
dark-pink-to-ambient fade from 25 to 31 seconds. The ambient blue has a slow
moving gradient. Two seconds later, the 61-second ride-safety dialogue plays
with its gestures, lightning flash, and candle effects; its final light
transitions finish at about 66.5 seconds. Ulric then slumps to sleep and loops
`UlricSnore.wav`, with a 0.75-second pause between plays. After the lights
return, waving triggers `UlricHello.wav` and persistent arm mimic. The ambience
continues throughout this sleep-and-mimic interaction.
For camera-driven wave detection and arm mimic, start the live show and press
Enter on a blank line in its terminal; Puppeteer has no camera.
Add or replace the audio files as described in `content/ulric/audio/README.md`.

---

## 5. Test modes

Every mode besides the show itself is a tool in `tools/`. Run one at a time,
and close the show and anything else using the Arduino first (only one program
can talk to it). They all send the servos to rest when they quit. If the
Arduino isn't found, add `--port COM3` (use your port) to any of them.

| Mode | What it's for | Camera? | Arduino? |
|---|---|---|---|
| [The show](#4-run-the-show) | The real thing | yes | optional |
| [Puppeteer](#puppeteer-play-scenes-by-hand) | Play any scene, motion or guest event by hand | no | optional |
| [Mimic only](#mimic-only) | Ulric copies your arms, no time limit | yes | optional |
| [Servo sliders](#servo-sliders) | Drag a slider to move each servo | no | yes |
| [Servo test](#servo-test) | Sweep one servo back and forth, or type angles | no | yes |
| [Calibrate](#3-check-and-calibrate-the-hardware-once-the-puppet-is-built) | Find and save each servo's rest / min / max | no | yes |
| [LED test](#led-test) | Solid colors, each effect, and the servo jitter test | no | yes |
| [Color picker](#color-picker) | Cycle through every color; Space stops on one | no | yes |

"optional" means it runs without the Arduino and only pretends to send
commands; add `--backend serial` to use the real puppet.

### Puppeteer: play scenes by hand

```
.venv\Scripts\python tools\puppeteer.py --backend serial
```

Prints a menu. Press Enter on a blank line to start the demo, or type a number
or name and press Enter:
- **Situations** play a scene straight away: line, movement and lights.
- **Motions** play just the movement, with no line.
- **Guest events** (`arrive`, `leave`, `wave`, `too_close`) act as if the
  camera saw them, so the show's normal rules apply (e.g. a wave is ignored
  during the safety talk).
- `idle` sends him back to sleep, `menu` shows the list again, `quit` exits.

Options: `--no-audio` (silent, but the jaw still moves), `--extras` (let him
start stories, spells and tips on his own). Mimic is off here; use Mimic only.

### Mimic only

```
.venv\Scripts\python tools\mimic_test.py --backend serial
```

Ulric holds his watching pose and copies your arms like a mirror (raise your right hand and he raises his left) for as long as
you like: no lines, and it doesn't stop when you hold still. If nobody is in
view for a second, his arms drop. The debug window shows the camera and how far
up each arm is (0.00-1.00). `q` in the window quits. To tune it, change
`mirror`, `wrist_range_sw` and `smoothing_s` under `mimic:` in
`content/ulric/character.yaml`; the show uses the same settings.

### Servo sliders

```
.venv\Scripts\python tools\servo_sliders.py
```

A window with a slider for each servo. Drag one, or click it and use the arrow
keys to move 1° at a time. **Rest** buttons send one or all servos to rest.
Sliders stay inside each servo's configured range; untick *Limit to configured
range* for the full 0-180. Close the window to quit.

### Servo test

```
.venv\Scripts\python tools\servo_test.py
```

Pick a servo by number, then `s` to sweep it slowly between two angles (Ctrl+C
stops the sweep) or `a` to type angles one at a time. `q` quits.

### LED test

```
.venv\Scripts\python tools\led_test.py
```

A menu: a solid color (RRGGBB or a color name from `character.yaml`), the
`FIZZLE`, `RAINBOW`, `FLASH`, `MOON`, `LIGHTNING`, `AMBIENT`, `SWEEP`, `SOLID`,
`EDGEOUT`, `FADETO`, `FADEAMBIENT`, `CANDLE`, `CANDLEOUT` and `CANDLEIN`
effects, `OFF`,
and the **jitter test**, which holds a servo still while the rainbow runs. If
a servo twitches only during the rainbow, see the README. If red and green look
swapped, the strip isn't GRB.

### Color picker

```
.venv\Scripts\python tools\color_picker.py
```

Ulric sleeps in his idle pose while the lights go round the whole rainbow
(about 24 s a lap).
- **Space** stops on the current color and prints its code, e.g. `00FF00`.
  Space again carries on.
- **Left/Right** nudge the color while stopped.
- **q** quits.

Paste a code you like into `colors:` at the top of
`content/ulric/character.yaml`. The idle / watching light is the
`booth_blue`, `booth_purple` and `booth_pink` cycle.

---

## 6. Reading the debug window

- **Top left:** whether a guest is there, what Ulric is doing (`show:`), and
  the gesture measurements.
- **Bottom middle:** what Ulric is saying.
- **Top right:** where each servo is being told to go, and the light color.
- **Bottom right:** commands sent to the Arduino. Red lines are errors. A few
  while the rainbow or fizzle effect plays are normal.

| Key | Does |
|---|---|
| `q` | Quit |
| `m` | Mirror the picture |
| `d` | Show or hide the gesture measurements |

---

## 7. What Ulric does

A normal visit goes in this order:
**Notice → two safety tips → Watching**, then an extra (story, spell or
another tip) every 10-15 s until the guest leaves, then **Farewell**. Where a
moment has several lines, he picks one at random and doesn't repeat a line
until he has used them all.

| When | Show state | What he does | Lights | Example line |
|---|---|---|---|---|
| Nobody there | IDLE | Slumped asleep, head bobbing slowly as he breathes | Dim blue-purple-pink cycle | *(silent)* |
| A guest stands in the middle of the view for about 1 s | NOTICE | Wakes up, lifts his head to face them, and eyes them suspiciously | Cycle, brighter | "Oh. More of you." |
| Right after noticing | SAFETY | Wags a hand, looking at it, through two tips: "hands inside" every time, then one of the others | Cycle, brighter | "Hands, arms, feet and legs stay inside the vehicle. Ask me how I learned." |
| Between everything else | WATCHING | Head upright, slowly bobbing and glancing side to side, arms drifting | Dim blue-purple-pink cycle | *(silent)* |
| Every 10-15 s while the guest stays (never the same extra twice in a row) | STORY | Tells his story in three short beats, in order | Cycle, brighter | "I was the most feared sorcerer in the land." ... "Then a crow dropped a twig in my morning potion." ... |
| | SPELL | Both arms up, shaking, then slumps when it fails | Rainbow, then fizzle | "Ancient powers, hear me! Unbind Ulric!" ... "Nothing. Of course." |
| | TIP | Another safety tip he hasn't given this visit | Cycle, brighter | "Secure your hats, phones and anything loose." |
| On about 60% of visits, 5-12 s into watching (once per visit) | MIMIC | Copies the guest's arms like a mirror for up to 15 s; stops early once they hold still for 4 s | Cycle, brighter while talking | "Stop copying me. No, wait. I'll copy YOU." ... "Boring. Truly boring." |
| Guest waves | REACT | Waves back grudgingly, glancing at his hand | Cycle, brighter | "Waving. How original." |
| Guest gets too close | REACT | Recoils: jerks upright, shakes his head, arms up | Red flash | "Back up! This is my booth!" |
| Guest leaves (nobody in view for about 2 s) | FAREWELL | Nods | Cycle, brighter | "Enjoy the ride. I'll be here. Forever." |
| Guest raises both arms | *(no change)* | Nothing yet: detected but ignored until the team decides on a reaction | | |

Whenever he talks, his jaw opens and closes with the line.

**What can interrupt what:**
- **The guest leaving** stops whatever he's doing and goes to the farewell.
- **A new guest arriving** cuts the farewell short and starts a new visit.
- **Safety tips** (at the start, or as an extra) can only be interrupted by
  the guest leaving.
- **Waves** only get a reaction while he's watching. They're ignored during
  extras and mimic.
- **Getting too close** gets a reaction while he's watching, and also
  interrupts a story (even between beats), a spell or a mimic.
- **A reaction doesn't reset the 10-15 s wait** for the next extra, so a
  guest who keeps waving can't stop the stories and spells.
- He never says two lines at once.

The lines are **placeholders** until the real script is written. All of this
is set in `content/ulric/character.yaml` (see step 9).

---

## 8. Run the tests

```
.venv\Scripts\python -m pytest
```

It takes about a second and doesn't need any hardware. Everything should say
**passed**. Run it after changing any settings file.

---

## 9. Changing what Ulric says and does

| To change... | Edit |
|---|---|
| Lines, motions, light colors, timing | `content/ulric/character.yaml` |
| Recorded voice lines (WAV files) | put them in `content/ulric/audio/` and add `file: name.wav` to the line |
| How gestures are detected (e.g. how close is "too close") | `config/vision.yaml` |
| Servo limits, serial port | `config/hardware.yaml` |

After editing, run the tests (step 8), then restart the show. If a file has a
mistake, the show won't start and the message says which file and setting to fix.

---

## Quick fixes

| Problem | Try |
|---|---|
| "Not set up yet" | Run `./setup.bat` |
| Arduino not found | Check the USB cable; close other programs using it; pass `--port` |
| `ACK TIMEOUT` for a command | Upload the current sketch with `./upload_firmware.bat`; reliable retries require the updated firmware |
| Servos don't move but the window shows commands | Is the servo power supply on? Is its ground wired to the Arduino's GND? |
| A servo twitches | Check power and ground wiring first |
| No sound | Check the laptop volume and that you didn't pass `--no-audio` |
| Ulric never notices anyone | Stand in the middle of the camera view; check the camera is the right one (`--source`) |

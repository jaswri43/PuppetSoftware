# How to run Ulric

A step-by-step guide for running the show on the booth laptop. For details on
how anything works, see [README.md](README.md).

**Windows:** run the commands below from a terminal opened in this folder, or
double-click the `.bat` files.
**Mac:** use the `.sh` version of each script (`./setup.sh`, `./run.sh`,
`./upload_firmware.sh`) and `.venv/bin/python` instead of `.venv\Scripts\python`.

---

## 1. First-time setup (once per laptop)

1. Copy this project folder onto the laptop (or `git clone` it).
2. Run:
   ```
   .\setup.bat -Firmware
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
   upload_firmware.bat
   ```
4. Wait for **"Done."**

If it can't find the Arduino, check the cable, or name the port:
`upload_firmware.bat -Port COM3`.

---

## 3. Check and calibrate the hardware (once the puppet is built)

Turn on the servo power supply first. Run one tool at a time.

| What | Command |
|---|---|
| Test the lights (and servo jitter) | `.venv\Scripts\python tools\led_test.py` |
| Move one servo at a time | `.venv\Scripts\python tools\servo_test.py` |
| Move servos with sliders in a window | `.venv\Scripts\python tools\servo_sliders.py` |
| Calibrate each servo | `.venv\Scripts\python tools\calibrate.py` |
| Make Ulric do any action by hand (no camera) | `.venv\Scripts\python tools\puppeteer.py --backend serial` |

**Calibrating:**
1. Press `1`-`5` to pick a servo.
2. Use the arrow keys to move it.
3. Find **rest** first and press `r`. Then find the lowest safe angle and press
   `n` (min), then the highest safe angle and press `x` (max).
   - Ears and arms: rest = string slack but not loose. The shipped values
     come from the wiring team's bench test (rest 0, or 180 for the mirrored
     right-side servos). If a servo buzzes or gets warm while resting, move
     its rest a few degrees off the end.
   - Ears: set both so the head hangs **level** at rest, and give both the
     same amount of lift at max, or every nod will also tilt.
   - Jaw: rest = **closed**.
4. Press `q` to quit. It prints a few `REST_...` lines.
5. Paste those lines over the matching ones in
   `firmware/puppet_muscle/puppet_muscle.ino`, then do step 2 again.

---

## 4. Run the show

1. Plug in the Arduino and the webcam, and turn on the servo power supply.
2. Run:
   ```
   run.bat --backend serial
   ```
3. A debug window opens. Step into the middle of the camera's view: after
   about a second Ulric notices you.
4. To stop, press `q` in the debug window (or Ctrl+C in the terminal). The
   servos go to rest and the lights turn off.

**Other ways to run it:**

| Command | When |
|---|---|
| `run.bat` | Test without the Arduino (pretends to send commands) |
| `run.bat --backend serial --no-audio` | Run the show silently |
| `run.bat --backend serial --source 1` | Use a different webcam |
| `run.bat --backend serial --port COM3` | The Arduino isn't found automatically |

---

## 5. Reading the debug window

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

## 6. What Ulric does

A normal visit goes in this order:
**Notice → two safety tips → Watching**, then an extra (story, spell or
another tip) every 10-15 s until the guest leaves, then **Farewell**. Where a
moment has several lines, he picks one at random and doesn't repeat a line
until he has used them all.

| When | Show state | What he does | Lights | Example line |
|---|---|---|---|---|
| Nobody there | IDLE | Slumped asleep, head bobbing slowly as he breathes | Dim warm | *(silent)* |
| A guest stands in the middle of the view for about 1 s | NOTICE | Wakes up, lifts his head to face them, and eyes them suspiciously | Amber | "Oh. More of you." |
| Right after noticing | SAFETY | Wags a hand, looking at it, through two tips: "hands inside" every time, then one of the others | Amber | "Hands, arms, feet and legs stay inside the vehicle. Ask me how I learned." |
| Between everything else | WATCHING | Head upright, slowly bobbing and glancing side to side, arms drifting | Dim warm | *(silent)* |
| Every 10-15 s while the guest stays (never the same extra twice in a row) | STORY | Tells his story in three short beats, in order | Amber | "I was the most feared sorcerer in the land." ... "Then a crow dropped a twig in my morning potion." ... |
| | SPELL | Both arms up, shaking, then slumps when it fails | Rainbow, then fizzle | "Ancient powers, hear me! Unbind Ulric!" ... "Nothing. Of course." |
| | TIP | Another safety tip he hasn't given this visit | Amber | "Secure your hats, phones and anything loose." |
| On about 60% of visits, 5-12 s into watching (once per visit) | MIMIC | Copies the guest's arms like a mirror for up to 15 s; stops early once they hold still for 4 s | Amber while talking | "Stop copying me. No, wait. I'll copy YOU." ... "Boring. Truly boring." |
| Guest waves | REACT | Waves back grudgingly, glancing at his hand | Amber | "Waving. How original." |
| Guest gets too close | REACT | Recoils: jerks upright, shakes his head, arms up | Red flash | "Back up! This is my booth!" |
| Guest leaves (nobody in view for about 2 s) | FAREWELL | Nods | Amber | "Enjoy the ride. I'll be here. Forever." |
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
is set in `content/ulric/character.yaml` (see step 8).

---

## 7. Run the tests

```
.venv\Scripts\python -m pytest
```

It takes about a second and doesn't need any hardware. Everything should say
**passed**. Run it after changing any settings file.

---

## 8. Changing what Ulric says and does

| To change... | Edit |
|---|---|
| Lines, motions, light colors, timing | `content/ulric/character.yaml` |
| Recorded voice lines (WAV files) | put them in `content/ulric/audio/` and add `file: name.wav` to the line |
| How gestures are detected (e.g. how close is "too close") | `config/vision.yaml` |
| Servo limits, serial port | `config/hardware.yaml` |

After editing, run the tests (step 7), then restart the show. If a file has a
mistake, the show won't start and the message says which file and setting to fix.

---

## Quick fixes

| Problem | Try |
|---|---|
| "Not set up yet" | Run `.\setup.bat` |
| Arduino not found | Check the USB cable; close other programs using it; pass `--port` |
| Servos don't move but the window shows commands | Is the servo power supply on? Is its ground wired to the Arduino's GND? |
| A servo twitches | Check power and ground wiring first |
| No sound | Check the laptop volume and that you didn't pass `--no-audio` |
| Ulric never notices anyone | Stand in the middle of the camera view; check the camera is the right one (`--source`) |

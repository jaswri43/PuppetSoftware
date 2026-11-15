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
   setup.bat -Firmware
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
| Calibrate each servo | `.venv\Scripts\python tools\calibrate.py` |

**Calibrating:**
1. Press `1`-`4` to pick a servo.
2. Use the arrow keys to move it.
3. Find **rest** first and press `r`. Then find the lowest safe angle and press
   `n` (min), then the highest safe angle and press `x` (max).
   - Head and arms: rest = string slack but not loose.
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

## 6. Run the tests

```
.venv\Scripts\python -m pytest
```

It takes about a second and doesn't need any hardware. Everything should say
**passed**. Run it after changing any settings file.

---

## 7. Changing what Ulric says and does

| To change... | Edit |
|---|---|
| Lines, motions, light colors, timing | `content/ulric/character.yaml` |
| Recorded voice lines (WAV files) | put them in `content/ulric/audio/` and add `file: name.wav` to the line |
| How gestures are detected (e.g. how close is "too close") | `config/vision.yaml` |
| Servo limits, serial port | `config/hardware.yaml` |

After editing, run the tests (step 6), then restart the show. If a file has a
mistake, the show won't start and the message says which file and setting to fix.

---

## Quick fixes

| Problem | Try |
|---|---|
| "Not set up yet" | Run `setup.bat` |
| Arduino not found | Check the USB cable; close other programs using it; pass `--port` |
| Servos don't move but the window shows commands | Is the servo power supply on? Is its ground wired to the Arduino's GND? |
| A servo twitches | Check power and ground wiring first |
| No sound | Check the laptop volume and that you didn't pass `--no-audio` |
| Ulric never notices anyone | Stand in the middle of the camera view; check the camera is the right one (`--source`) |

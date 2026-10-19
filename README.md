# PuppetSoftware

Laptop "brain" for a marionette-style animatronic in a ride queue. A webcam
watches guests; MediaPipe pose detection drives presence tracking and gesture
classification; events turn into simple text commands sent over USB serial to
an Arduino that pulls four strings (head, left arm, right arm, jaw) and runs a
WS2812B LED strip.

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
python -m puppet --backend serial --port COM3   # real Arduino (untested until hardware arrives)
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
- **Bottom right:** the last 10 serial lines sent.

## Where every setting lives

| What | File | Key |
|------|------|-----|
| Theme (character), backend, log dir | `config/app.yaml` | `theme`, `backend`, `log_dir`, `recent_lines` |
| Serial port / baud / READY wait | `config/hardware.yaml` | `serial.*` |
| Loop rate, servo deadband | `config/hardware.yaml` | `output.rate_hz`, `output.min_change_deg` |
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
  `FX:FIZZLE|RAINBOW|FLASH <RRGGBB>`; newline-terminated, 115200 baud).
- `output/rig.py` maps a normalized position (0 = rest, 1 = full pull) to an
  angle: linear from `rest` toward `max` (or toward `min` with `invert: true`),
  clamped to `[min, max]`. It sends at most one line per servo per tick, and
  only when the angle moves at least `min_change_deg`. Returning exactly to
  rest always sends. All servos are sent to rest on startup.
- `reactions.py` is the **temporary** milestone-1 event → action mapper. After
  a reaction's `hold_s`, the servos it moved return to rest. It will be
  replaced by the character state machine.
- `SerialBackend` auto-detects the port, waits for `READY`, and logs any
  `ERR <line>` replies. **It has not been tested against real hardware yet.**

## Tests

```bash
pytest
```

The tests use synthetic poses with explicit timestamps and don't need a webcam.
They cover presence, primary-guest tracking, all three gestures, rig mapping/clamping/send-on-change,
the protocol, the reaction mapper, and config validation.

# Ulric the Unbound: Project Spec

**Last updated: November 30, 2026 (handoff to the club).** Merged from the mechanical/general, software, and creative chats, with conflicts between them resolved by Jason.

**How to use this file:** This is the team's record of what was decided and why. It was originally kept as the shared reference for the project's AI chats, which is why it's written as a list of decisions. If anything elsewhere conflicts with it, point out the conflict instead of guessing, and when a decision changes, update this file. For how to run the booth, see `HOW_TO_RUN.md`; for how the software works, see `README.md`.

---

## 1. Team and project

- **Club:** UF Theme Park Engineering and Design (TPED), Interactive Design team. Team name: The Puppet Masters.
- **Members:** Jason Wright (software lead), Mason Levy (electronics and design), Alex Schunko (mechanical lead).
- **Goal:** a string-driven marionette animatronic that gives ride safety information in character, reacting to guests with computer vision. It is a semester proof of concept.
- **Budget:** $80 maximum; the club asked to stay as far below that as possible.

## 2. Character and story

- **Theme is final: Ulric the Unbound.** The backstory below may still be revised by the team.
- **Ulric:** once the most feared sorcerer in the land. A crow dropped a twig into his morning potion while his head was turned; he drank it and was turned into a marionette, trapped in an "indestructible" carnival-style booth.
- **Personality:** bitter, sarcastic, abrasive.
- **Purposes:** give ride safety tips; tell his story (bitterly); mock guests based on what they *do*, never how they look (no jokes about height or appearance); cast failed escape spells (lights and sound change, nothing else happens).
- **Safety messages to cover:** keep hands, arms, feet, and legs inside the vehicle; stay seated with your back against the seat until the ride comes to a complete stop; secure hats, phones, and loose items; if your restraint won't close, tell an attendant.

## 3. Placement and guest interaction

- **Placement (decided):** beside the ride's final load gate or grouper stop, where guests wait just before boarding. Interactions last a few seconds up to a 30–60 s dispatch cycle.
- **Laptop:** beside the booth so its speakers can be heard (decided).
- **Proposed, not confirmed:** booth on the end wall facing the waiting party; puppet window at about 4.5–5 ft (eye level); camera on top, tilted down; a floor stop marker about 4–5 ft from the booth with a "next party" line about 3 ft further back; show cycle runs per party rather than per person.

## 4. Booth (structure)

- **Frame:** 1/2 in wooden dowels joined by 3D-printed corner pieces (frame exists).
- **Walls and roof:** cardboard (decided), possibly covered in felt. No extra support under the electronics: the parts are light and spread out, and the camera sits directly above a wooden dowel. The booth has side walls as well as a back wall (decided).
- **Booth dimensions:** measure the built dowel frame (the 11 × 15 × 12 in figure was from an early sketch).
- **No enclosed electronics bay:** the servos, Arduino, and power supply sit on top of the roof, hidden from guests by a sign along the top front edge (called the marquee or valance), which also holds the webcam.
- **Strings** pass through holes in the roof down to the puppet.
- **Cables** (Arduino USB, webcam USB, power cord) run off the back edge to the laptop and outlet.

## 5. Puppet (mechanical)

- **Body:** 3D-printed skeleton, head, and torso (printed). The torso is a fixed stand on its own base, attached to the stage floor; it does not hang or sway.
- **Measurements (from CAD):** body height 6.125 in; left arm, body to hand tip, 7.264 in; hand-to-hand wingspan 17.586 in; shoulder piece about 4.7 in wide; torso column about 2.9 × 1.8 in; base about 4.0 × 3.0 in. Head approximately 2.8–2.9 in tall, 2.3–2.6 in wide, 3.3 in deep; gap from bottom of head to top of torso about 0.85 in.
- **Head (changed November 16, 2026):** two strings, one tied to each ear, each pulled by its own micro servo on the roof (this replaces the single MG996R string near the forehead). Both strings slack: head slumped. Both fully pulled: head upright, facing straight ahead (it can't look up past that). Pulling the left ear more than the right makes him look left, and vice versa; the bench test keeps one ear fully pulled and drops the other so he doesn't slump. Any play in the joint gives a slight natural wobble and settle.
- **Arms:** one string per hand, one MG996R each. Loose chain-link joints, so the arms move floppily and are rarely at their full 7.26 in extension. A full pull puts the hands at about eye level. Strings only pull; gravity lowers the arms. A little weight in the hands helps them fall naturally.
- **Jaw:** micro servo inside the head (SG90-class, free), no string. Opens under the beard, synced to audio loudness. Closed at 90°; opens toward lower angles (45° natural full open, 62° half, 40° scream).
- **Strings:** polycord (braided fishing line is the upgrade if stretch is a problem).
- **Servo speed:** a full sweep takes about 0.5 s. The wiring team's bench test uses the full 0–180° on the string servos (0 = slack, 180 = full pull; the left-ear and right-arm servos are mounted mirrored, so slack is 180 and full pull is 0). If a servo buzzes or heats at an end, back it off a few degrees.
- **Spools:** ear spool or horn size for the micro servos to be determined by testing. Arm spool size to be determined by testing a real arm (options considered: 3 in upright with a slot through the roof, or about 4.5 in flat). The jaw has no spool.

## 6. Electronics and power

- **Servos:** 4× MG996R bought (Deegoo 4-pack); 2 used (left arm, right arm), 2 spares. Three micro servos: the jaw and one per ear.
- **Microcontroller:** Arduino Uno R3, powered by USB from the laptop only.
- **Power supply:** Henxlco 5V 10A (50W) adapter with a screw-terminal jack adapter. Output not yet verified; its light did not turn on, so measure the output with a multimeter before use.
- **Power split:** all red (+5V) wires twisted together under the jack adapter's + screw; all ground wires under the − screw, including one wire to an Arduino GND pin. No lever connectors. The capacitor is optional, added only if servos twitch or LEDs glitch.
- **Rules:** never connect the supply's 5V to the Arduino's 5V pin; servo power never goes through breadboard rails; the breadboard is only for signal wiring (the LED resistor).
- **Small parts:** from the ELEGOO UNO R3 Super Starter Kit (jumper wires, breadboard, 330 Ω resistor, SG90).
- **Pins (from the wiring team's bench test):** left ear D10, right ear D9 (swapped from the bench test to match the puppet as wired), jaw D11, left arm D12, right arm D13, LED data D6 through a 330 Ω resistor (the LED pin wasn't in the bench test; D6 is free). D13 is also the onboard LED, which the bootloader blinks on reset, so the right arm may twitch once at startup; move it to D5 if that's a problem.

## 7. Lights

- **Strip:** BTF-Lighting WS2812B, 1 m, **60 LEDs**, GRB order, IP30, individually addressable, around the top edge of the stage, shining down on Ulric. Firmware must be set to 60 LEDs.
- **Brightness** capped around 30–40% for power; the demo's blue ambient mode
  runs at 25% with a 60-LED gradient footprint (20-LED core plus 20-LED fade
  shoulders on each side) of darker blue moving slowly around the strip. Its
  opening three-LED moonlight sweep takes about 18 seconds per
  lap.
- Center-based effects use LED 28 (zero-based index 27) as the strip center.
- The backstory `BATTLE` effect uses green on the strip's early LEDs and purple
  on the later LEDs, with a blended front that surges almost end-to-end before
  returning to LED 28.
- **Effects run on the Arduino** by name (FIZZLE, RAINBOW, FLASH, FADE,
  FADETO, FADEAMBIENT, CANDLE, CANDLEOUT, CANDLEIN, SOLID, EDGEOUT, BATTLE, MOON,
  LIGHTNING, AMBIENT, SWEEP, OFF)
  plus solid colors. Lightning flashes white
  at the usual brightness cap, then restores its configured ambient color.
- **Proposed palette, not confirmed:** purple (7D4CC9) for Ulric's own magic, amber (E0A44A) while he talks, red (E0584A) for alarm, teal when the curse is in control, rainbow only for the escape spell.

## 8. Audio

- **Plays through the laptop's own speakers** (no separate speaker, to save budget). The laptop sits beside the booth, speakers facing guests, not hidden in a pedestal. Quiet in a noisy queue: keep lines short and punchy.
- **Pre-recorded clips,** with several variations per situation.
- **Jaw sync:** a loudness envelope from dialogue audio, sampled about every
  30 ms. Ambience and sound effects can play concurrently and do not drive the
  jaw. During guest mimic, local microphone RMS drives the jaw; by default the
  Windows system input device is used, with `--mic-device` as an override.
- **Ambient bed:** loops through the active scene, including the demo's
  sleep-and-mimic interaction, and stops when the show returns to idle.
- **Recordings:** all of Ulric's lines are recorded and in
  `content/ulric/audio/` (greeting, backstory, the full ride-safety speech
  plus five clips cut from it, two failed spells, mimic lines, hello,
  back-up, goodbye, snore, yell, thunder, scream, ambience).
  `content/ulric/audio/README.md` lists every file and where it's used.

## 9. Software

- **Architecture:** the laptop is the brain (Python, OpenCV, MediaPipe Pose, pyserial, an audio player); the Arduino only executes commands. Flow: camera → pose → presence and gestures → events → show logic → rig → serial.
- **Hardware config:** two micro servos pulling the ear strings (left ear, right ear), two MG996Rs on spools (left arm, right arm), and the jaw as a direct micro servo with no spool; 60 LEDs. `config/hardware.yaml` and the firmware should match this.
- **Head mixing:** content animates `head` (0.0 slumped to 1.0 upright, facing forward) and `tilt` (−1.0 to 1.0, 0.0 level, positive looks toward Ulric's left by raising his left ear); the rig mixes them into the two ear servos (`head.tilt_range` in `config/hardware.yaml` sets how far apart a full tilt moves the ears).
- **Content outside code:** lines, audio files, colors, motions, and mimic settings in `content/ulric/character.yaml`; vision thresholds in `config/vision.yaml`; servo calibration and serial settings in `config/hardware.yaml`.
- **Motion:** content uses normalized positions (0.0 rest to 1.0 fully raised); the rig converts them to calibrated angles. The laptop streams servo targets at about 40 Hz.
- **Serial protocol (115200 baud, newline-terminated):** `LEAR:`, `REAR:`, `LARM:`, `RARM:`, `JAW:` with 0–180; `LED:<RRGGBB>`; `FX:FIZZLE`, `FX:RAINBOW`, `FX:FLASH <RRGGBB>`, `FX:FADE <RRGGBB>`, `FX:FADETO <RRGGBB>`, `FX:FADEAMBIENT <RRGGBB>`, `FX:CANDLE <RRGGBB>`, `FX:CANDLEOUT <RRGGBB>`, `FX:CANDLEIN <RRGGBB>`, `FX:SOLID <RRGGBB>`, `FX:EDGEOUT <RRGGBB>`, `FX:BATTLE`, `FX:MOON`, `FX:LIGHTNING <RRGGBB>`, `FX:AMBIENT <RRGGBB>`, `FX:SWEEP <RRGGBB>`, `FX:OFF`; `PING` → `PONG`. Arduino prints `READY` on boot, replies `ERR <line>` to bad input, clamps angles to 0–180. Watchdog: no command for 1.5 s eases servos to rest and dims LEDs; the laptop heartbeats at least every 0.5 s.
- **Vision:** MediaPipe Tasks PoseLandmarker (full model, lite fallback), up to 2 people, the guest is picked by closeness (shoulder width) and nearness to the center of the view, then tracked stickily so they aren't swapped for someone passing by. Gesture distances measured in shoulder widths.
- **Detections working:** arriving (centered about 1 s), lingering (about 8 s), leaving (no one for about 2 s), wave (3 side-to-side reversals within about 1.5 s), arms up (both wrists above head), too close (shoulders over about 45% of frame width).
- **Known issue:** sticky tracking (`PrimaryTracker`) fixed most guest confusion, but if two people cross very close together the tracker can still follow the wrong one.
- **Built:** Arduino firmware (`firmware/puppet_muscle/puppet_muscle.ino`) with acknowledged, retried commands; real serial backend (`--backend serial`; mock is default); the automatic show, the scripted demo and sleep/wave/mimic mode; bench tools `servo_test`, `servo_sliders`, `calibrate`, `led_test` (with a jitter test) and `color_picker`; `puppeteer` and `mimic_test`; one-command setup scripts; 249 automated tests.
- **Arms-up:** detected, but Ulric doesn't react to it; no reaction was decided (it's unlikely unprompted in a queue). Add one under `show.reacts` in `character.yaml` if wanted.
- **Show states:** Idle, Notice, Watching, React, Safety, Mimic, Sleep, Story, Spell, Farewell, plus three modes: the automatic show (key 7 or `--auto`: sleeps until a guest arrives, runs a visit, sleeps again; this is the booth mode), the Enter-started demo sequence, and sleep/wave/mimic (key 4). A blank Enter in the show terminal starts the demo from a normal show state; pressing it again during sleep restarts the routine. The demo ends in sleep; a wave starts `UlricHello.wav` then persistent arm mimic, and guest-left returns Ulric to sleep.
- **Mimic mode:** normal visits may still use the configured optional mimic. In the demo interaction, arm mimic persists until the guest-left event. Local microphone RMS drives the jaw; pose landmarks do not provide reliable mouth-opening data, so the head stays upright with a slight nod.
- **Thresholds** need retuning at the real camera height and with kid-height guests.

## 10. Costume

- **Materials:** felt only; large black and purple sheets ordered. No sewing: hot glue, fabric glue, super glue, staples, tape. Skin painted with tan paint.
- **Pieces:** felt robe of two trapezoid panels (7 in top, 9 in bottom, 6 in tall, 1.4 in neck notch, top 1.75 in of each side left open for the shoulder rings); two sleeves (4 in top, 5.5 in bottom, 4.5 in long, glued to the first arm block); hat cone (4 in radius, 112° sector, cardstock liner, string hole at tip) and brim (2.25 in outer radius); white beard glued to the jaw so it moves; white mustache on the fixed face; black trim and 6–8 black stars.
- **Stencils:** `ulric_felt_stencils.pdf` (three letter-size pages at true scale).
- **Next step:** paper mockup and motion test before cutting felt.
- **Open:** beard material (felt vs. stuffing or cotton); whether felt covers the outside walls; final color layout (proposed: black inside walls, floor, trim, stars; purple robe, sleeves, hat, valance).

## 11. Budget (submitted)

| Item | Cost |
|---|---|
| Power adapter (Henxlco 5V 10A) | $15.99 |
| Servos (MG996R 4-pack) | $17.98 |
| LED strip (BTF WS2812B, 1 m) | $7.99 |
| Wooden dowels | $9.99 |
| Webcam | $9.99 |
| Micro servo (jaw), Arduino, breadboard, polycord, PLA, laptop | $0 |
| **Total** | **$61.94** |

Remaining for costume and decor: about $18 before tax (about $12.80 if tax counts toward the $80), minus the cost of the felt already ordered. The older project hub tracker is out of date; use this table.

## 12. Open decisions

- Ear micro servos: model and whether they add any cost to the budget table.
- Whether the string servos can rest at their 0°/180° ends without buzzing or heating (test on the rig).
- Ulric's backstory revisions, voice lines, interactions, and movements (being workshopped).
- Front window open vs. covered.
- Final show state map, light palette, and mimic details.
- Whether to add a "curse in control" theming layer (teal light, stiff motion, then snapping back).
- Interaction ideas beyond wave and too close (prompted raised hand, prompted bow, thumbs-up, group-size reaction, looking away, phone held up).
- How to make the interaction obvious to guests (Ulric-led prompts, floor footprints, an "Ulric is watching" sign).
- Whether a PCA9685 servo board is needed (depends on the jitter test).

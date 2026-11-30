# Build instructions

How to build Ulric's puppet, booth and electronics. Once it's built, follow
[HOW_TO_RUN.md](HOW_TO_RUN.md) to set up the laptop, flash the Arduino and
calibrate. The design decisions behind all of this are in
[ulric_project_spec.md](ulric_project_spec.md).

<img width="2785" height="2098" alt="Build photo" src="https://github.com/user-attachments/assets/39993fab-749d-4930-8038-cf4c62025987" />

**Demo video:** https://drive.google.com/file/d/14Ihypi3EHbaxb9M0R6yDnxfok0REO1Sw/view?usp=sharing

## 1. Parts list

| Part | Qty | Link |
|---|---|---|
| 5 V power adapter (5 V 10 A) | 1 | [Amazon](https://www.amazon.com/dp/B0GYJCZNHM) |
| MG996R servos (arms) | 2 | [Amazon](https://www.amazon.com/dp/B0D7M2Y2BR) |
| Micro servos (two ears, jaw) | 3 | [Amazon](https://www.amazon.com/dp/B07MLR1498) |
| WS2812B addressable LED strip (1 m, 60 LEDs) | 1 | [Amazon](https://www.amazon.com/dp/B088BRY2SH) |
| 1/2" × 12" wooden dowels | 12 | [Amazon](https://www.amazon.com/dp/B0DLJWNVL1) |
| USB webcam | 1 | [Amazon](https://www.amazon.com/dp/B089NVTG1X) |
| Arduino Uno (and its USB cable) | 1 | |
| Wires and Wago connectors | | |
| 330 Ω resistor (LED data line) | 1 | |
| Paracord (or polycord) for the strings | | |
| Acrylic paint | | [Amazon](https://www.amazon.com/dp/B007T7CH44) |
| Purple fabric | | [Amazon](https://www.amazon.com/dp/B0G4TR8N9J) |
| Black fabric / felt | | [Amazon](https://www.amazon.com/dp/B0G3QKSCST) |
| Cardboard, black paint or construction paper | | |
| Nuts, washers and bolts (servo mounts) | | |
| A metal twist tie (jaw linkage) | 1 | |
| A laptop | 1 | |

## 2. 3D-printed parts

All the CAD is in Onshape:
[Ulric Onshape document](https://cad.onshape.com/documents/9d2eb7f3b41482ac4abaa013/w/40a498c6a9a7aa55ae583ae8/e/446ae649e6960f38b21ca222?renderMode=0&uiState=6b0cd34dca2358cca5923948).
The **PRINT** assembly tab has every part that needs printing: the puppet,
the eight frame corner connectors, the custom servo horns, the servo mounts
and the loop rings.

Assembly view (warning: very disturbing):

<img width="1585" height="1777" alt="Onshape assembly view of the puppet" src="https://github.com/user-attachments/assets/90abb2bc-c2a3-4a5b-ac47-b33c4d7f87d6" />

## 3. The puppet

1. Print and paint Ulric, then assemble his parts.
2. The body is one piece.
3. Pegs press-fit to hold the top and bottom halves of the head together
   (glue them if they're too loose).
4. Glue the ball-joint pieces into their holes. The body piece should tilt
   forwards.

### Jaw servo (inside the head)

1. Use the one-prong servo horn. Make sure 0° points toward the top of the
   head and 90° points straight ahead toward the nose.
2. Tap the plastic in the top of the head with the servo screws and pliers,
   then fasten the servo in place. (This is fiddly.)
3. Use a metal twist tie as the linkage between the servo horn and the mouth.
   The mouth should be **shut when the servo is at 90°**. As the horn rotates
   toward 40° it pulls on the jaw and opens the mouth. (The software's jaw
   range is set to match: closed at 90, fully open at 45.)
4. Route the servo's wire up through the hole in the head and through the
   top plate.

<img width="1117" height="1305" alt="Head and jaw photo" src="https://github.com/user-attachments/assets/97930847-bcfc-47f7-81d6-8ef84db7b400" />

## 4. The booth

1. Build the frame from the wooden dowels and the eight printed corner
   connectors.
2. Cut cardboard to cover the floor, back wall and ceiling. For the sides,
   cardboard works, or make curtains like we did.
3. Paint the cardboard black, or cover it with black construction paper.

## 5. Strings and servo mounts

1. Print the custom servo horns, servo mounts (these need nuts, washers and
   bolts) and loop rings.
2. For each string: put a loop ring around it, tie one end to the top plate,
   and run the other end down through Ulric's hand. If you use paracord, melt
   the end with a lighter after threading it through. This works like a
   pulley: the servo travels the same distance but pulls twice as much rope.

<img width="2785" height="2098" alt="Strings photo 1" src="https://github.com/user-attachments/assets/82afdcb1-d67c-4c62-b7df-f92abce86134" /><img width="2785" height="2098" alt="Strings photo 2" src="https://github.com/user-attachments/assets/67b24811-b67f-4438-bd04-c216a484dd29" />

## 6. LEDs

Mount the LED strip around the ceiling of the booth (or wherever you like).
Try to put LED 28 (the 28th LED from the input end) at the center, since the
center-out lighting effects start there. If you can't, change
`CENTER_LED_INDEX` in the firmware instead (it counts from 0, so LED 28 is
index 27).

## 7. Electronics

Lay out the electronics board on the booth roof. Eyeball or measure where the
servos go so their strings line up with Ulric's ears and hands. Wire the
servos and LEDs to these Arduino pins (they're set at the top of
`firmware/puppet_muscle/puppet_muscle.ino`):

| Part | Arduino pin | Firmware constant |
|---|---|---|
| Left ear servo (micro, mounted mirrored) | D10 | `PIN_LEAR` |
| Right ear servo (micro) | D9 | `PIN_REAR` |
| Jaw servo (micro, inside the head) | D11 | `PIN_JAW` |
| Left arm servo (MG996R) | D12 | `PIN_LARM` |
| Right arm servo (MG996R, mounted mirrored) | D13 | `PIN_RARM` |
| LED strip data, through a 330 Ω resistor | D6 | `PIN_LEDS` |

The strip has 60 LEDs (`NUM_LEDS`), and the center LED is index 27
(`CENTER_LED_INDEX`).

**Power, the important part:**

- The 5 V supply powers **all the servos and the LED strip, but NOT the
  Arduino**. The Arduino is powered by the laptop's USB cable.
- Make a **common ground** shared by everything: the supply's ground goes to
  the servos, the LEDs **and an Arduino GND pin**. Without it the servos
  twitch or ignore commands.
- Never connect the supply's 5 V to the Arduino's 5V pin.

More wiring detail (current draw, the resistor's placement, why D13 twitches
at startup) is in the README under
[Hardware bring-up](README.md#hardware-bring-up).

Tape down the wires and build a small enclosure for the electronics, like
this one (you can probably do better than ours):

<img width="1580" height="2098" alt="Electronics photo" src="https://github.com/user-attachments/assets/a15e56d4-2ba5-45e7-88c9-b6152a09410e" />

## 8. Finishing

1. Make a sign to go along the top front edge of the booth. It hides the
   electronics and holds the webcam.
2. Follow [HOW_TO_RUN.md](HOW_TO_RUN.md) to set up the laptop and upload the
   firmware. Expect to recalibrate the servos (step 3 there), since every
   build's strings sit a little differently.

<img width="1580" height="2098" alt="Finished build photo 1" src="https://github.com/user-attachments/assets/1d1c41a6-2ed9-41ae-b764-5516122e7708" /><img width="2785" height="2098" alt="Finished build photo 2" src="https://github.com/user-attachments/assets/38048c7f-0620-4f5d-8e71-d74a66c5ff9f" />

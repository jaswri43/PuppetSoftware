# Ulric's audio

Put 16-bit PCM WAV files here (mono or stereo, any sample rate). The demo intro
uses the ambience, thunder, yell, greeting, backstory, ride-safety, snore, and
hello recordings here.

```yaml
situations:
  demo_intro:
    ambience: {file: demo_ambience.wav, volume: 0.5}  # loops while active
  demo_lightning:
    sound:
      - {file: thunder.wav, volume: 1.0}
      - {file: UlricYell.wav, volume: 1.0}  # sound effects overlap
  demo_greeting:
    lines:
      - {text: "Ulric greeting", file: UlricGreeting.wav, volume: 1.0}
  demo_backstory:
    lines:
      - {text: "Ulric backstory", file: UlricBackstory.wav, volume: 1.0}
  demo_ride_safety:
    lines:
      - {text: "Ulric ride safety", file: UlricRideSafety.wav, volume: 1.0}
    sound_cues:
      - at_s: 30.75
        sound: {file: Scream.wav, volume: 1.0}
  demo_sleep_transition:
    sound_loop: {file: UlricSnore.wav, volume: 1.0, gap_s: 0.75}
  demo_wave_back:
    lines:
      - {text: "Ulric hello", file: UlricHello.wav, volume: 1.0}
```

Save your own recordings with those filenames, or change the corresponding
entries in `../character.yaml`. The lightning plays thunder and Ulric's yell
together; the ambience loops beneath them and continues throughout the routine
and its sleep-and-mimic interaction, until the show returns to idle. The
greeting recording plays after the lightning sequence; after it ends, the demo waits two seconds and starts
UlricBackstory.wav. Two seconds after the backstory, it starts
UlricRideSafety.wav. At the end of ride-safety, the show enters sleep and loops
UlricSnore.wav with a 0.75-second silence between repetitions. A guest wave
triggers UlricHello.wav; after it ends, Ulric mimics the guest until they leave.
The greeting, backstory, ride-safety, and hello recordings are dialogue tracks;
only dialogue drives jaw movement during those clips, except for timed jaw
cues. During mimic, local microphone RMS drives the jaw. The timed Scream.wav
effect plays over the ride-safety dialogue and does not affect jaw movement.
Lightning uses a separate timed two-second jaw-open cue.

The microphone stays local. The show automatically uses the Windows default
recording device, so manual selection is only needed if the webcam microphone
isn't the default. Run
`.venv\Scripts\python -m sounddevice` to list input devices. Pose landmarks do
not measure mouth opening reliably, so head motion is not mimicked and the head
stays straight.

Set each audio file's `volume` independently from `0.0` (silent) to `1.0`
(original level); for example, `0.5` halves the sample amplitude. This playback
gain does not alter the dialogue envelope that drives the jaw.

If a dialogue file is not present, the program warns and uses a silent
stand-in, which still moves the jaw. Missing ambience or sound-effect files
warn and are skipped. Edit ambient WAVs to have a smooth loop point.

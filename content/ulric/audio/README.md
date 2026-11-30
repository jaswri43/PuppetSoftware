# Ulric's audio

Every sound Ulric makes is a WAV file in this folder, referenced by name from
`../character.yaml`. Files must be **16-bit PCM WAV** (mono or stereo, any
sample rate).

## What each file is for

| File | Kind | Used by (situation in `character.yaml`) |
|---|---|---|
| `demo_ambience.wav` | ambience (loops) | resting state, `demo_intro`, `asleep` |
| `thunder.wav` | sound effect | `demo_lightning`, `notice` (the lightning that wakes him) |
| `UlricYell.wav` | sound effect | `demo_lightning`, `notice` (plays together with the thunder) |
| `UlricGreeting.wav` | dialogue | `demo_greeting`, `greeting` |
| `UlricBackstory.wav` | dialogue (34 s) | `demo_backstory`, `story` |
| `UlricRideSafety.wav` | dialogue (61 s) | `demo_ride_safety` (the full speech, demo only) |
| `UlricSafety1Listen.wav` ... `UlricSafety5Dark.wav` | dialogue | `safety_listen`, `safety_seat`, `safety_limbs`, `safety_belongings`, `safety_dark`: the ride-safety speech cut into five clips for the automatic show |
| `Scream.wav` | sound effect (timed cue) | `demo_ride_safety` at 30.75 s, `safety_limbs` at 5.65 s |
| `UlricSnore.wav` | sound loop | `demo_sleep_transition`, `demo_sleep`, `asleep` |
| `UlricHello.wav` | dialogue | `demo_wave_back`, `wave` (reaction to a wave) |
| `BACKUP.wav` | dialogue | `too_close` (reaction to a guest getting too close) |
| `UlricGoodbye.wav` | dialogue | `farewell` |
| `FailedGetOutOfJailFreeSpell.wav` | dialogue | `spell_moon` |
| `GeneralSpellFailed.wav` | dialogue | `spell_fail` (follows `spell_moon`) |
| `FailedVoodooReleaseSpell.wav` | dialogue | `spell_voodoo` (the failure "agh" is at 3.45 s) |
| `MimicCurse.wav` | dialogue | `mimic_start` |
| `MimicCurseLifted.wav` | dialogue | `mimic_end` |
| `MadAtMimic.wav` | dialogue | `mimic_mad` |
| `easter_egg.wav` | *(not used yet)* | recorded, but nothing in `character.yaml` plays it |

Despite its name, `BACKUP.wav` isn't a backup copy of anything: it's Ulric
telling a guest to back up. Don't delete it.

## The four kinds of sound

```yaml
situations:
  example:
    lines:                                              # dialogue: drives the jaw
      - {text: "Subtitle text", file: MyLine.wav, volume: 1.0}
    ambience: {file: demo_ambience.wav, volume: 0.5}    # loops under everything
    sound:                                              # one-shot effects, start with the situation
      - {file: thunder.wav, volume: 1.0}
    sound_cues:                                         # one-shot effects at a time into the situation
      - at_s: 5.65
        sound: {file: Scream.wav, volume: 1.0}
    sound_loop: {file: UlricSnore.wav, volume: 1.0, gap_s: 0.75}  # repeats with a gap; moves the jaw
```

- **Dialogue** (`lines`) is the only kind that drives the jaw (plus
  `sound_loop`, so he "snores" with his mouth). Two lines never overlap. The
  `text` is shown as a subtitle in the debug window.
- **Ambience** loops until the show changes scene or returns to rest. Edit
  ambience WAVs so they loop smoothly.
- **Sound effects** (`sound`, `sound_cues`) play over everything and don't
  move the jaw. Use `jaw_open_s` or `jaw_cues` in the situation if the jaw
  should open for a yell or a scream.
- `volume` goes from `0.0` (silent) to `1.0` (as recorded). It doesn't change
  how far the jaw opens.

## Adding or replacing a recording

1. Save it here as a 16-bit PCM WAV.
2. To replace a line, give it the same filename. To add one, add
   `{text: "...", file: NewFile.wav, volume: 1.0}` to a situation's `lines:`
   in `character.yaml`. If a situation has several lines, Ulric picks one at
   random each time.
3. Run the tests (`.venv\Scripts\python -m pytest`), then restart the show.

If a dialogue file is missing, the show warns and uses a silent stand-in that
still moves the jaw for about as long as the text takes to say. Missing
ambience or sound-effect files are skipped with a warning.

## Microphone (sleep/wave/mimic mode)

While Ulric copies a guest's arms in sleep/wave/mimic mode (key `4`, or the
end of the demo), the laptop microphone's loudness moves his jaw. The sound
stays on the laptop; nothing is recorded or sent anywhere. It uses the
system's default recording device. To pick another, list devices with
`.venv\Scripts\python -m sounddevice` and pass `--mic-device <number>` to
`run.bat`.

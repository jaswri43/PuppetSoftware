# Ulric's voice recordings

Put WAV files here (16-bit PCM, mono or stereo, any sample rate) and point a
line at one in `../character.yaml`:

```yaml
lines:
  - {text: "Oh. More of you.", file: notice_1.wav}
```

Lines without a `file:` (or whose file is missing) play as silent stand-ins,
so recordings can be added one at a time. The text is still shown as a
subtitle in the debug window.

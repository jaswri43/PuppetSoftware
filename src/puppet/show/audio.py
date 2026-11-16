"""Voice lines: laptop-speaker playback and the loudness envelope that drives the jaw.

Every line becomes a Clip when the show starts. A line with a WAV file gets
its samples and a loudness envelope (one value every ENVELOPE_STEP_S). A line
without one, or whose file is missing, becomes a silent stand-in: no sound,
a duration estimated from its word count, and a made-up envelope so the jaw
still moves. Real recordings drop in by adding `file:` to the line.
"""

from __future__ import annotations

import logging
import random
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from puppet.config import Line

log = logging.getLogger(__name__)

ENVELOPE_STEP_S = 0.03
WORDS_PER_S = 2.6       # stand-in speaking rate
SYLLABLE_S = 0.18       # stand-in jaw open/close period


@dataclass(frozen=True)
class Clip:
    text: str
    duration: float
    envelope: np.ndarray  # loudness 0..1, one value per ENVELOPE_STEP_S
    samples: np.ndarray | None = None  # float32 (frames, channels); None = silent stand-in
    rate: int = 0

    def level(self, t: float) -> float:
        """Loudness t seconds into the clip (0 outside it)."""
        i = int(t / ENVELOPE_STEP_S)
        return float(self.envelope[i]) if 0 <= i < len(self.envelope) else 0.0


def load_clip(line: Line) -> Clip:
    if line.file is None:
        return stand_in(line.text)
    try:
        samples, rate = read_wav(line.file)
    except (OSError, wave.Error, ValueError) as e:
        log.warning("can't use %s (%s); using a silent stand-in for %r", line.file, e, line.text)
        return stand_in(line.text)
    return Clip(line.text, len(samples) / rate, envelope(samples, rate), samples, rate)


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    """PCM WAV -> float32 samples in -1..1, shape (frames, channels), and the sample rate."""
    with wave.open(str(path), "rb") as f:
        width, channels, rate = f.getsampwidth(), f.getnchannels(), f.getframerate()
        raw = f.readframes(f.getnframes())
    if width == 1:
        data = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128) / 128
    elif width == 2:
        data = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
    elif width == 4:
        data = np.frombuffer(raw, "<i4").astype(np.float32) / 2**31
    else:
        raise ValueError(f"{width * 8}-bit WAV isn't supported; export 16-bit PCM")
    if len(data) == 0:
        raise ValueError("no audio in file")
    return data.reshape(-1, channels), rate


def envelope(samples: np.ndarray, rate: int) -> np.ndarray:
    """RMS loudness per ENVELOPE_STEP_S window, scaled so the loudest window is 1."""
    mono = samples.mean(axis=1)
    step = max(1, int(rate * ENVELOPE_STEP_S))
    n = -(-len(mono) // step)
    padded = np.zeros(n * step, np.float32)
    padded[:len(mono)] = mono
    rms = np.sqrt((padded.reshape(n, step) ** 2).mean(axis=1))
    peak = rms.max()
    return rms / peak if peak > 0 else rms


def stand_in(text: str) -> Clip:
    """A silent clip roughly as long as saying the text, with a syllable-like envelope."""
    duration = 0.4 + len(text.split()) / WORDS_PER_S
    rng = random.Random(text)  # same text, same jaw motion
    n = int(duration / ENVELOPE_STEP_S)
    steps = round(SYLLABLE_S / ENVELOPE_STEP_S)  # envelope steps per syllable
    levels, peak = [], 0.0
    for i in range(n):
        step = i % steps
        if step == 0:
            peak = rng.uniform(0.4, 1.0)  # each syllable opens the jaw a random amount
        # Triangle: closed -> open to `peak` halfway through the syllable -> closed.
        triangle = 1 - abs(2 * step / steps - 1)
        levels.append(peak * triangle if i < n - 3 else 0.0)  # mouth shut for the last few steps
    return Clip(text, duration, np.array(levels, np.float32))


class AudioPlayer:
    """Plays one clip at a time on the default output device, timed by the show's clock.

    With sound=False (or no usable audio device) nothing is heard, but timing
    and loudness work the same, so the show and jaw behave identically.
    """

    def __init__(self, sound: bool = True):
        self._sd = None
        if sound:
            try:
                import sounddevice
                self._sd = sounddevice
            except (ImportError, OSError) as e:
                log.warning("no audio output (%s); lines will be silent", e)
        self.clip: Clip | None = None
        self._start = 0.0

    def play(self, clip: Clip, now: float) -> None:
        self.stop()
        self.clip, self._start = clip, now
        if self._sd is not None and clip.samples is not None:
            try:
                self._sd.play(clip.samples, clip.rate)
            except Exception as e:  # sounddevice.PortAudioError, e.g. the device went away
                log.warning("audio playback failed (%s); lines will be silent from now on", e)
                self._sd = None

    def stop(self) -> None:
        if self.clip is not None and self._sd is not None and self.clip.samples is not None:
            self._sd.stop()
        self.clip = None

    def playing(self, now: float) -> bool:
        return self.clip is not None and now - self._start < self.clip.duration

    def level(self, now: float) -> float:
        return self.clip.level(now - self._start) if self.clip is not None else 0.0

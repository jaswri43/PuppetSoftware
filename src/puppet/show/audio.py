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
import threading
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from puppet.config import Line

log = logging.getLogger(__name__)

ENVELOPE_STEP_S = 0.03
WORDS_PER_S = 2.6       # stand-in speaking rate
SYLLABLE_S = 0.18       # stand-in jaw open/close period
OUTPUT_CHANNELS = 2


def _with_volume(samples: np.ndarray, volume: float) -> np.ndarray:
    if not 0.0 <= volume <= 1.0:
        raise ValueError(f"volume must be between 0 and 1, got {volume!r}")
    return np.ascontiguousarray(samples * volume, dtype=np.float32)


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


@dataclass
class _Track:
    samples: np.ndarray
    loop: bool
    gap_frames: int = 0
    cursor: int = 0
    gap_remaining: int = 0
    level_envelope: np.ndarray | None = None
    level_step_frames: int = 0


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
    if rate <= 0 or channels <= 0:
        raise ValueError("WAV has an invalid sample rate or channel count")
    return data.reshape(-1, channels), rate


def _output_samples(samples: np.ndarray, rate: int, output_rate: int) -> np.ndarray:
    """Convert audio to stereo float32 at the output device's rate."""
    if samples.shape[1] > OUTPUT_CHANNELS:
        samples = samples.mean(axis=1, keepdims=True)
    if rate != output_rate:
        count = max(1, round(len(samples) * output_rate / rate))
        source_x = np.arange(len(samples), dtype=np.float64)
        target_x = np.minimum(np.arange(count, dtype=np.float64) * rate / output_rate, len(samples) - 1)
        samples = np.stack(
            [np.interp(target_x, source_x, samples[:, channel]) for channel in range(samples.shape[1])],
            axis=1,
        ).astype(np.float32)
    if samples.shape[1] == 1:
        samples = np.repeat(samples, OUTPUT_CHANNELS, axis=1)
    return np.ascontiguousarray(samples, dtype=np.float32)


def envelope(samples: np.ndarray, rate: int) -> np.ndarray:
    """RMS loudness per ENVELOPE_STEP_S window, scaled so the loudest window is 1."""
    mean_square = np.mean(samples * samples, axis=1)
    step = max(1, int(rate * ENVELOPE_STEP_S))
    n = -(-len(mean_square) // step)
    padded = np.zeros(n * step, np.float32)
    padded[:len(mean_square)] = mean_square
    rms = np.sqrt(padded.reshape(n, step).mean(axis=1))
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
    """Mix dialogue, a looping ambience bed and one-shot sounds to the default device.

    Dialogue timing and its jaw envelope use the show's clock. Looping effects
    can expose their playback envelope for situations that drive the jaw from them.
    """

    def __init__(self, sound: bool = True):
        self._sd = None
        self._rate = 44100
        if sound:
            try:
                import sounddevice
                self._sd = sounddevice
            except (ImportError, OSError) as e:
                log.warning("no audio output (%s); audio will be silent", e)
        if self._sd is not None:
            try:
                self._rate = round(self._sd.query_devices(kind="output")["default_samplerate"])
            except Exception as e:
                log.warning("no audio output device (%s); audio will be silent", e)
                self._sd = None
        self.clip: Clip | None = None
        self._start = 0.0
        self._stream = None
        self._tracks: dict[str, _Track] = {}
        self._lock = threading.Lock()
        self._ambience_key: tuple[Path, float] | None = None
        self._loaded: dict[Path, np.ndarray] = {}
        self._next_effect_id = 0

    def play(self, clip: Clip, now: float, volume: float = 1.0) -> None:
        if not 0.0 <= volume <= 1.0:
            raise ValueError(f"volume must be between 0 and 1, got {volume!r}")
        self.stop()
        self.clip, self._start = clip, now
        if self._sd is not None and clip.samples is not None:
            samples = _output_samples(clip.samples, clip.rate, self._rate)
            self._set_track("dialogue", _with_volume(samples, volume), loop=False)

    def play_ambience(self, path: Path, volume: float = 1.0) -> None:
        """Start or replace the looping background bed; the same bed isn't restarted."""
        if not 0.0 <= volume <= 1.0:
            raise ValueError(f"volume must be between 0 and 1, got {volume!r}")
        key = (path, volume)
        if key == self._ambience_key:
            return
        self.stop_ambience()
        samples = self._load_sound(path)
        if samples is not None:
            self._ambience_key = key
            self._set_track("ambience", _with_volume(samples, volume), loop=True)

    def play_effect(self, path: Path, volume: float = 1.0) -> None:
        """Play a one-shot non-dialogue sound without changing the jaw envelope."""
        if not 0.0 <= volume <= 1.0:
            raise ValueError(f"volume must be between 0 and 1, got {volume!r}")
        samples = self._load_sound(path)
        if samples is not None:
            name = f"effect:{self._next_effect_id}"
            self._next_effect_id += 1
            self._set_track(name, _with_volume(samples, volume), loop=False)

    def play_looping_effect(self, path: Path, volume: float = 1.0, gap_s: float = 0.0) -> None:
        """Loop a one-shot sound with optional silence between repetitions."""
        if not 0.0 <= volume <= 1.0:
            raise ValueError(f"volume must be between 0 and 1, got {volume!r}")
        if not np.isfinite(gap_s) or gap_s < 0:
            raise ValueError(f"gap_s must be finite and nonnegative, got {gap_s!r}")
        samples = self._load_sound(path)
        if samples is not None:
            if not len(samples):
                log.warning("can't loop empty sound %s", path)
                return
            level_envelope = envelope(samples, self._rate)
            self._set_track(
                "effect:loop", _with_volume(samples, volume), loop=True, gap_s=gap_s,
                level_envelope=level_envelope,
            )

    def _load_sound(self, path: Path) -> np.ndarray | None:
        if self._sd is None:
            return None
        if path not in self._loaded:
            try:
                samples, rate = read_wav(path)
            except (OSError, wave.Error, ValueError) as e:
                log.warning("can't play sound %s (%s)", path, e)
                return None
            self._loaded[path] = _output_samples(samples, rate, self._rate)
        return self._loaded[path]

    def _set_track(self, name: str, samples: np.ndarray, loop: bool, gap_s: float = 0.0,
                   level_envelope: np.ndarray | None = None) -> None:
        with self._lock:
            self._tracks[name] = _Track(
                samples, loop, round(gap_s * self._rate), level_envelope=level_envelope,
                level_step_frames=max(1, int(self._rate * ENVELOPE_STEP_S)),
            )
        if self._stream is None:
            try:
                self._stream = self._sd.OutputStream(
                    samplerate=self._rate,
                    channels=OUTPUT_CHANNELS,
                    dtype="float32",
                    callback=self._mix,
                )
                self._stream.start()
            except Exception as e:  # e.g. the output device went away
                log.warning("audio playback failed (%s); audio will be silent from now on", e)
                self._sd = None
                self._stream = None
                with self._lock:
                    self._tracks.clear()

    def stop(self) -> None:
        with self._lock:
            self._tracks.pop("dialogue", None)
        self.clip = None

    def stop_transients(self) -> None:
        """Stop dialogue and effect tracks while keeping the ambience bed."""
        with self._lock:
            self._tracks.pop("dialogue", None)
            for name in tuple(self._tracks):
                if name.startswith("effect:"):
                    self._tracks.pop(name)
        self.clip = None

    def stop_ambience(self) -> None:
        with self._lock:
            self._tracks.pop("ambience", None)
        self._ambience_key = None

    def stop_all(self) -> None:
        self.stop()
        self.stop_ambience()
        with self._lock:
            self._tracks.clear()

    def close(self) -> None:
        self.stop_all()
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception as e:
                log.warning("audio output shutdown failed (%s)", e)
            self._stream = None

    def _mix(self, outdata: np.ndarray, frames: int, time_info, status) -> None:
        outdata.fill(0)
        with self._lock:
            finished = []
            for name, track in self._tracks.items():
                written = 0
                while written < frames:
                    if track.gap_remaining:
                        skipped = min(frames - written, track.gap_remaining)
                        written += skipped
                        track.gap_remaining -= skipped
                        continue
                    available = len(track.samples) - track.cursor
                    count = min(frames - written, available)
                    outdata[written:written + count] += track.samples[track.cursor:track.cursor + count]
                    written += count
                    track.cursor += count
                    if track.cursor == len(track.samples):
                        if track.loop:
                            track.cursor = 0
                            track.gap_remaining = track.gap_frames
                        else:
                            finished.append(name)
                            break
            for name in finished:
                self._tracks.pop(name, None)
        np.clip(outdata, -1.0, 1.0, out=outdata)

    def playing(self, now: float) -> bool:
        return self.clip is not None and now - self._start < self.clip.duration

    def level(self, now: float) -> float:
        return self.clip.level(now - self._start) if self.clip is not None else 0.0

    def loop_level(self) -> float:
        """Current level of the looping effect track, or zero during its silence gap."""
        with self._lock:
            track = self._tracks.get("effect:loop")
            if track is None or track.level_envelope is None or track.gap_remaining:
                return 0.0
            index = track.cursor // track.level_step_frames
            return float(track.level_envelope[index]) if index < len(track.level_envelope) else 0.0


class MicrophoneInput:
    """Local RMS input level for driving the puppet jaw during mimic mode."""

    def __init__(self, device: int | str | None = None, gain: float = 8.0):
        self.device = device
        self.gain = gain
        self._sd = None
        self._stream = None
        self._lock = threading.Lock()
        self._level = 0.0
        try:
            import sounddevice
            self._sd = sounddevice
        except (ImportError, OSError) as e:
            log.warning("microphone input unavailable (%s); jaw will stay still during mimic", e)

    @property
    def level(self) -> float:
        with self._lock:
            return self._level

    def start(self) -> None:
        if self._sd is None or self._stream is not None:
            return
        stream = None
        try:
            info = self._sd.query_devices(self.device, "input")
            rate = round(info["default_samplerate"])
            stream = self._sd.InputStream(
                device=self.device,
                samplerate=rate,
                channels=1,
                dtype="float32",
                callback=self._capture,
            )
            stream.start()
        except (self._sd.PortAudioError, ValueError) as e:
            if stream is not None:
                try:
                    stream.close()
                except self._sd.PortAudioError as close_error:
                    log.warning("microphone input cleanup failed (%s)", close_error)
            log.warning("can't start microphone input on %r (%s); jaw will stay still during mimic",
                        self.device, e)
            return
        self._stream = stream

    def stop(self) -> None:
        stream, self._stream = self._stream, None
        with self._lock:
            self._level = 0.0
        if stream is None:
            return
        try:
            stream.stop()
        except self._sd.PortAudioError as e:
            log.warning("microphone input stop failed (%s)", e)
        try:
            stream.close()
        except self._sd.PortAudioError as e:
            log.warning("microphone input close failed (%s)", e)

    def close(self) -> None:
        self.stop()

    def _capture(self, indata, frames, time_info, status) -> None:
        if status:
            log.debug("microphone input status: %s", status)
        rms = float(np.sqrt(np.mean(indata * indata)))
        with self._lock:
            self._level = min(1.0, rms * self.gain)

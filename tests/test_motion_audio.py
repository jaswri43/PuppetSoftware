import wave

import numpy as np
import pytest

from puppet.config import Line, Motion
from puppet.show.audio import ENVELOPE_STEP_S, AudioPlayer, load_clip, stand_in
from puppet.show.motion import sample

MOVE = Motion({"head": ((0.0, 0.0), (1.0, 1.0), (2.0, 0.5))})


def test_motion_eases_between_keyframes():
    assert sample(MOVE, 0.0) == {"head": 0.0}
    assert sample(MOVE, 0.5)["head"] == pytest.approx(0.5)   # smoothstep midpoint
    assert sample(MOVE, 0.25)["head"] < 0.25                  # slow start
    assert sample(MOVE, 1.0)["head"] == pytest.approx(1.0)
    assert sample(MOVE, 9.0) == {"head": 0.5}                 # holds the last keyframe
    assert MOVE.duration == 2.0


def test_looping_motion_wraps():
    loop = Motion(MOVE.tracks, loop=True)
    assert sample(loop, 2.5)["head"] == pytest.approx(sample(MOVE, 0.5)["head"])


def test_stand_in_is_deterministic_and_closes_at_the_end():
    a, b = stand_in("one two three four five"), stand_in("one two three four five")
    assert a.duration == pytest.approx(0.4 + 5 / 2.6)
    assert np.array_equal(a.envelope, b.envelope)
    assert a.envelope.max() <= 1 and a.envelope.max() > 0.3
    assert a.level(a.duration - 0.01) == 0 and a.level(a.duration + 1) == 0
    assert a.samples is None


def write_wav(path, rate=16000):
    """0.3 s of loud tone, then 0.3 s of silence."""
    t = np.arange(int(0.3 * rate)) / rate
    tone = (0.8 * np.sin(2 * np.pi * 220 * t) * 32767).astype("<i2")
    data = np.concatenate([tone, np.zeros_like(tone)])
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(data.tobytes())


def test_wav_clip_envelope_follows_loudness(tmp_path):
    path = tmp_path / "line.wav"
    write_wav(path)
    clip = load_clip(Line("hello", path))
    assert clip.duration == pytest.approx(0.6)
    assert clip.samples.shape == (9600, 1)
    assert clip.level(0.15) == pytest.approx(1.0, abs=0.05)
    assert clip.level(0.45) == 0
    assert len(clip.envelope) == pytest.approx(0.6 / ENVELOPE_STEP_S, abs=1)


def test_missing_wav_falls_back_to_stand_in(tmp_path, caplog):
    clip = load_clip(Line("where did it go", tmp_path / "nope.wav"))
    assert clip.samples is None and clip.duration > 0
    assert "silent stand-in" in caplog.text


def test_player_timing_without_sound():
    player = AudioPlayer(sound=False)
    clip = stand_in("a few words here")
    player.play(clip, now=10.0)
    assert player.playing(10.0 + clip.duration / 2)
    assert not player.playing(10.0 + clip.duration)
    player.stop()
    assert player.level(10.1) == 0 and not player.playing(10.1)

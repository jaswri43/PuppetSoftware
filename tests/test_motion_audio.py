import wave
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from puppet.config import Line, Motion
from puppet.show.audio import ENVELOPE_STEP_S, AudioPlayer, Clip, MicrophoneInput, envelope, load_clip, stand_in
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


def test_stereo_loudness_does_not_cancel_opposite_phase_channels():
    signal = np.tile(np.array([0.5, -0.5], np.float32), 4800)
    samples = np.column_stack((signal, -signal))
    levels = envelope(samples, 16000)
    assert levels.max() == pytest.approx(1.0)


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


def test_looping_effect_inserts_silence_between_repeats(tmp_path, monkeypatch):
    class FakeStream:
        def __init__(self, *, callback, **kwargs):
            self.callback = callback

        def start(self):
            pass

        def stop(self):
            pass

        def close(self):
            pass

    fake_sd = SimpleNamespace(
        query_devices=lambda **kwargs: {"default_samplerate": 4},
        OutputStream=FakeStream,
    )
    monkeypatch.setitem(sys.modules, "sounddevice", fake_sd)
    path = tmp_path / "snore.wav"
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(4)
        f.writeframes(np.full(2, 16384, dtype="<i2").tobytes())
    player = AudioPlayer()
    player.play_looping_effect(path, gap_s=0.5)
    mixed = np.zeros((8, 2), np.float32)
    player._stream.callback(mixed, 8, None, None)
    assert mixed[:, 0] == pytest.approx([0.5, 0.5, 0.0, 0.0, 0.5, 0.5, 0.0, 0.0])
    player.close()


def test_microphone_rms_maps_to_bounded_jaw_level():
    microphone = MicrophoneInput(gain=2.0)
    microphone._capture(np.full((4, 1), 0.25, np.float32), 4, None, None)
    assert microphone.level == pytest.approx(0.5)
    microphone.stop()
    assert microphone.level == 0.0


def test_dialogue_ambience_and_effects_mix_without_sharing_jaw_level(tmp_path, monkeypatch):
    class FakeStream:
        def __init__(self, *, callback, **kwargs):
            self.callback = callback

        def start(self):
            pass

        def stop(self):
            pass

        def close(self):
            pass

    fake_sd = SimpleNamespace(
        query_devices=lambda **kwargs: {"default_samplerate": 44100},
        OutputStream=FakeStream,
    )
    monkeypatch.setitem(sys.modules, "sounddevice", fake_sd)

    def constant_wav(path, level):
        samples = np.full(4410, round(level * 32767), dtype="<i2")
        with wave.open(str(path), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(44100)
            f.writeframes(samples.tobytes())

    ambience, thunder, yell = tmp_path / "ambience.wav", tmp_path / "thunder.wav", tmp_path / "yell.wav"
    constant_wav(ambience, 0.1)
    constant_wav(thunder, 0.3)
    constant_wav(yell, 0.05)
    player = AudioPlayer()
    voice = Clip("spoken", 1.0, np.array([0.75], np.float32),
                 np.full((4410, 1), 0.2, np.float32), 44100)
    player.play(voice, now=5.0, volume=0.5)
    player.play_ambience(ambience, volume=0.5)
    player.play_effect(thunder, volume=0.25)
    player.play_effect(yell, volume=1.0)

    mixed = np.zeros((4, 2), np.float32)
    player._stream.callback(mixed, 4, None, None)
    assert mixed == pytest.approx(np.full((4, 2), 0.275), abs=0.001)
    assert player.level(5.0) == pytest.approx(0.75)
    player.stop()
    assert player.level(5.0) == 0
    assert set(player._tracks) == {"ambience", "effect:0", "effect:1"}
    player.stop_transients()
    assert set(player._tracks) == {"ambience"}
    looped = np.zeros((8820, 2), np.float32)
    player._stream.callback(looped, len(looped), None, None)
    assert looped == pytest.approx(np.full((8820, 2), 0.05), abs=0.001)
    player.close()

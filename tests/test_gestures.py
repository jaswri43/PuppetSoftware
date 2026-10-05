import math
import random

from conftest import frames, make_pose

from puppet.events import ARMS_UP, TOO_CLOSE, WAVE
from puppet.vision.gestures import ArmsUpDetector, GestureEngine, TooCloseDetector, WaveDetector

ELBOW = (0.6, 0.45)


def waving_pose(t, amp=0.4, freq=2.0, wrist_above=True, noise=None):
    """Left wrist swinging around its elbow; amp in shoulder widths (sw = 0.2)."""
    offset = amp * math.sin(2 * math.pi * freq * t) if noise is None else noise()
    wx = ELBOW[0] + offset * 0.2
    wy = ELBOW[1] - 0.15 if wrist_above else ELBOW[1] + 0.15
    return make_pose(t, left_elbow=ELBOW, left_wrist=(wx, wy))


def arms_up_pose(t, both=True, **kw):
    up_l, up_r = (0.6, 0.1), (0.4, 0.1)   # head top is at y = 0.35 - 0.5 * 0.2 = 0.25
    return make_pose(t, left_elbow=(0.6, 0.3), right_elbow=(0.4, 0.3),
                     left_wrist=up_l, right_wrist=up_r if both else None, **kw)


def fire_times(detector, poses):
    return [p.timestamp for p in poses if detector.update(p, p.timestamp)]


# ---------------------------------------------------------------- wave

def test_wave_fires_on_oscillating_wrist_above_elbow(gestures_cfg):
    det = WaveDetector(gestures_cfg.wave)
    fired = fire_times(det, [waving_pose(t) for t in frames(0, 2)])
    assert len(fired) == 1
    assert fired[0] < 1.0


def test_wave_ignored_when_wrist_below_elbow(gestures_cfg):
    det = WaveDetector(gestures_cfg.wave)
    assert fire_times(det, [waving_pose(t, wrist_above=False) for t in frames(0, 5)]) == []


def test_wave_ignores_small_jitter(gestures_cfg):
    det = WaveDetector(gestures_cfg.wave)
    rng = random.Random(1)
    poses = [waving_pose(t, noise=lambda: rng.uniform(-0.1, 0.1)) for t in frames(0, 5)]
    assert fire_times(det, poses) == []
    poses = [waving_pose(t, amp=0.1, freq=3.0) for t in frames(0, 5)]
    assert fire_times(det, poses) == []


def test_wave_too_slow_for_window_does_not_fire(gestures_cfg):
    det = WaveDetector(gestures_cfg.wave)  # reversals every 2.5 s, window 1.5 s
    assert fire_times(det, [waving_pose(t, freq=0.2) for t in frames(0, 10)]) == []


def test_wave_cooldown(gestures_cfg):
    det = WaveDetector(gestures_cfg.wave)
    fired = fire_times(det, [waving_pose(t) for t in frames(0, 8)])
    assert len(fired) >= 2
    assert all(b - a >= gestures_cfg.wave.cooldown_s for a, b in zip(fired, fired[1:]))


# ---------------------------------------------------------------- arms up

def test_arms_up_fires_after_hold(gestures_cfg):
    det = ArmsUpDetector(gestures_cfg.arms_up)
    fired = fire_times(det, [arms_up_pose(t) for t in frames(0, 1)])
    assert len(fired) == 1
    assert 0.3 - 1e-9 <= fired[0] < 0.35
    assert det.margin > 0


def test_arms_up_needs_both_arms(gestures_cfg):
    det = ArmsUpDetector(gestures_cfg.arms_up)
    assert fire_times(det, [arms_up_pose(t, both=False) for t in frames(0, 2)]) == []
    assert det.margin < 0


def test_arms_up_cooldown(gestures_cfg):
    det = ArmsUpDetector(gestures_cfg.arms_up)
    poses = [arms_up_pose(t) for t in frames(0, 1)]         # fires at ~0.3
    poses += [make_pose(t) for t in frames(1, 1.5)]         # arms down
    poses += [arms_up_pose(t) for t in frames(1.5, 6)]      # up again during cooldown
    fired = fire_times(det, poses)
    assert len(fired) == 2
    assert fired[1] - fired[0] >= gestures_cfg.arms_up.cooldown_s


def test_arms_up_hold_survives_a_frame_without_nose(gestures_cfg):
    det = ArmsUpDetector(gestures_cfg.arms_up)
    poses = [arms_up_pose(t) for t in frames(0, 0.2)]
    poses += [arms_up_pose(0.2, hidden=("nose",))]
    poses += [arms_up_pose(t) for t in frames(0.2 + 1 / 30, 0.4)]
    fired = fire_times(det, poses)
    assert len(fired) == 1 and fired[0] < 0.35


# ---------------------------------------------------------------- too close

def test_too_close_fires_after_hold_and_respects_cooldown(gestures_cfg):
    det = TooCloseDetector(gestures_cfg.too_close)
    fired = fire_times(det, [make_pose(t, sw=0.5) for t in frames(0, 12)])
    assert 0.5 - 1e-9 <= fired[0] < 0.55
    assert len(fired) == 3  # ~0.5, ~5.5, ~10.5 while held continuously
    assert all(b - a >= gestures_cfg.too_close.cooldown_s for a, b in zip(fired, fired[1:]))


def test_too_close_not_when_far(gestures_cfg):
    det = TooCloseDetector(gestures_cfg.too_close)
    assert fire_times(det, [make_pose(t, sw=0.3) for t in frames(0, 3)]) == []


def test_too_close_uses_frame_width_units_on_wide_frames(gestures_cfg):
    det = TooCloseDetector(gestures_cfg.too_close)
    det.update(make_pose(0, sw=0.5, aspect=16 / 9), 0)
    assert math.isclose(det.frac, 0.5)


# ---------------------------------------------------------------- engine

def test_engine_only_evaluates_while_present(gestures_cfg):
    engine = GestureEngine(gestures_cfg)
    absent = [e for t in frames(0, 2) for e in engine.update(arms_up_pose(t), t, guest_present=False)]
    assert absent == []
    present = [e.name for t in frames(2, 3) for e in engine.update(arms_up_pose(t), t, guest_present=True)]
    assert present == [ARMS_UP]


def test_engine_emits_each_gesture(gestures_cfg):
    engine = GestureEngine(gestures_cfg)
    names = [e.name for t in frames(0, 2) for e in engine.update(waving_pose(t), t, True)]
    names += [e.name for t in frames(2, 3) for e in engine.update(make_pose(t, sw=0.5), t, True)]
    assert names == [WAVE, TOO_CLOSE]

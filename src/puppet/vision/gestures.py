"""Gesture classification on the primary guest's pose: wave, arms_up, too_close.

Each detector takes explicit timestamps (no clock reads) and exposes live
metrics for the overlay. Distances are in shoulder widths. Image y grows
downward, so "above" means smaller y. A detector that can't see what it
needs on a frame skips it without resetting its hold timer, so one noisy
frame doesn't cancel a gesture.

Holding a gesture continuously re-fires it once per cooldown.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from puppet.config import ArmsUpConfig, GesturesConfig, TooCloseConfig, WaveConfig
from puppet.events import ARMS_UP, TOO_CLOSE, WAVE, Event
from puppet.vision.pose import PoseFrame


class HoldGate:
    """Fires once a condition has held for hold_s, at most once per cooldown_s."""

    def __init__(self, hold_s: float, cooldown_s: float):
        self.hold_s = hold_s
        self.cooldown_s = cooldown_s
        self._since: float | None = None
        self._last_fired: float | None = None

    def update(self, condition: bool | None, t: float) -> bool:
        """condition=None means "can't tell this frame": keep the timer, don't fire."""
        if condition is None:
            return False
        if not condition:
            self._since = None
            return False
        if self._since is None:
            self._since = t
        if t - self._since < self.hold_s:
            return False
        if self._last_fired is not None and t - self._last_fired < self.cooldown_s:
            return False
        self._last_fired = t
        return True

    def held_for(self, t: float) -> float:
        return 0.0 if self._since is None else t - self._since

    def reset(self) -> None:
        self._since = None


# ---------------------------------------------------------------- wave

class _ArmSwing:
    """Counts direction reversals of one arm's wrist-vs-elbow x offset.

    Hysteresis: a reversal counts only once the offset has come back at least
    min_amplitude from the most recent extreme, so jitter never counts.
    """

    def __init__(self, min_amplitude: float, window_s: float):
        self.min_amplitude = min_amplitude
        self.window_s = window_s
        self.reversals: deque[float] = deque()
        self.reset()

    def reset(self) -> None:
        self.reversals.clear()
        self._direction = 0          # +1 moving toward larger offset, -1 smaller, 0 unknown
        self._extreme: float | None = None
        self._lo = self._hi = 0.0    # range seen while direction is unknown

    def update(self, offset: float, t: float) -> None:
        amp = self.min_amplitude
        if self._extreme is None:
            self._extreme = self._lo = self._hi = offset
        elif self._direction == 0:
            self._lo, self._hi = min(self._lo, offset), max(self._hi, offset)
            if offset - self._lo >= amp:
                self._direction, self._extreme = 1, offset
            elif self._hi - offset >= amp:
                self._direction, self._extreme = -1, offset
        elif self._direction * (offset - self._extreme) > 0:
            self._extreme = offset   # still moving the same way: extend the swing
        elif abs(offset - self._extreme) >= amp:
            self._direction, self._extreme = -self._direction, offset
            self.reversals.append(t)
        self.prune(t)

    def prune(self, t: float) -> None:
        while self.reversals and t - self.reversals[0] > self.window_s:
            self.reversals.popleft()


class WaveDetector:
    ARMS = (("left_wrist", "left_elbow"), ("right_wrist", "right_elbow"))

    def __init__(self, cfg: WaveConfig):
        self.cfg = cfg
        self._arms = [_ArmSwing(cfg.min_amplitude, cfg.window_s) for _ in self.ARMS]
        self._last_fired: float | None = None
        self.reversals = 0  # best arm's count in the window, for the overlay

    def update(self, pose: PoseFrame, t: float) -> bool:
        for (wrist_name, elbow_name), arm in zip(self.ARMS, self._arms):
            wrist, elbow = pose.get(wrist_name), pose.get(elbow_name)
            if wrist is None or elbow is None or not pose.shoulder_width:
                arm.prune(t)
            elif wrist.y >= elbow.y:          # wrist not above elbow: not waving
                arm.reset()
            else:
                arm.update((wrist.x - elbow.x) / pose.shoulder_width, t)
        self.reversals = max(len(a.reversals) for a in self._arms)

        if self.reversals < self.cfg.min_reversals:
            return False
        if self._last_fired is not None and t - self._last_fired < self.cfg.cooldown_s:
            return False
        self._last_fired = t
        for arm in self._arms:
            arm.reversals.clear()
        self.reversals = 0
        return True

    def reset(self) -> None:
        for arm in self._arms:
            arm.reset()
        self.reversals = 0


# ---------------------------------------------------------------- arms up / too close

class ArmsUpDetector:
    def __init__(self, cfg: ArmsUpConfig):
        self.cfg = cfg
        self.gate = HoldGate(cfg.hold_s, cfg.cooldown_s)
        self.margin: float | None = None  # lower wrist's height above head top, shoulder widths

    def update(self, pose: PoseFrame, t: float) -> bool:
        self.margin = self._margin(pose)
        return self.gate.update(None if self.margin is None else self.margin > 0, t)

    def _margin(self, pose: PoseFrame) -> float | None:
        head_top = pose.head_top_y(self.cfg.head_top_offset)
        lw, rw = pose.get("left_wrist"), pose.get("right_wrist")
        if head_top is None or lw is None or rw is None:
            return None
        sw_height_units = pose.shoulder_width * pose.aspect
        return (head_top - max(lw.y, rw.y)) / sw_height_units

    def reset(self) -> None:
        self.gate.reset()
        self.margin = None


class TooCloseDetector:
    def __init__(self, cfg: TooCloseConfig):
        self.cfg = cfg
        self.gate = HoldGate(cfg.hold_s, cfg.cooldown_s)
        self.frac: float | None = None  # shoulder width / frame width

    def update(self, pose: PoseFrame, t: float) -> bool:
        self.frac = pose.shoulder_width
        cond = None if self.frac is None else self.frac >= self.cfg.shoulder_width_frac
        return self.gate.update(cond, t)

    def reset(self) -> None:
        self.gate.reset()
        self.frac = None


# ---------------------------------------------------------------- engine

@dataclass(frozen=True)
class GestureMetrics:
    wave_reversals: int
    arms_up_margin: float | None
    arms_up_held: float
    too_close_frac: float | None
    too_close_held: float


class GestureEngine:
    def __init__(self, cfg: GesturesConfig):
        self.cfg = cfg
        self.wave = WaveDetector(cfg.wave)
        self.arms_up = ArmsUpDetector(cfg.arms_up)
        self.too_close = TooCloseDetector(cfg.too_close)
        self._t = 0.0

    def update(self, pose: PoseFrame | None, t: float, guest_present: bool) -> list[Event]:
        """Evaluate gestures; only while a guest is present."""
        self._t = t
        if not guest_present:
            self.reset()
            return []
        if pose is None:
            return []
        events = []
        if self.wave.update(pose, t):
            events.append(Event(WAVE, t))
        if self.arms_up.update(pose, t):
            events.append(Event(ARMS_UP, t))
        if self.too_close.update(pose, t):
            events.append(Event(TOO_CLOSE, t))
        return events

    def reset(self) -> None:
        self.wave.reset()
        self.arms_up.reset()
        self.too_close.reset()

    @property
    def metrics(self) -> GestureMetrics:
        return GestureMetrics(
            wave_reversals=self.wave.reversals,
            arms_up_margin=self.arms_up.margin,
            arms_up_held=self.arms_up.gate.held_for(self._t),
            too_close_frac=self.too_close.frac,
            too_close_held=self.too_close.gate.held_for(self._t),
        )

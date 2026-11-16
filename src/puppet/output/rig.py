"""Logical rig: normalized channel positions -> servo angles -> command lines.

Callers set targets any time; tick() (once per main-loop tick) sends at most
one line per servo channel, plus any queued LED/FX lines.

With a HeadConfig, the two ear servos aren't set directly: callers set the
virtual channels `head` (pitch) and `tilt`, and the rig mixes them (see
mix_head).
"""

from __future__ import annotations

import math

from puppet.config import HEAD_CHANNEL, TILT_CHANNEL, HeadConfig, ServoConfig
from puppet.output import protocol
from puppet.output.backends import Backend


def _clamp(x: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, x))


def mix_head(pitch: float, tilt: float, tilt_range: float) -> tuple[float, float]:
    """Head pitch (0..1) and tilt (-1..1) -> (left ear, right ear) positions, 0..1 each.

    Positive tilt (looking toward Ulric's left) lifts his left ear and drops
    his right one, each by tilt * tilt_range. Near either end of travel the pair shifts up or
    down together, so the tilt still shows (at the cost of a little pitch).
    """
    pitch, tilt = _clamp(pitch, 0.0, 1.0), _clamp(tilt, -1.0, 1.0)
    d = tilt * tilt_range
    left, right = pitch + d, pitch - d
    shift = max(0.0, -min(left, right)) - max(0.0, max(left, right) - 1.0)
    return _clamp(left + shift, 0.0, 1.0), _clamp(right + shift, 0.0, 1.0)


class Rig:
    def __init__(self, servos: dict[str, ServoConfig], backend: Backend, min_change_deg: int,
                 max_step_deg: float | None = None, head: HeadConfig | None = None):
        """max_step_deg: furthest a servo moves per tick (None = jump straight to the target).

        head: mix `head` / `tilt` into the two ear servos (None = every servo is set directly).
        """
        self.servos = servos
        self.backend = backend
        self.min_change_deg = min_change_deg
        self.max_step_deg = max_step_deg
        self.head = head
        self._head_pose = {HEAD_CHANNEL: 0.0, TILT_CHANNEL: 0.0}
        self._ears = (head.left_ear, head.right_ear) if head else ()
        self._targets: dict[str, float] = dict.fromkeys(servos, 0.0)
        self._current: dict[str, float | None] = dict.fromkeys(servos, None)  # speed-limited angle
        self._sent: dict[str, int | None] = dict.fromkeys(servos, None)
        self._aux: list[str] = []
        self._led: str | None = None

    @property
    def channels(self) -> tuple[str, ...]:
        """Channels set() accepts (the ears are replaced by head + tilt when mixing)."""
        if self.head is None:
            return tuple(self.servos)
        return (*(ch for ch in self.servos if ch not in self._ears), HEAD_CHANNEL, TILT_CHANNEL)

    def set(self, channel: str, pos: float) -> None:
        """Target a normalized position: 0.0 = rest, 1.0 = fully pulled (tilt: -1.0..1.0, 0 = level)."""
        if self.head is not None and channel in self._head_pose:
            self._head_pose[channel] = pos
            left, right = mix_head(self._head_pose[HEAD_CHANNEL], self._head_pose[TILT_CHANNEL],
                                   self.head.tilt_range)
            self._targets[self.head.left_ear] = left
            self._targets[self.head.right_ear] = right
            return
        if channel not in self.servos or channel in self._ears:
            raise KeyError(f"unknown rig channel {channel!r}")
        self._targets[channel] = _clamp(pos, 0.0, 1.0)

    def set_led(self, color: str) -> None:
        color = protocol.normalize_color(color)
        if color != self._led:
            self._led = color
            self._aux.append(protocol.led(color))

    def fx(self, name: str, color: str | None = None) -> None:
        self._aux.append(protocol.fx(name, color))
        # The effect owns the strip now: the next set_led must be sent even if the
        # color is unchanged, and resend_all mustn't cut a RAINBOW short.
        self._led = None

    def angle_for(self, channel: str, pos: float) -> int:
        s = self.servos[channel]
        pos = min(1.0, max(0.0, pos))
        end = s.min if s.invert else s.max
        angle = math.floor(s.rest + pos * (end - s.rest) + 0.5)
        return min(s.max, max(s.min, angle))

    def rest_all(self) -> None:
        """Send every servo to rest right now, whatever was sent before (startup/shutdown)."""
        self._head_pose = dict.fromkeys(self._head_pose, 0.0)
        for ch, s in self.servos.items():
            self._targets[ch] = 0.0
            self.backend.send(protocol.servo(s.cmd, s.rest))
            self._sent[ch] = s.rest
            self._current[ch] = s.rest

    def park(self) -> None:
        """Shutdown: every servo to rest and the lights off, sent right now."""
        self.rest_all()
        self.fx("OFF")
        self.set_led("000000")
        self.tick()

    def resend_all(self) -> None:
        """Send every servo's angle and the LED color again on the next tick.

        The firmware discards a line that may have lost bytes while the LED
        strip was updating, and tick() only sends on change, so without this a
        dropped line would leave that servo or color wrong until it next changes.
        """
        self._sent = dict.fromkeys(self.servos, None)
        if self._led is not None:
            self._aux.append(protocol.led(self._led))

    def tick(self) -> None:
        for ch, s in self.servos.items():
            angle = self._next_angle(ch)
            sent = self._sent[ch]
            if sent is None or abs(angle - sent) >= self.min_change_deg or (angle == s.rest and sent != s.rest):
                self.backend.send(protocol.servo(s.cmd, angle))
                self._sent[ch] = angle
        for line in self._aux:
            self.backend.send(line)
        self._aux.clear()

    def _next_angle(self, channel: str) -> int:
        target = self.angle_for(channel, self._targets[channel])
        current = self._current[channel]
        if current is not None and self.max_step_deg is not None:
            target = current + max(-self.max_step_deg, min(self.max_step_deg, target - current))
        self._current[channel] = target
        return math.floor(target + 0.5)

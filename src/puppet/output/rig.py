"""Logical rig: normalized channel positions -> servo angles -> command lines.

Callers set targets any time; tick() (once per main-loop tick) sends at most
one line per servo channel, plus any queued LED/FX lines.
"""

from __future__ import annotations

import math

from puppet.config import ServoConfig
from puppet.output import protocol
from puppet.output.backends import Backend


class Rig:
    def __init__(self, servos: dict[str, ServoConfig], backend: Backend, min_change_deg: int,
                 max_step_deg: float | None = None):
        """max_step_deg: furthest a servo moves per tick (None = jump straight to the target)."""
        self.servos = servos
        self.backend = backend
        self.min_change_deg = min_change_deg
        self.max_step_deg = max_step_deg
        self._targets: dict[str, float] = dict.fromkeys(servos, 0.0)
        self._current: dict[str, float | None] = dict.fromkeys(servos, None)  # speed-limited angle
        self._sent: dict[str, int | None] = dict.fromkeys(servos, None)
        self._aux: list[str] = []
        self._led: str | None = None

    @property
    def channels(self) -> tuple[str, ...]:
        return tuple(self.servos)

    def set(self, channel: str, pos: float) -> None:
        """Target a normalized position: 0.0 = rest, 1.0 = fully pulled."""
        if channel not in self.servos:
            raise KeyError(f"unknown rig channel {channel!r}")
        self._targets[channel] = min(1.0, max(0.0, pos))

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
        for ch, s in self.servos.items():
            self._targets[ch] = 0.0
            self.backend.send(protocol.servo(s.cmd, s.rest))
            self._sent[ch] = s.rest
            self._current[ch] = s.rest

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

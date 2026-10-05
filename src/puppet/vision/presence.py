"""Presence tracking: is a guest standing in front of the puppet?

absent -> arriving: a pose appears with its shoulder midpoint inside center_band.
arriving -> present: stays centered for arrive_seconds          (guest_arrived)
arriving -> absent: pose lost or leaves the band (no event)
present: guest_lingering once, linger_seconds after arrival
present -> absent: no pose for leave_seconds                    (guest_left)

All timestamps are passed in; nothing here reads a clock.
"""

from __future__ import annotations

from enum import Enum

from puppet.config import PresenceConfig
from puppet.events import GUEST_ARRIVED, GUEST_LEFT, GUEST_LINGERING, Event
from puppet.vision.pose import PoseFrame


class PresenceState(Enum):
    ABSENT = "absent"
    ARRIVING = "arriving"
    PRESENT = "present"


class PresenceTracker:
    def __init__(self, cfg: PresenceConfig):
        self.cfg = cfg
        self.state = PresenceState.ABSENT
        self._state_since: float | None = None
        self._arrived_at = 0.0
        self._last_seen = 0.0
        self._lingered = False

    def time_in_state(self, t: float) -> float:
        return 0.0 if self._state_since is None else max(0.0, t - self._state_since)

    def update(self, pose: PoseFrame | None, t: float) -> list[Event]:
        if self._state_since is None:
            self._state_since = t

        if self.state is PresenceState.ABSENT:
            if self._centered(pose):
                self._enter(PresenceState.ARRIVING, t)
            # fall through so arrive_seconds == 0 arrives on the same frame

        if self.state is PresenceState.ARRIVING:
            if not self._centered(pose):
                self._enter(PresenceState.ABSENT, t)
            elif t - self._state_since >= self.cfg.arrive_seconds:
                self._enter(PresenceState.PRESENT, t)
                self._arrived_at = self._last_seen = t
                self._lingered = False
                return [Event(GUEST_ARRIVED, t)]
            return []

        if self.state is PresenceState.PRESENT:
            if pose is not None:
                self._last_seen = t
            elif t - self._last_seen >= self.cfg.leave_seconds:
                self._enter(PresenceState.ABSENT, t)
                return [Event(GUEST_LEFT, t)]
            if not self._lingered and t - self._arrived_at >= self.cfg.linger_seconds:
                self._lingered = True
                return [Event(GUEST_LINGERING, t)]

        return []

    def _enter(self, state: PresenceState, t: float) -> None:
        self.state = state
        self._state_since = t

    def _centered(self, pose: PoseFrame | None) -> bool:
        if pose is None or pose.shoulder_mid is None:
            return False
        lo, hi = self.cfg.center_band
        return lo <= pose.shoulder_mid[0] <= hi

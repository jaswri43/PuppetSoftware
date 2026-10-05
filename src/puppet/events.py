"""Events emitted by the vision layer."""

from __future__ import annotations

from dataclasses import dataclass

GUEST_ARRIVED = "guest_arrived"
GUEST_LINGERING = "guest_lingering"
GUEST_LEFT = "guest_left"
WAVE = "wave"
ARMS_UP = "arms_up"
TOO_CLOSE = "too_close"

EVENT_NAMES = (GUEST_ARRIVED, GUEST_LINGERING, GUEST_LEFT, WAVE, ARMS_UP, TOO_CLOSE)


@dataclass(frozen=True)
class Event:
    name: str
    timestamp: float  # vision timestamp (seconds) of the frame that triggered it

"""Events: what the vision layer tells the show about the guest.

presence.py emits the guest_* events and gestures.py emits the rest. The show
(show/show.py) reacts to them; which gestures get a reaction is set in
character.yaml under show.reacts.
"""

from __future__ import annotations

from dataclasses import dataclass

GUEST_ARRIVED = "guest_arrived"      # someone has stood centered in view long enough
GUEST_LINGERING = "guest_lingering"  # the same guest is still there after a while (not used by the show yet)
GUEST_LEFT = "guest_left"            # nobody in view for long enough
WAVE = "wave"
ARMS_UP = "arms_up"
TOO_CLOSE = "too_close"


@dataclass(frozen=True)
class Event:
    name: str
    timestamp: float  # vision timestamp (seconds) of the frame that triggered it

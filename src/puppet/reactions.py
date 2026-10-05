"""TEMPORARY (milestone 1): direct event -> action mapping.

A placeholder for the character state machine coming in a later milestone.
Reads the `reactions:` table from character.yaml; holds no character content
itself. Servo channels touched by a reaction return to rest after its hold_s.
If a later reaction touches the same channel, the later one's timer wins.
"""

from __future__ import annotations

import logging

from puppet.config import FxAction, LedAction, Reaction, ServoAction
from puppet.events import Event
from puppet.output.rig import Rig

log = logging.getLogger(__name__)


class ReactionMapper:
    def __init__(self, reactions: dict[str, Reaction], rig: Rig):
        self.reactions = reactions
        self.rig = rig
        self._rest_at: dict[str, float] = {}

    def handle(self, event: Event, now: float) -> None:
        reaction = self.reactions.get(event.name)
        if reaction is None:
            return
        for action in reaction.actions:
            if isinstance(action, LedAction):
                self.rig.set_led(action.color)
            elif isinstance(action, FxAction):
                self.rig.fx(action.name, action.color)
            elif isinstance(action, ServoAction):
                self.rig.set(action.channel, action.pos)
                self._rest_at[action.channel] = now + reaction.hold_s

    def tick(self, now: float) -> None:
        for channel, at in list(self._rest_at.items()):
            if now >= at:
                self.rig.set(channel, 0.0)
                del self._rest_at[channel]

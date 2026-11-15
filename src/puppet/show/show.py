"""The show: Ulric's state machine, turning vision events into lines, motion and lights.

A visit goes IDLE -> NOTICE -> SAFETY -> WATCHING, and while the guest stays,
WATCHING alternates with a random extra (STORY, SPELL or another safety TIP)
every extra_gap_s.
Gestures play a REACT situation and return to WATCHING. FAREWELL plays when
the guest leaves, then IDLE.

Rules (spec section 9):
  - the guest leaving beats everything; a new guest arriving cuts a farewell
  - SAFETY (and a TIP extra) is only interrupted by the guest leaving
  - reactions start from WATCHING, or cut short the extras listed in their
    `interrupts:` (waves are ignored during extras)
  - a reaction doesn't restart the wait for the next extra, so a guest who
    keeps waving can't hold extras off forever
  - one audio player, so lines never overlap

Each situation plays a line, an optional motion and optional lights together,
and ends when both the line and the motion have finished. All content lives
in content/<theme>/character.yaml; nothing here is Ulric-specific.
"""

from __future__ import annotations

import logging
import random
from enum import Enum

from puppet.config import CharacterConfig, Line, Stance
from puppet.events import GUEST_ARRIVED, GUEST_LEFT, Event
from puppet.output.rig import Rig
from puppet.show.audio import AudioPlayer, Clip, load_clip
from puppet.show.motion import sample

log = logging.getLogger(__name__)


class State(Enum):
    IDLE = "idle"
    NOTICE = "notice"
    SAFETY = "safety"
    WATCHING = "watching"
    REACT = "react"
    STORY = "story"
    SPELL = "spell"
    TIP = "tip"
    FAREWELL = "farewell"


# What each state does once its situation (and any `then` chain) finishes.
AFTER = {
    State.NOTICE: State.SAFETY,
    State.SAFETY: State.WATCHING,
    State.REACT: State.WATCHING,
    State.STORY: State.WATCHING,
    State.SPELL: State.WATCHING,
    State.TIP: State.WATCHING,
    State.FAREWELL: State.IDLE,
}

# After a reaction, wait at least this long before an extra that came due during it.
AFTER_REACT_PAUSE_S = 3.0


class Show:
    def __init__(self, character: CharacterConfig, rig: Rig, audio: AudioPlayer, now: float,
                 rng: random.Random | None = None):
        self.c = character
        self.cfg = character.show
        self.rig = rig
        self.audio = audio
        self.rng = rng or random.Random()
        self.clips: dict[Line, Clip] = {
            line: load_clip(line) for sit in character.situations.values() for line in sit.lines
        }
        self._bags: dict[str, list[Line]] = {}
        self._last_line: dict[str, Line] = {}
        self._t0 = now  # phase origin for looping motions

        self.state = State.IDLE
        self.situation: str | None = None  # playing now
        self.line: str | None = None       # text of the line playing now
        self._motion_start = 0.0
        self._next_extra = 0.0
        self._last_extra: str | None = None  # not repeated back to back when there's a choice
        self._enter(State.IDLE, now)

    # ------------------------------------------------------------ inputs

    def handle(self, event: Event, now: float) -> None:
        name = event.name
        if name == GUEST_LEFT:
            if self.state not in (State.IDLE, State.FAREWELL):
                self._enter(State.FAREWELL, now)
        elif name == GUEST_ARRIVED:
            if self.state in (State.IDLE, State.FAREWELL):
                self._enter(State.NOTICE, now)
        elif name in self.cfg.reacts:
            react = self.cfg.reacts[name]
            if self.state is State.WATCHING or self.state.value in react.interrupts:
                self._enter(State.REACT, now, react.situation)
            else:
                log.debug("ignoring %s during %s", name, self.state.value)

    def tick(self, now: float) -> None:
        if self.situation is not None and self._situation_done(now):
            then = self.c.situations[self.situation].then
            if then is not None:
                self._play(then, now)
            else:
                self._enter(AFTER[self.state], now)
        elif self.state is State.WATCHING and self.cfg.extras and now >= self._next_extra:
            choices = [x for x in self.cfg.extras if x != self._last_extra] or list(self.cfg.extras)
            self._last_extra = self.rng.choice(choices)
            self._enter(State(self._last_extra), now)
        self._drive(now)

    def stop(self) -> None:
        """Shutdown: silence the current line."""
        self.audio.stop()

    # ------------------------------------------------------------ internals

    @property
    def stance(self) -> Stance:
        return self.cfg.idle if self.state is State.IDLE else self.cfg.watching

    def _enter(self, state: State, now: float, situation: str | None = None) -> None:
        if state is not self.state:
            log.info("show: %s -> %s", self.state.value, state.value)
        previous = self.state
        self.audio.stop()  # anything still playing was interrupted
        self.state = state
        self.situation = self.line = None
        if state in (State.IDLE, State.WATCHING):
            self.rig.set_led(self.stance.led)  # also ends any effect still running
            if state is State.WATCHING:
                if previous is State.REACT:  # keep the countdown that was running
                    self._next_extra = max(self._next_extra, now + AFTER_REACT_PAUSE_S)
                else:
                    lo, hi = self.cfg.extra_gap_s
                    self._next_extra = now + self.rng.uniform(lo, hi)
        else:
            self._play(situation or state.value, now)

    def _play(self, name: str, now: float) -> None:
        sit = self.c.situations[name]
        line = self._pick(name, sit.lines)
        self.situation, self.line = name, line.text
        self.audio.play(self.clips[line], now)
        self._motion_start = now
        if sit.led is not None:
            self.rig.set_led(sit.led)
        if sit.fx is not None:
            self.rig.fx(sit.fx.name, sit.fx.color)
        log.info("say [%s] %s", name, line.text)

    def _pick(self, name: str, lines: tuple[Line, ...]) -> Line:
        """Random line, no repeats until every line has been used, never the same twice in a row."""
        bag = self._bags.get(name)
        if not bag:
            bag = self._bags[name] = list(lines)
            self.rng.shuffle(bag)
            if len(bag) > 1 and bag[-1] == self._last_line.get(name):
                bag[0], bag[-1] = bag[-1], bag[0]
        line = self._last_line[name] = bag.pop()
        return line

    def _situation_done(self, now: float) -> bool:
        if self.audio.playing(now):
            return False
        motion = self.c.situations[self.situation].motion
        return motion is None or now - self._motion_start >= self.c.motions[motion].duration

    def _drive(self, now: float) -> None:
        """Set every rig channel: stance pose, then its loop, then the situation's motion; jaw from audio."""
        stance = self.stance
        targets = dict.fromkeys(self.rig.channels, 0.0)
        targets.update(stance.pose)
        if stance.loop is not None:
            targets.update(sample(self.c.motions[stance.loop], now - self._t0))
        motion = self.c.situations[self.situation].motion if self.situation else None
        if motion is not None:
            targets.update(sample(self.c.motions[motion], now - self._motion_start))
        level = self.audio.level(now)
        targets[self.cfg.jaw_channel] = level if level >= self.cfg.jaw_threshold else 0.0
        for ch, pos in targets.items():
            self.rig.set(ch, pos)

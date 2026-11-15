import random
from dataclasses import replace

import pytest

from puppet.config import load_character
from puppet.events import ARMS_UP, GUEST_ARRIVED, GUEST_LEFT, TOO_CLOSE, WAVE, Event
from puppet.output.backends import MockBackend
from puppet.output.rig import Rig
from puppet.show.audio import AudioPlayer
from puppet.show.show import Show, State

CHARACTER = """
name: Test
colors: {rest: "111111", talk: "222222", alarm: "333333"}
motions:
  sway: {loop: true, head: [[0, 0.3], [1.0, 0.4], [2.0, 0.3]]}
  lift: {head: [[0, 0.3], [1.0, 1.0]]}
  long: {larm: [[0, 0.0], [5.0, 1.0]]}
show:
  idle: {pose: {head: 0.0}, led: rest}
  watching: {pose: {head: 0.3}, loop: sway, led: rest}
  extras: [story, spell]
  extra_gap_s: [5.0, 5.0]
  reacts:
    wave: {situation: wave}
    too_close: {situation: too_close, interrupts: [story, spell]}
  jaw: {channel: jaw, threshold: 0.1}
situations:
  notice: {led: talk, motion: lift, lines: ["Oh. You."]}
  safety: {led: talk, lines: ["Hands inside.", "Stay seated.", "Secure hats."], then: tip}
  tip: {led: talk, lines: ["Tip one.", "Tip two."]}
  story: {led: talk, motion: long, lines: ["Once upon a time there was a sorcerer."]}
  spell: {fx: RAINBOW, lines: ["Release me!"], then: spell_fail}
  spell_fail: {fx: FIZZLE, lines: ["Nothing."]}
  wave: {lines: ["Hello."]}
  too_close: {led: talk, fx: FLASH alarm, lines: ["Back up!"]}
  farewell: {lines: ["Bye."]}
"""


@pytest.fixture
def character(tmp_path, servos):
    path = tmp_path / "test" / "character.yaml"
    path.parent.mkdir()
    path.write_text(CHARACTER, encoding="utf-8")
    return load_character(path, set(servos))


class Harness:
    """Drives a Show on a fake clock at 20 ticks/s, recording every state it passes through."""

    def __init__(self, character, servos, log_dir):
        self.backend = MockBackend(log_dir, recent=100_000)
        self.rig = Rig(servos, self.backend, min_change_deg=1)
        self.show = Show(character, self.rig, AudioPlayer(sound=False), 0.0, random.Random(1))
        self.t = 0.0
        self.states = [self.show.state]

    def event(self, name):
        self.show.handle(Event(name, self.t), self.t)
        self._note()

    def run(self, seconds, step=0.05):
        end = self.t + seconds
        while self.t < end - 1e-9:
            self.t += step
            self.show.tick(self.t)
            self.rig.tick()
            self._note()

    def run_until(self, state, limit=30.0):
        end = self.t + limit
        while self.show.state is not state:
            assert self.t < end, f"never reached {state}; went through {self.states}"
            self.run(0.05)

    def sent(self):
        return list(self.backend.recent_lines)

    def _note(self):
        if self.show.state is not self.states[-1]:
            self.states.append(self.show.state)


@pytest.fixture
def make(character, servos, tmp_path):
    harnesses = []

    def make(**show_overrides):
        c = replace(character, show=replace(character.show, **show_overrides)) if show_overrides else character
        h = Harness(c, servos, tmp_path)
        harnesses.append(h)
        return h

    yield make
    for h in harnesses:
        h.backend.close()


def test_visit_flow(make):
    h = make()
    h.run(1.0)
    assert h.show.state is State.IDLE
    h.event(GUEST_ARRIVED)
    assert h.show.state is State.NOTICE and h.show.line == "Oh. You."
    h.run_until(State.WATCHING)
    assert h.states == [State.IDLE, State.NOTICE, State.SAFETY, State.WATCHING]
    watching_at = h.t
    h.run(4.9)
    assert h.show.state is State.WATCHING  # extra_gap_s is 5 s
    h.run(0.2)
    assert h.show.state in (State.STORY, State.SPELL)
    h.run_until(State.WATCHING)
    h.event(GUEST_LEFT)
    assert h.show.state is State.FAREWELL and h.show.line == "Bye."
    h.run_until(State.IDLE)
    assert watching_at > 0


def test_leaving_beats_everything(make):
    h = make()
    h.event(GUEST_ARRIVED)
    h.run_until(State.SAFETY)
    h.event(GUEST_LEFT)
    assert h.show.state is State.FAREWELL
    assert h.show.audio.clip.text == "Bye."  # the safety line was cut, not overlapped
    h.run_until(State.IDLE)


def test_safety_gives_a_second_tip(make):
    h = make()
    h.event(GUEST_ARRIVED)
    h.run_until(State.SAFETY)
    assert h.show.situation == "safety"
    while h.show.situation == "safety":
        h.run(0.05)
    assert h.show.state is State.SAFETY and h.show.situation == "tip"


def test_tip_extra_is_only_interrupted_by_leaving(make):
    h = make(extras=("tip",))
    h.event(GUEST_ARRIVED)
    h.run_until(State.TIP)
    for gesture in (WAVE, TOO_CLOSE):
        h.event(gesture)
        assert h.show.state is State.TIP
    h.event(GUEST_LEFT)
    assert h.show.state is State.FAREWELL


def test_reaction_keeps_the_extra_countdown(make):
    h = make(extras=("story",))
    h.event(GUEST_ARRIVED)
    h.run_until(State.WATCHING)
    watching_at = h.t
    h.run(0.5)
    h.event(WAVE)
    h.run_until(State.WATCHING)
    h.run(watching_at + 4.9 - h.t)
    assert h.show.state is State.WATCHING
    h.run(0.2)
    assert h.show.state is State.STORY  # 5 s after watching began, not 5 s after the wave


def test_extra_due_during_a_reaction_waits_a_moment(make):
    h = make(extras=("story",))
    h.event(GUEST_ARRIVED)
    h.run_until(State.WATCHING)
    watching_at = h.t
    h.run(4.8)
    h.event(WAVE)  # the story comes due while Ulric is reacting
    h.run_until(State.WATCHING)
    back_at = h.t
    assert back_at > watching_at + 5
    h.run(2.9)
    assert h.show.state is State.WATCHING
    h.run(0.2)
    assert h.show.state is State.STORY


def test_safety_is_only_interrupted_by_leaving(make):
    h = make()
    h.event(GUEST_ARRIVED)
    h.run_until(State.SAFETY)
    line = h.show.line
    for gesture in (WAVE, TOO_CLOSE, ARMS_UP):
        h.event(gesture)
        assert h.show.state is State.SAFETY and h.show.line == line


def test_wave_while_watching_reacts_then_returns(make):
    h = make()
    h.event(GUEST_ARRIVED)
    h.run_until(State.WATCHING)
    h.event(WAVE)
    assert h.show.state is State.REACT and h.show.line == "Hello."
    h.run_until(State.WATCHING)


def test_wave_ignored_during_story_but_too_close_interrupts(make):
    h = make(extras=("story",))
    h.event(GUEST_ARRIVED)
    h.run_until(State.STORY)
    h.event(WAVE)
    assert h.show.state is State.STORY
    h.event(TOO_CLOSE)
    assert h.show.state is State.REACT and h.show.line == "Back up!"
    h.run(0.05)
    assert "FX:FLASH 333333" in h.sent()[-6:]


def test_arms_up_ignored_when_not_in_reacts(make):
    h = make()
    h.event(GUEST_ARRIVED)
    h.run_until(State.WATCHING)
    h.event(ARMS_UP)
    assert h.show.state is State.WATCHING


def test_spell_chains_into_fail_and_lights_return_to_rest(make):
    h = make(extras=("spell",))
    h.event(GUEST_ARRIVED)
    h.run_until(State.SPELL)
    assert h.show.situation == "spell" and "FX:RAINBOW" in h.sent()
    h.run_until(State.WATCHING)
    leds = [ln for ln in h.sent() if ln.startswith(("LED:", "FX:"))]
    assert leds[-3:] == ["FX:RAINBOW", "FX:FIZZLE", "LED:111111"]
    assert State.SPELL in h.states and h.states[-1] is State.WATCHING


def test_extras_alternate(make):
    h = make()
    h.event(GUEST_ARRIVED)
    extras = []
    for _ in range(4):
        h.run_until(State.WATCHING)
        h.run(5.1)
        extras.append(h.show.state)
    assert all(a is not b for a, b in zip(extras, extras[1:])), extras


def test_new_guest_cuts_farewell(make):
    h = make()
    h.event(GUEST_ARRIVED)
    h.run_until(State.SAFETY)
    h.event(GUEST_LEFT)
    h.event(GUEST_ARRIVED)
    assert h.show.state is State.NOTICE


def test_jaw_moves_only_while_talking(make):
    h = make()
    h.run(1.0)
    assert h.backend.state.angles["JAW"] == 90  # rest (closed)
    h.event(GUEST_ARRIVED)
    jaw = []
    while h.show.state is State.NOTICE:
        h.run(0.05)
        jaw.append(h.backend.state.angles["JAW"])
    assert min(jaw) < 88  # opened (conftest's jaw is inverted: open is below rest)
    h.event(GUEST_LEFT)
    h.run_until(State.IDLE)
    h.run(0.1)
    assert h.backend.state.angles["JAW"] == 90


def test_stance_poses(make):
    h = make()
    h.run(0.5)
    assert h.backend.state.angles["HEAD"] == 90  # idle pose: head 0.0 = rest
    h.event(GUEST_ARRIVED)
    h.run_until(State.WATCHING)
    h.run(0.1)
    assert 100 <= h.backend.state.angles["HEAD"] <= 106  # watching: 0.3-0.4 of 90..130


def test_lines_cycle_without_repeats(make, character):
    h = make()
    lines = character.situations["safety"].lines
    picked = [h.show._pick("safety", lines).text for _ in range(6)]
    assert sorted(picked[:3]) == sorted(picked[3:]) == sorted(ln.text for ln in lines)
    assert picked[2] != picked[3]

import random
from dataclasses import replace

import numpy as np
import pytest
from conftest import make_pose

from puppet.config import ConfigError, TalkMotion, load_character, load_config
from puppet.events import ARMS_UP, GUEST_ARRIVED, GUEST_LEFT, TOO_CLOSE, WAVE, Event
from puppet.output.backends import MockBackend
from puppet.output.rig import Rig
from puppet.show.audio import AudioPlayer, Clip
from puppet.show.motion import sample
from puppet.show.show import Show, State, cycle_color, scale_color

CHARACTER = """
name: Test
colors: {rest: "111111", talk: "222222", alarm: "333333"}
motions:
  sway: {loop: true, head: [[0, 0.3], [1.0, 0.4], [2.0, 0.3]]}
  cock: {tilt: [[0, 0.0], [0.5, 1.0], [1.2, 1.0]]}
  lift: {head: [[0, 0.3], [1.0, 1.0]]}
  long: {larm: [[0, 0.0], [5.0, 1.0]]}
show:
  idle: {pose: {head: 0.0}, led: rest}
  watching: {pose: {head: 0.3}, loop: sway, led: rest}
  extras: [story, spell]
  extra_gap_s: [5.0, 5.0]
  reacts:
    wave: {situation: wave}
    too_close: {situation: too_close, interrupts: [story, spell, mimic]}
  jaw: {channel: jaw, threshold: 0.1}
  mimic:
    chance: 0.0   # tests turn it on with make(mimic=...)
    wait_s: [5.0, 5.0]
    duration_s: 15.0
    still_s: 4.0
    still_threshold_sw: 0.3
    mirror: true
    left_arm: larm
    right_arm: rarm
    wrist_range_sw: [1.2, -1.0]
    smoothing_s: 0.0
    start: mimic_start
    end: mimic_end
situations:
  notice: {led: talk, motion: lift, lines: ["Oh. You."]}
  safety: {led: talk, lines: ["Hands inside.", "Stay seated.", "Secure hats."], then: tip}
  tip: {led: talk, lines: ["Tip one.", "Tip two."]}
  story: {led: talk, motion: long, lines: ["Once upon a time there was a sorcerer."]}
  spell: {fx: RAINBOW, lines: ["Release me!"], then: spell_fail}
  spell_fail: {fx: FIZZLE, lines: ["Nothing."]}
  wave: {motion: cock, lines: ["Hello."]}
  too_close: {led: talk, fx: FLASH alarm, lines: ["Back up!"]}
  farewell: {lines: ["Bye."]}
  mimic_start: {lines: ["Copy you."]}
  mimic_end: {lines: ["Boring."]}
"""


@pytest.fixture
def character(tmp_path, servos, head):
    path = tmp_path / "test" / "character.yaml"
    path.parent.mkdir()
    path.write_text(CHARACTER, encoding="utf-8")
    channels = set(servos) - {head.left_ear, head.right_ear} | {"head", "tilt"}
    return load_character(path, channels)


class Harness:
    """Drives a Show on a fake clock at 20 ticks/s, recording every state it passes through."""

    def __init__(self, character, servos, head, log_dir):
        self.backend = MockBackend(log_dir, recent=100_000)
        self.rig = Rig(servos, self.backend, min_change_deg=1, head=head)
        self.show = Show(character, self.rig, AudioPlayer(sound=False), 0.0, random.Random(1))
        self.t = 0.0
        self.states = [self.show.state]
        self.pose = None  # optional: t -> PoseFrame, fed to the show every tick

    def event(self, name):
        self.show.handle(Event(name, self.t), self.t)
        self._note()

    def run(self, seconds, step=0.05):
        end = self.t + seconds
        while self.t < end - 1e-9:
            self.t += step
            if self.pose is not None:
                self.show.observe(self.pose(self.t), self.t)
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


def no_talk_motion(character):
    """The character without its talk_motion layer, for checking the keyframed choreography exactly."""
    return replace(character, show=replace(character.show, talk_motion=None))


@pytest.fixture
def make(character, servos, head, tmp_path):
    harnesses = []

    def make(**show_overrides):
        c = replace(character, show=replace(character.show, **show_overrides)) if show_overrides else character
        h = Harness(c, servos, head, tmp_path)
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


def test_cycle_color_blends_through_and_back_to_the_first():
    colors = ("000000", "FF0000", "0000FF")  # 3 colors over 3 s: one second per blend
    assert cycle_color(colors, 3.0, 0.0) == "000000"
    assert cycle_color(colors, 3.0, 0.5) == "800000"  # halfway from black to red
    assert cycle_color(colors, 3.0, 1.0) == "FF0000"
    assert cycle_color(colors, 3.0, 2.5) == "000080"  # halfway from blue back to black
    assert cycle_color(colors, 3.0, 3.0) == "000000"  # and round again
    assert cycle_color(colors, 3.0, 0.53) == cycle_color(colors, 3.0, 0.5)  # changes at most every 0.1 s


def test_demo_intro_runs_greeting_and_backstory_with_timed_gestures_and_lights(project_root, tmp_path):
    class TrackingAudio(AudioPlayer):
        def __init__(self):
            super().__init__(sound=False)
            self.ambience_active = False

        def play_ambience(self, path, volume=1.0):
            self.ambience_active = True

        def stop_all(self):
            super().stop_all()
            self.ambience_active = False

    cfg = load_config(project_root)
    backend = MockBackend(tmp_path, recent=100_000)
    rig = Rig(cfg.hardware.servos, backend, min_change_deg=1,
              max_step_deg=cfg.hardware.output.max_speed_dps / cfg.hardware.output.rate_hz,
              head=cfg.hardware.head)
    audio = TrackingAudio()
    show = Show(no_talk_motion(cfg.character), rig, audio, 0.0, random.Random(1))
    greeting_line = cfg.character.situations["demo_greeting"].lines[0]
    show.clips[greeting_line] = Clip(greeting_line.text, 23.04, np.full(768, 0.6, np.float32))
    backstory_line = cfg.character.situations["demo_backstory"].lines[0]
    show.clips[backstory_line] = Clip(backstory_line.text, 34.2187, np.full(1141, 0.6, np.float32))
    try:
        show.perform("demo_intro", 0.0)
        assert audio.ambience_active
        now = 0.0
        while show.situation != "demo_lightning" and now < 10.0:
            now += 0.05
            show.tick(now)
            rig.tick()
        assert show.situation == "demo_lightning"
        assert rig._targets["jaw"] == 1.0
        lightning_start = now
        now = lightning_start + 1.5
        show.tick(now)
        rig.tick()
        assert rig._targets["jaw"] == 1.0

        now = lightning_start + 2.01
        show.tick(now)
        rig.tick()
        assert show.situation == "demo_greeting"
        greeting_start = now

        def advance_to(seconds):
            nonlocal now
            target = greeting_start + seconds
            while now < target:
                now = min(now + 0.05, target)
                show.tick(now)
                rig.tick()

        advance_to(0.0)
        assert rig._head_pose["head"] == pytest.approx(0.9)
        assert rig._targets["jaw"] == pytest.approx(0.6)
        advance_to(7.0)
        assert rig._targets["larm"] == pytest.approx(1.0)
        assert rig._targets["rarm"] == pytest.approx(0.5)
        advance_to(13.75)
        assert rig._targets["larm"] == pytest.approx(0.0)
        assert rig._targets["rarm"] == pytest.approx(0.0)
        assert rig._head_pose["head"] == pytest.approx(0.5)
        assert rig._head_pose["tilt"] == pytest.approx(-0.65)
        advance_to(16.5)
        assert rig._head_pose["head"] == pytest.approx(0.5)
        advance_to(18.37)
        assert rig._targets["rarm"] == pytest.approx(0.65)
        advance_to(18.57)
        assert rig._targets["rarm"] == pytest.approx(0.0)
        advance_to(20.5)
        assert rig._head_pose["head"] == pytest.approx(0.9)
        assert rig._head_pose["tilt"] == pytest.approx(0.0)
        advance_to(23.1)
        assert show.state is State.REACT
        assert show.situation == "demo_backstory_wait"
        assert rig._head_pose["head"] == pytest.approx(0.9)
        assert rig._targets["larm"] == 0.0 and rig._targets["rarm"] == 0.0
        assert rig._targets["jaw"] == 0.0

        advance_to(25.1)
        assert show.situation == "demo_backstory"
        backstory_start = now

        def advance_backstory(seconds):
            nonlocal now
            target = backstory_start + seconds
            while now < target:
                now = min(now + 0.05, target)
                show.tick(now)
                rig.tick()

        advance_backstory(0.0)
        assert rig._targets["jaw"] == pytest.approx(0.6)
        advance_backstory(4.0)
        assert rig._head_pose["head"] == pytest.approx(0.98)
        assert rig._targets["larm"] == pytest.approx(1.0)
        assert rig._targets["rarm"] == pytest.approx(1.0)
        advance_backstory(10.25)
        assert rig._targets["larm"] == pytest.approx(0.0)
        assert rig._targets["rarm"] == pytest.approx(0.0)
        advance_backstory(10.8)
        assert rig._head_pose["tilt"] == pytest.approx(0.0)
        advance_backstory(18.0)
        assert rig._head_pose["head"] == pytest.approx(0.98)
        assert rig._head_pose["tilt"] == pytest.approx(0.0)
        advance_backstory(18.25)
        assert "FX:BATTLE" in backend.recent_lines
        advance_backstory(26.5)
        assert rig._targets["rarm"] == pytest.approx(0.4)
        assert rig._head_pose["tilt"] == pytest.approx(-0.85)
        advance_backstory(28.5)
        assert rig._targets["larm"] == pytest.approx(0.4)
        assert rig._head_pose["tilt"] == pytest.approx(0.85)
        advance_backstory(30.3)
        assert rig._targets["larm"] == pytest.approx(0.0)
        assert rig._targets["rarm"] == pytest.approx(0.0)
        assert rig._head_pose["head"] == pytest.approx(0.98)
        assert rig._head_pose["tilt"] == pytest.approx(0.0)
        advance_backstory(34.3)
        assert show.state is State.REACT
        assert show.situation == "demo_ride_safety_wait"
        assert rig._targets["jaw"] == pytest.approx(0.0)
        assert rig._targets["larm"] == pytest.approx(0.0)
        assert rig._targets["rarm"] == pytest.approx(0.0)
        assert rig._head_pose["head"] == pytest.approx(0.9)
        effects = [line for line in backend.recent_lines if line.startswith("FX:")]
        assert effects[:4] == [
            "FX:MOON", "FX:LIGHTNING 5E9FDF", "FX:AMBIENT 5E9FDF", "FX:FADE 500000",
        ]
        assert effects[-6:] == [
            "FX:FADETO FFC34A", "FX:EDGEOUT FFC34A", "FX:BATTLE",
            "FX:FADETO 5A103E", "FX:FADEAMBIENT 5E9FDF", "FX:AMBIENT 5E9FDF",
        ]
        assert effects[-1] == "FX:AMBIENT 5E9FDF"
        assert audio.ambience_active
        show.reset(now)
        assert audio.ambience_active
    finally:
        show.stop()
        backend.close()


def test_demo_ride_safety_runs_timed_motions_jaw_and_lights(project_root, tmp_path):
    cfg = load_config(project_root)
    backend = MockBackend(tmp_path, recent=100_000)
    rig = Rig(cfg.hardware.servos, backend, min_change_deg=1,
              max_step_deg=cfg.hardware.output.max_speed_dps / cfg.hardware.output.rate_hz,
              head=cfg.hardware.head)
    audio = AudioPlayer(sound=False)
    played_effects = []
    audio.play_effect = lambda path, volume=1.0: played_effects.append((path, volume))
    show = Show(no_talk_motion(cfg.character), rig, audio, 0.0, random.Random(1))
    line = cfg.character.situations["demo_ride_safety"].lines[0]
    show.clips[line] = Clip(line.text, 60.885, np.zeros(2030, np.float32))
    try:
        show.perform("demo_ride_safety", 0.0)
        now = 0.0

        def advance_to(seconds):
            nonlocal now
            while now < seconds:
                now = min(now + 0.05, seconds)
                show.tick(now)
                rig.tick()

        advance_to(3.55)
        assert rig._targets["rarm"] == pytest.approx(1.0)
        advance_to(4.15)
        assert rig._targets["rarm"] == pytest.approx(0.0)
        advance_to(16.0)
        assert rig._targets["larm"] == pytest.approx(1.0)
        assert rig._targets["rarm"] == pytest.approx(1.0)
        advance_to(19.0)
        assert rig._targets["larm"] == pytest.approx(0.2)
        assert rig._targets["rarm"] == pytest.approx(0.2)
        advance_to(20.5)
        assert rig._targets["larm"] == pytest.approx(0.0)
        assert rig._targets["rarm"] == pytest.approx(0.0)
        advance_to(26.0)
        assert rig._targets["larm"] == pytest.approx(1.0)
        assert rig._targets["rarm"] == pytest.approx(1.0)
        advance_to(30.70)
        assert played_effects == []
        advance_to(30.75)
        assert played_effects == [
            (project_root / "content" / "ulric" / "audio" / "Scream.wav", 1.0),
        ]
        assert audio.playing(now)
        assert rig._targets["jaw"] == pytest.approx(1.0)
        advance_to(31.25)
        assert len(played_effects) == 1
        assert [line for line in backend.recent_lines if line == "FX:FLASH 500000"] == ["FX:FLASH 500000"]
        assert rig._targets["larm"] == pytest.approx(0.0)
        assert rig._head_pose["head"] == pytest.approx(0.1)
        assert rig._head_pose["tilt"] == pytest.approx(1.0)
        advance_to(32.5)
        assert rig._head_pose["head"] == pytest.approx(0.98)
        assert rig._head_pose["tilt"] == pytest.approx(0.0)
        advance_to(33.0)
        assert rig._targets["jaw"] == pytest.approx(0.0)
        assert rig._targets["larm"] == pytest.approx(0.0)
        assert rig._targets["rarm"] == pytest.approx(0.0)
        advance_to(36.0)
        assert rig._targets["larm"] == pytest.approx(0.3)
        assert rig._targets["rarm"] == pytest.approx(0.35)
        advance_to(37.2)
        assert rig._targets["rarm"] == pytest.approx(0.65)
        advance_to(37.6)
        assert rig._targets["rarm"] == pytest.approx(0.65)
        advance_to(38.0)
        assert rig._targets["rarm"] == pytest.approx(0.65)
        advance_to(38.2)
        assert rig._targets["rarm"] == pytest.approx(0.35)
        assert rig._head_pose["tilt"] == pytest.approx(-0.5)
        advance_to(39.0)
        assert rig._head_pose["tilt"] == pytest.approx(0.0)
        advance_to(44.0)
        assert rig._targets["larm"] == pytest.approx(0.0)
        assert rig._targets["rarm"] == pytest.approx(0.0)
        advance_to(48.75)
        assert rig._targets["larm"] == pytest.approx(1.0)
        assert rig._targets["rarm"] == pytest.approx(1.0)
        advance_to(49.4)
        assert rig._targets["larm"] == pytest.approx(0.0)
        assert rig._targets["rarm"] == pytest.approx(0.0)
        advance_to(58.12)
        assert rig._targets["rarm"] == pytest.approx(0.32)
        advance_to(58.52)
        assert rig._targets["larm"] == pytest.approx(0.32)
        advance_to(60.25)
        assert rig._targets["larm"] == pytest.approx(0.0)
        assert rig._targets["rarm"] == pytest.approx(0.0)
        advance_to(66.5)
        assert show.state is State.REACT
        assert show.situation == "demo_sleep_transition"
        advance_to(69.0)
        assert show.state is State.WATCHING
        effects = [line for line in backend.recent_lines if line.startswith("FX:")]
        assert effects[-9:] == [
            "FX:FLASH 500000", "FX:LIGHTNING 5E9FDF", "FX:CANDLE B84412",
            "FX:CANDLEOUT B84412", "FX:SOLID 000000", "FX:OFF",
            "FX:CANDLEIN B84412", "FX:FADEAMBIENT 5E9FDF", "FX:AMBIENT 5E9FDF",
        ]
        assert effects[-1] == "FX:AMBIENT 5E9FDF"
    finally:
        show.stop()
        backend.close()


def test_demo_sleep_wakes_to_persistent_mimic_and_sleeps_when_guest_leaves(project_root, tmp_path):
    class FakeMicrophone:
        level = 0.7

        def __init__(self):
            self.started = 0
            self.stopped = 0

        def start(self):
            self.started += 1

        def stop(self):
            self.stopped += 1

        def close(self):
            self.stop()

    cfg = load_config(project_root)
    backend = MockBackend(tmp_path, recent=100_000)
    rig = Rig(cfg.hardware.servos, backend, min_change_deg=1,
              max_step_deg=cfg.hardware.output.max_speed_dps / cfg.hardware.output.rate_hz,
              head=cfg.hardware.head)
    microphone = FakeMicrophone()
    show = Show(cfg.character, rig, AudioPlayer(sound=False), 0.0, microphone=microphone)
    try:
        show.handle(Event(GUEST_ARRIVED, 0.0), 0.0)
        show.start_demo(0.1)
        assert show.state is State.REACT and show.situation == "demo_intro"
        now = 0.1
        for _ in range(1000):
            if show.state is State.SLEEP:
                break
            now += 0.25
            show.tick(now)
        assert show.state is State.SLEEP and show.situation == "demo_sleep_transition"
        assert show._demo_interaction_active
        show.handle(Event(WAVE, now + 2.69), now + 2.69)
        assert show.state is State.SLEEP
        hello = cfg.character.situations["demo_wave_back"].lines[0]
        show.clips[hello] = Clip(hello.text, 0.1, np.zeros(1, np.float32))
        wave_at = now + 2.71
        show.handle(Event(WAVE, wave_at), wave_at)
        assert show.state is State.REACT and show.situation == "demo_wave_back"
        show.tick(wave_at + 1.9)
        assert show.state is State.MIMIC
        assert show.situation is None
        assert microphone.started == 1
        assert rig._head_pose["head"] == pytest.approx(0.9)
        assert rig._head_pose["tilt"] == pytest.approx(0.0)
        show.tick(wave_at + 5.9)
        assert rig._head_pose["head"] == pytest.approx(0.98)
        assert rig._head_pose["tilt"] == pytest.approx(0.0)
        show.tick(wave_at + 5.92)
        assert rig._targets["jaw"] == pytest.approx(0.7)

        goodbye = cfg.character.situations["farewell"].lines[0]
        show.clips[goodbye] = Clip(goodbye.text, 0.1, np.zeros(1, np.float32))
        show.handle(Event(GUEST_LEFT, wave_at + 5.95), wave_at + 5.95)
        assert show.state is State.FAREWELL and show.situation == "farewell"
        assert show.line == "Goodbye"
        assert cfg.character.situations["farewell"].lines[0].file.name == "UlricGoodbye.wav"
        show.tick(wave_at + 7.1)
        assert show.state is State.SLEEP and show.situation == "demo_sleep"
        assert microphone.stopped >= 2
    finally:
        show.stop()
        backend.close()


def test_standalone_demo_scene_returns_to_idle_instead_of_following_chain(project_root, tmp_path):
    cfg = load_config(project_root)
    backend = MockBackend(tmp_path, recent=100_000)
    rig = Rig(cfg.hardware.servos, backend, min_change_deg=1,
              max_step_deg=cfg.hardware.output.max_speed_dps / cfg.hardware.output.rate_hz,
              head=cfg.hardware.head)
    show = Show(cfg.character, rig, AudioPlayer(sound=False), 0.0, random.Random(1))
    try:
        show.start_demo_part("demo_backstory", 0.0)
        assert show.state is State.REACT and show.situation == "demo_backstory"
        show.tick(34.3)
        rig.tick()
        assert show.state is State.IDLE and show.situation is None
        assert "FX:MOON" in backend.recent_lines
    finally:
        show.stop()
        backend.close()


def test_direct_sleep_mode_does_not_play_goodbye_when_guest_leaves(project_root, tmp_path):
    cfg = load_config(project_root)
    backend = MockBackend(tmp_path, recent=100_000)
    rig = Rig(cfg.hardware.servos, backend, min_change_deg=1,
              max_step_deg=cfg.hardware.output.max_speed_dps / cfg.hardware.output.rate_hz,
              head=cfg.hardware.head)
    show = Show(cfg.character, rig, AudioPlayer(sound=False), 0.0, random.Random(1))
    try:
        show.start_interaction(0.0)
        assert show.state is State.SLEEP and show.situation == "demo_sleep"
        show.handle(Event(GUEST_LEFT, 0.1), 0.1)
        assert show.state is State.SLEEP and show.situation == "demo_sleep"
        assert show.line is None
    finally:
        show.stop()
        backend.close()


def test_initial_idle_reuses_demo_intro_resting_ambience_pose_and_lights(project_root, tmp_path):
    class TrackingAudio(AudioPlayer):
        def __init__(self):
            super().__init__(sound=False)
            self.ambience = None

        def play_ambience(self, path, volume=1.0):
            self.ambience = (path, volume)

    cfg = load_config(project_root)
    backend = MockBackend(tmp_path, recent=100_000)
    rig = Rig(cfg.hardware.servos, backend, min_change_deg=1,
              max_step_deg=cfg.hardware.output.max_speed_dps / cfg.hardware.output.rate_hz,
              head=cfg.hardware.head)
    audio = TrackingAudio()
    show = Show(cfg.character, rig, audio, 0.0, random.Random(1))
    try:
        intro = cfg.character.situations["demo_intro"]
        assert show.state is State.IDLE
        assert audio.ambience == (intro.ambience.path, intro.ambience.volume)
        show.tick(0.1)
        rig.tick()
        assert "FX:MOON" in backend.recent_lines
        assert rig._head_pose["head"] == pytest.approx(0.0)
        assert rig._head_pose["tilt"] == pytest.approx(0.0)
        assert rig._targets["larm"] == rig._targets["rarm"] == 0.0
    finally:
        show.stop()
        backend.close()


def test_scale_color():
    assert scale_color("FF8000", 1.0) == "FF8000"
    assert scale_color("FF8000", 0.5) == "804000"
    assert scale_color("FF8000", 0.0) == "000000"


def test_stance_light_is_dim_when_quiet_and_brightens_while_talking(make):
    h = make(led_quiet=0.5)  # stance light "rest" = 111111
    h.run(0.5)
    leds = lambda: [ln for ln in h.sent() if ln.startswith("LED:")]
    assert leds()[-1] == "LED:080808"  # quiet: half of 11
    h.show.perform("mimic_start", h.t)  # a line with no led of its own
    h.run(0.6)
    assert leds()[-1] == "LED:111111"  # talking: full
    h.run_until(State.WATCHING)
    h.run(1.0)
    assert leds()[-1] == "LED:080808"  # quiet again once the line ends


def test_situation_led_and_fx_override_the_stance_light(make):
    h = make(led_quiet=0.5)
    h.event(GUEST_ARRIVED)  # notice has led: talk
    h.run(0.5)
    assert [ln for ln in h.sent() if ln.startswith("LED:")][-1] == "LED:222222"
    h.run_until(State.WATCHING)
    h.event(TOO_CLOSE)  # fx: FLASH alarm; the stance light mustn't cut the flash short
    h.run(0.5)
    assert not any(ln.startswith("LED:") for ln in h.sent()[h.sent().index("FX:FLASH 333333"):])


def test_cycling_stance_light_pauses_for_situations(make, character):
    cycle = ("000000", "FFFFFF")
    h = make(idle=replace(character.show.idle, led="000000", led_cycle=cycle, led_cycle_s=2.0),
             watching=replace(character.show.watching, led="000000", led_cycle=cycle, led_cycle_s=2.0))
    h.run(2.0)
    idle_leds = {ln for ln in h.sent() if ln.startswith("LED:")}
    assert len(idle_leds) > 10 and "LED:FFFFFF" in idle_leds  # blending while idle
    h.event(GUEST_ARRIVED)
    h.run(0.5)
    assert [ln for ln in h.sent() if ln.startswith("LED:")][-1] == "LED:222222"  # talking color holds
    h.run_until(State.WATCHING)
    h.run(1.0)
    assert len({ln for ln in h.sent()[-20:] if ln.startswith("LED:")}) > 5  # cycling again while watching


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
    assert h.backend.state.angles["LEAR"] == h.backend.state.angles["REAR"] == 90  # idle pose: head 0.0 = rest
    h.event(GUEST_ARRIVED)
    h.run_until(State.WATCHING)
    h.run(0.1)
    assert 102 <= h.backend.state.angles["LEAR"] <= 106  # watching: 0.3-0.4 of 90..130
    assert 74 <= h.backend.state.angles["REAR"] <= 78    # same pitch on the mirrored ear: 0.3-0.4 of 90..50


def test_lines_cycle_without_repeats(make, character):
    h = make()
    lines = character.situations["safety"].lines
    picked = [h.show._pick("safety", lines).text for _ in range(6)]
    assert sorted(picked[:3]) == sorted(picked[3:]) == sorted(ln.text for ln in lines)
    assert picked[2] != picked[3]


# ---------------------------------------------------------------- mimic

RAISED = 0.5 - 0.25  # wrist y one shoulder width above the shoulders (make_pose: sw 0.2, shoulders at y 0.5)


def mimic_on(character, **changes):
    return replace(character.show.mimic, chance=1.0, **changes)


def guest_raising_right_arm(t):
    """The guest's right wrist goes up over the shoulder, wiggling so it never counts as still."""
    return make_pose(t, right_wrist=(0.4 + 0.1 * (int(t * 4) % 2), RAISED))


def test_mimic_starts_after_wait_and_mirrors_arms(make, character):
    h = make(mimic=mimic_on(character), extras=())
    h.pose = guest_raising_right_arm
    h.event(GUEST_ARRIVED)
    h.run_until(State.WATCHING)
    watching_at = h.t
    h.run_until(State.MIMIC)
    assert h.t == pytest.approx(watching_at + 5.0, abs=0.06) and h.show.line == "Copy you."
    h.run(1.0)
    # Mirrored: the guest's RIGHT arm drives Ulric's LEFT arm (conftest larm: rest 20, max 150).
    assert h.backend.state.angles["LARM"] > 100
    assert h.backend.state.angles["RARM"] == 20


def test_mimic_unmirrored(make, character):
    h = make(mimic=mimic_on(character, mirror=False), extras=())
    h.pose = guest_raising_right_arm
    h.event(GUEST_ARRIVED)
    h.run_until(State.MIMIC)
    h.run(1.0)
    assert h.backend.state.angles["RARM"] > 100 and h.backend.state.angles["LARM"] == 20


def test_mimic_ends_when_guest_is_still(make, character):
    h = make(mimic=mimic_on(character), extras=())
    h.pose = lambda t: make_pose(t)  # arms hanging, not moving
    h.event(GUEST_ARRIVED)
    h.run_until(State.MIMIC)
    started = h.t
    while h.show.line != "Boring.":
        h.run(0.05)
        assert h.show.state is State.MIMIC
    assert h.t - started == pytest.approx(4.0, abs=0.1)  # still_s
    h.run_until(State.WATCHING)


def test_mimic_ends_after_duration_even_if_moving(make, character):
    h = make(mimic=mimic_on(character), extras=())
    h.pose = guest_raising_right_arm
    h.event(GUEST_ARRIVED)
    h.run_until(State.MIMIC)
    started = h.t
    while h.show.line != "Boring.":
        h.run(0.05)
    assert h.t - started == pytest.approx(15.0, abs=0.1)  # duration_s


def test_mimic_once_per_visit_and_ignores_waves(make, character):
    h = make(mimic=mimic_on(character), extras=())
    h.pose = lambda t: make_pose(t)
    h.event(GUEST_ARRIVED)
    h.run_until(State.MIMIC)
    h.event(WAVE)
    assert h.show.state is State.MIMIC
    h.run_until(State.WATCHING)
    h.run(30.0)
    assert h.states.count(State.MIMIC) == 1
    h.event(GUEST_LEFT)
    h.run_until(State.IDLE)
    h.event(GUEST_ARRIVED)  # a new visit rolls again
    h.run_until(State.MIMIC)


def test_mimic_interrupted_by_too_close_and_leaving(make, character):
    h = make(mimic=mimic_on(character), extras=())
    h.pose = guest_raising_right_arm
    h.event(GUEST_ARRIVED)
    h.run_until(State.MIMIC)
    h.event(TOO_CLOSE)
    assert h.show.state is State.REACT
    h.run_until(State.WATCHING)
    h.run(20.0)
    assert h.states.count(State.MIMIC) == 1  # interrupted still counts as this visit's mimic
    h.event(GUEST_LEFT)
    assert h.show.state is State.FAREWELL


def test_no_mimic_when_chance_is_zero(make):
    h = make(extras=())
    h.pose = guest_raising_right_arm
    h.event(GUEST_ARRIVED)
    h.run_until(State.WATCHING)
    h.run(30.0)
    assert State.MIMIC not in h.states


def test_tilt_lifts_one_ear_and_drops_the_other(make):
    h = make()
    h.event(GUEST_ARRIVED)
    h.run_until(State.WATCHING)
    h.run(2.0)  # the sway loop is back at head 0.3
    h.event(WAVE)
    h.run(0.8)  # the wave's head-cock is holding tilt 1.0 (tilt_range 0.25)
    assert h.show.state is State.REACT
    angles = h.backend.state.angles
    assert angles["LEAR"] > 110 and angles["REAR"] > 84  # left ear pulled up, right ear let down


def test_perform_plays_a_situation_then_watches(make):
    h = make()
    h.show.perform("wave", h.t)  # straight from idle, no guest needed
    assert h.show.state is State.REACT and h.show.line == "Hello."
    h.run_until(State.WATCHING)
    with pytest.raises(KeyError):
        h.show.perform("nonsense", h.t)


def test_reset_goes_straight_to_idle(make):
    h = make()
    h.event(GUEST_ARRIVED)
    h.run_until(State.SAFETY)
    h.show.reset(h.t)
    assert h.show.state is State.IDLE and h.show.line is None


def _project_show(project_root, tmp_path, audio=None):
    cfg = load_config(project_root)
    backend = MockBackend(tmp_path, recent=100_000)
    rig = Rig(cfg.hardware.servos, backend, min_change_deg=1,
              max_step_deg=cfg.hardware.output.max_speed_dps / cfg.hardware.output.rate_hz,
              head=cfg.hardware.head)
    show = Show(cfg.character, rig, audio or AudioPlayer(sound=False), 0.0, random.Random(1))
    return cfg, backend, rig, show


def _tick_until(show, state, now, limit=200.0, step=0.25):
    end = now + limit
    while show.state is not state:
        assert now < end, f"never reached {state}; stuck in {show.state} ({show.situation})"
        now += step
        show.tick(now)
    return now


def test_auto_show_sleeps_wakes_for_a_guest_runs_the_safety_clips_and_sleeps_again(project_root, tmp_path):
    cfg, backend, rig, show = _project_show(project_root, tmp_path)
    try:
        show.start_auto(0.0)
        assert show.state is State.SLEEP and show.situation == "asleep"
        show.handle(Event(WAVE, 0.5), 0.5)          # waves don't wake him
        show.handle(Event(GUEST_LEFT, 0.6), 0.6)    # nobody to say goodbye to
        assert show.state is State.SLEEP and show.line is None

        show.handle(Event(GUEST_ARRIVED, 1.0), 1.0)
        assert show.state is State.NOTICE and show.situation == "notice"
        played, now = [], 1.0
        while show.state is not State.WATCHING:
            assert now < 200, show.situation
            if show.situation and (not played or played[-1] != show.situation):
                played.append(show.situation)
            now += 0.25
            show.tick(now)
        rules = ["safety_listen", "safety_seat", "safety_limbs", "safety_belongings", "safety_dark"]
        assert played[:2] == ["notice", "greeting"] and len(played) == 3 and played[2] in rules
        assert cfg.character.situations["safety_listen"].lines[0].file.name == "UlricSafety1Listen.wav"

        show.handle(Event(WAVE, now), now)
        assert show.state is State.REACT and show.situation == "wave"
        now = _tick_until(show, State.WATCHING, now)

        show.handle(Event(GUEST_LEFT, now), now)
        assert show.state is State.FAREWELL and show.line == "Goodbye"
        now = _tick_until(show, State.SLEEP, now)
        assert show.situation == "asleep"

        # The next guest gets the whole visit again.
        show.handle(Event(GUEST_ARRIVED, now + 1), now + 1)
        assert show.state is State.NOTICE
    finally:
        show.stop()
        backend.close()


def test_auto_show_a_new_guest_cuts_the_farewell_short(project_root, tmp_path):
    _, backend, _, show = _project_show(project_root, tmp_path)
    try:
        show.start_auto(0.0)
        show.handle(Event(GUEST_ARRIVED, 1.0), 1.0)
        show.handle(Event(GUEST_LEFT, 2.0), 2.0)
        assert show.state is State.FAREWELL
        show.handle(Event(GUEST_ARRIVED, 2.5), 2.5)
        assert show.state is State.NOTICE
    finally:
        show.stop()
        backend.close()


def test_auto_show_story_plays_the_backstory_and_too_close_cuts_it(project_root, tmp_path):
    _, backend, _, show = _project_show(project_root, tmp_path)
    try:
        show.start_auto(0.0)
        show.handle(Event(GUEST_ARRIVED, 1.0), 1.0)
        now = _tick_until(show, State.WATCHING, 1.0)
        now = _tick_until(show, State.STORY, now, limit=1000.0)  # extras are random; wait for the story
        assert show.situation == "story" and show.line == "Ulric backstory"
        show.handle(Event(TOO_CLOSE, now), now)
        assert show.state is State.REACT and show.situation == "too_close"
    finally:
        show.stop()
        backend.close()


def test_keys_leave_the_auto_show(project_root, tmp_path):
    _, backend, _, show = _project_show(project_root, tmp_path)
    try:
        show.start_auto(0.0)
        show.reset(0.1)
        assert show.state is State.IDLE
        show.handle(Event(GUEST_LEFT, 0.2), 0.2)
        show.handle(Event(GUEST_ARRIVED, 0.3), 0.3)  # resting mode isn't the automatic show, but still visits
        assert show.state is State.NOTICE
        show.handle(Event(GUEST_LEFT, 0.4), 0.4)
        _tick_until(show, State.IDLE, 0.4)            # and goes back to rest, not to sleep
    finally:
        show.stop()
        backend.close()


def test_start_auto_needs_auto_sleep(make):
    h = make()
    with pytest.raises(ValueError, match="auto_sleep"):
        h.show.start_auto(0.0)


def test_auto_show_safety_and_tips_share_one_rotation_of_rules(project_root, tmp_path):
    cfg, backend, _, show = _project_show(project_root, tmp_path)
    rules = {"safety_listen", "safety_seat", "safety_limbs", "safety_belongings", "safety_dark"}
    try:
        show.start_auto(0.0)
        show.handle(Event(GUEST_ARRIVED, 1.0), 1.0)
        now = 1.0
        heard = []
        while len(heard) < 5:
            assert now < 2000, heard
            now += 0.25
            show.tick(now)
            if show.situation in rules and (not heard or heard[-1] != show.situation):
                heard.append(show.situation)
        assert set(heard) == rules                     # every rule once before any repeats
        assert {show.state for _ in [0]} <= {State.SAFETY, State.TIP}
    finally:
        show.stop()
        backend.close()


def test_one_of_picks_from_its_list_and_follows_the_pick(make, character):
    sits = dict(character.situations)
    sits["notice"] = replace(sits["story"], one_of=("tip", "wave"), lines=(), motion=None, led=None, then=None)
    h = make()
    h.show.c = replace(character, situations=sits)
    h.event(GUEST_ARRIVED)
    first = h.show.situation
    assert h.show.state is State.NOTICE and first in ("tip", "wave")
    h.show.reset(h.t)
    h.event(GUEST_ARRIVED)
    assert h.show.situation in ("tip", "wave") and h.show.situation != first  # rotation, no repeat


def _auto_visit_in_greeting(project_root, tmp_path):
    """An automatic show with a guest who has just been greeted (state NOTICE, situation greeting)."""
    cfg, backend, rig, show = _project_show(project_root, tmp_path)
    show.start_auto(0.0)
    show.handle(Event(GUEST_ARRIVED, 1.0), 1.0)
    now = 1.0
    while show.situation != "greeting":
        now += 0.25
        show.tick(now)
    return cfg, backend, show, now


def _tick_until_situation_changes(show, now, step=0.25, limit=200.0):
    start, end = show.situation, now + limit
    while show.situation == start:
        assert now < end
        now += step
        show.tick(now)
    return now


def test_wave_during_a_line_is_answered_when_it_ends_then_the_show_carries_on(project_root, tmp_path):
    _, backend, show, now = _auto_visit_in_greeting(project_root, tmp_path)
    try:
        show.handle(Event(WAVE, now + 15), now + 15)   # 15 s into the 23 s greeting
        assert show.state is State.NOTICE and show.situation == "greeting"
        now = _tick_until_situation_changes(show, now)
        assert show.state is State.REACT and show.situation == "wave"  # as soon as the greeting ends
        now = _tick_until_situation_changes(show, now)
        assert show.state is State.SAFETY                 # then the safety clip, as planned
    finally:
        show.stop()
        backend.close()


def test_only_one_wave_is_remembered(project_root, tmp_path):
    _, backend, show, now = _auto_visit_in_greeting(project_root, tmp_path)
    try:
        for t in (14, 15, 16, 17, 18):                   # lots of waves during one line
            show.handle(Event(WAVE, now + t), now + t)
        now = _tick_until_situation_changes(show, now)
        assert show.situation == "wave"
        now = _tick_until_situation_changes(show, now)
        assert show.state is State.SAFETY                 # one wave back, not five
        now = _tick_until(show, State.WATCHING, now)      # and none left over after the safety clip
        assert show.state is State.WATCHING
    finally:
        show.stop()
        backend.close()


def test_a_remembered_wave_is_forgotten_after_remember_s(project_root, tmp_path):
    _, backend, show, now = _auto_visit_in_greeting(project_root, tmp_path)
    try:
        show.handle(Event(WAVE, now + 1), now + 1)       # early in the greeting: > 10 s before it ends
        now = _tick_until_situation_changes(show, now)
        assert show.state is State.SAFETY
    finally:
        show.stop()
        backend.close()


def test_too_close_during_safety_waits_for_the_clip_and_replaces_a_remembered_wave(project_root, tmp_path):
    cfg, backend, show, now = _auto_visit_in_greeting(project_root, tmp_path)
    try:
        now = _tick_until(show, State.SAFETY, now)
        clip_s = cfg.character.motions[show.situation].duration  # the clips are 8-14 s long
        show.handle(Event(WAVE, now + 1), now + 1)
        show.handle(Event(TOO_CLOSE, now + 2), now + 2)
        assert show.state is State.SAFETY                 # a safety clip isn't cut off
        late = now + clip_s - 2                           # still too close: refreshes the memory
        show.handle(Event(TOO_CLOSE, late), late)
        now = _tick_until_situation_changes(show, late)
        assert show.state is State.REACT and show.situation == "too_close"
        now = _tick_until(show, State.WATCHING, now)      # the wave was replaced, not queued behind it
    finally:
        show.stop()
        backend.close()


def test_leaving_forgets_a_remembered_gesture(project_root, tmp_path):
    _, backend, show, now = _auto_visit_in_greeting(project_root, tmp_path)
    try:
        show.handle(Event(WAVE, now + 1), now + 1)
        show.handle(Event(GUEST_LEFT, now + 2), now + 2)
        assert show._pending is None
    finally:
        show.stop()
        backend.close()


def test_mimic_is_an_extra_in_the_auto_show_and_too_close_ends_it(project_root, tmp_path):
    cfg, backend, _, show = _project_show(project_root, tmp_path)
    try:
        assert "mimic" in cfg.character.show.extras and cfg.character.show.mimic.chance == 0.0
        show.start_auto(0.0)
        show.handle(Event(GUEST_ARRIVED, 1.0), 1.0)
        now = _tick_until(show, State.MIMIC, 1.0, limit=2000.0)
        show.handle(Event(WAVE, now + 0.1), now + 0.1)
        assert show.state is State.MIMIC and show._pending is None   # waves aren't remembered while copying
        show.handle(Event(TOO_CLOSE, now + 0.2), now + 0.2)
        assert show.state is State.REACT and show.situation == "too_close"
    finally:
        show.stop()
        backend.close()


def test_mimic_gets_mad_if_the_guest_keeps_yanking_his_arms(project_root, tmp_path):
    cfg, backend, _, show = _project_show(project_root, tmp_path)
    m = cfg.character.show.mimic
    try:
        show.start_auto(0.0)
        show.handle(Event(GUEST_ARRIVED, 1.0), 1.0)
        now = _tick_until(show, State.MIMIC, 1.0, limit=2000.0)
        assert show.line == "What's this? I sense a voodoo curse binds us together."
        start = now
        up = True
        while show.situation != "mimic_mad":          # wave both arms up and down nonstop
            assert now < start + m.duration_s, "never got mad"
            now += 0.25
            up = not up
            show.observe(make_pose(now, left_wrist=(0.35, 0.3 if up else 0.7), right_wrist=(0.65, 0.3 if up else 0.7)), now)
            show.tick(now)
        assert show.state is State.MIMIC and not show._mimicking
        assert now - start >= m.mad_after_s
        assert show.line == "Quit this tomfoolery. This is not a joke."
        now = _tick_until_situation_changes(show, now)
        assert show.situation == "mimic_end"           # then the curse lifts
        now = _tick_until(show, State.WATCHING, now)
    finally:
        show.stop()
        backend.close()


def test_mimic_doesnt_get_mad_if_the_guest_holds_still(project_root, tmp_path):
    cfg, backend, _, show = _project_show(project_root, tmp_path)
    try:
        show.start_auto(0.0)
        show.handle(Event(GUEST_ARRIVED, 1.0), 1.0)
        now = _tick_until(show, State.MIMIC, 1.0, limit=2000.0)
        seen = set()
        while show.state is State.MIMIC:
            now += 0.25
            show.observe(make_pose(now), now)
            show.tick(now)
            seen.add(show.situation)
        assert "mimic_end" in seen and "mimic_mad" not in seen
    finally:
        show.stop()
        backend.close()


def test_both_spells_play_and_only_the_moon_spell_gets_nothing_of_course(project_root, tmp_path):
    _, backend, _, show = _project_show(project_root, tmp_path)
    try:
        chains = []
        for _ in range(2):                              # the rotation plays each spell once
            show.perform("spell", 0.0)
            chain, now = [show.situation], 0.0
            while show.state is State.REACT:
                now += 0.25
                show.tick(now)
                if show.state is State.REACT and show.situation != chain[-1]:
                    chain.append(show.situation)
            chains.append(chain)
        assert sorted(chains) == [["spell_moon", "spell_fail"], ["spell_voodoo"]]
    finally:
        show.stop()
        backend.close()


def test_talk_motion_moves_him_only_while_he_talks(make):
    talk = TalkMotion(nod=0.1, sway=0.3, hands=0.1, arms=("larm", "rarm"), smoothing_s=0.0)
    h = make(talk_motion=talk)
    h.event(GUEST_ARRIVED)
    h.run_until(State.WATCHING)
    h.run(1.0)  # quiet: the stance alone
    assert h.rig._head_pose["tilt"] == 0.0
    assert h.rig._targets["larm"] == 0.0 and h.rig._targets["rarm"] == 0.0

    line = h.show.c.situations["story"].lines[0]
    h.show.clips[line] = Clip(line.text, 10.0, np.full(400, 0.8, np.float32))
    h.show.perform("story", h.t)  # a 10 s line at loudness 0.8; its motion lifts the left arm
    tilts, larms, rarms = [], [], []
    for _ in range(80):  # 4 s, past the 0.3 s fade-in
        h.run(0.05)
        motion = h.show.c.motions["long"]
        tilts.append(h.rig._head_pose["tilt"])
        larms.append(h.rig._targets["larm"] - sample(motion, h.t - h.show._motion_start)["larm"])
        rarms.append(h.rig._targets["rarm"])
    assert max(tilts) - min(tilts) > 0.05 and max(abs(x) for x in tilts) <= 0.3 + 1e-9
    assert 0.0 <= min(larms) and max(larms) <= 0.1 + 1e-9 and max(larms) > 0.02
    assert 0.0 <= min(rarms) and max(rarms) <= 0.1 + 1e-9 and max(rarms) > 0.02
    # The nod: the stance holds the head at 0.3 (plus its sway loop); loudness 0.8 dips it 0.08.
    watching = h.show.c.motions["sway"]
    expected = sample(watching, h.t - h.show._t0)["head"] - 0.1 * 0.8
    assert h.rig._head_pose["head"] == pytest.approx(expected)


def test_talk_motion_leaves_mimicked_arms_alone(make, character):
    talk = TalkMotion(nod=0.1, sway=0.3, hands=0.1, arms=("larm", "rarm"), smoothing_s=0.0)
    h = make(talk_motion=talk, mimic=replace(character.show.mimic, chance=1.0, wait_s=(0.5, 0.5)))
    h.event(GUEST_ARRIVED)
    h.run_until(State.MIMIC)  # mimic_start's line plays while he copies the (absent) guest
    h.run(1.0)
    assert h.show.audio.playing(h.t)
    assert h.rig._targets["larm"] == 0.0 and h.rig._targets["rarm"] == 0.0


def test_talk_motion_config_is_checked(tmp_path, servos, head):
    channels = set(servos) - {head.left_ear, head.right_ear} | {"head", "tilt"}
    path = tmp_path / "t" / "character.yaml"
    path.parent.mkdir()
    ok = CHARACTER.replace("  jaw: {channel: jaw, threshold: 0.1}\n",
                           "  jaw: {channel: jaw, threshold: 0.1}\n"
                           "  talk_motion: {nod: 0.08, sway: 0.15, hands: 0.06, arms: [larm, rarm]}\n")
    path.write_text(ok, encoding="utf-8")
    talk = load_character(path, channels).show.talk_motion
    assert talk == TalkMotion(nod=0.08, sway=0.15, hands=0.06, arms=("larm", "rarm"), smoothing_s=0.2)
    path.write_text(ok.replace("arms: [larm, rarm]", "arms: [jaw]"), encoding="utf-8")
    with pytest.raises(ConfigError, match="follows the audio"):
        load_character(path, channels)
    path.write_text(ok.replace("nod: 0.08", "nod: 2"), encoding="utf-8")
    with pytest.raises(ConfigError, match="nod"):
        load_character(path, channels)



def test_presenting_mode_holds_still_and_silent_until_another_mode(project_root, tmp_path):
    cfg = load_config(project_root)
    backend = MockBackend(tmp_path, recent=100_000)
    rig = Rig(cfg.hardware.servos, backend, min_change_deg=1,
              max_step_deg=cfg.hardware.output.max_speed_dps / cfg.hardware.output.rate_hz,
              head=cfg.hardware.head)
    show = Show(cfg.character, rig, AudioPlayer(sound=False), 0.0, random.Random(1))
    try:
        show.start_demo(0.0)  # something loud and busy is running when he's switched to presenting
        show.tick(1.0)
        show.start_present(1.0)
        assert show.state is State.PRESENT and show.situation == "present"
        rig.tick()
        assert "FX:AMBIENT 5E9FDF" in backend.recent_lines
        heads, tilts, now = [], [], 1.0
        while now < 120.0:  # two minutes: he never moves on, talks or reacts to anyone
            now += 0.05
            for name in (GUEST_ARRIVED, WAVE, TOO_CLOSE, GUEST_LEFT):
                show.handle(Event(name, now), now)
            show.tick(now)
            rig.tick()
            assert show.state is State.PRESENT and show.line is None
            assert not show.audio.playing(now)
            assert rig._targets["jaw"] == 0.0
            assert max(rig._targets["larm"], rig._targets["rarm"]) <= 0.15  # hands stay low
            assert abs(rig._head_pose["tilt"]) <= 0.3 + 1e-9  # only small glances
            heads.append(rig._head_pose["head"])
            tilts.append(rig._head_pose["tilt"])
        assert 0.85 <= min(heads) and max(heads) <= 1.0  # head up throughout
        assert max(heads) - min(heads) > 0.05 and max(tilts) > 0.2 and min(tilts) < -0.2  # but not frozen
        show.reset(now)
        assert show.state is State.IDLE
    finally:
        show.stop()
        backend.close()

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
  - a reaction with `remember_s` that can't play yet is remembered and plays
    as soon as the current line ends, then the show carries on where it was
    going. Only one is remembered: the same gesture again just refreshes it,
    and a different one replaces it. It's forgotten after remember_s, and when
    a guest arrives or leaves. Nothing is remembered during MIMIC or a REACT.

MIMIC (optional, `show.mimic`): as an extra, or on some visits (`chance`) after
`wait_s` of WATCHING, Ulric copies the guest's arms for up to `duration_s`,
ending early once their arms have been still for `still_s`. Optional start
and end situations play a line as it begins and ends. With `mad`, a guest who
keeps their arms moving nonstop for `mad_busy_s` (at least `mad_after_s` in)
gets that situation instead, which ends it. Waves are ignored
during it; reactions may interrupt it if their `interrupts:` list "mimic".
  - dialogue lines never overlap; ambience and one-shot sounds can layer beneath them

The automatic show (start_auto) runs those visits unattended: Ulric waits in
SLEEP (the `show.auto_sleep` situation) instead of IDLE, a guest arriving
starts NOTICE, and after the FAREWELL he goes back to SLEEP.

PRESENT (start_present, `show.present`) is for leaving Ulric at the front of
a room during a talk: he holds that situation silently, ignoring guests, until
another mode is chosen.

The blank-Enter demo ends in SLEEP. A guest wave triggers UlricHello.wav and then
persistent arm mimic; guest-left returns him to sleep.

Each situation plays a line, an optional motion and optional lights together,
and ends when both the line and the motion have finished. All content lives
in content/<theme>/character.yaml; nothing here is Ulric-specific.
"""

from __future__ import annotations

import logging
import math
import random
from enum import Enum
from typing import Any

from puppet.config import HEAD_CHANNEL, TILT_CHANNEL, CharacterConfig, JawCue, Line, SoundCue, Stance, TalkMotion
from puppet.events import GUEST_ARRIVED, GUEST_LEFT, WAVE, Event
from puppet.output.rig import Rig
from puppet.show.audio import AudioPlayer, Clip, MicrophoneInput, load_clip
from puppet.show.mimic import MimicTracker
from puppet.show.motion import sample
from puppet.vision.pose import PoseFrame

log = logging.getLogger(__name__)

# A cycling stance light (led: [...] in character.yaml) changes color this
# often. Each change is a serial line, and the firmware discards lines that
# arrive while it redraws the strip, so it isn't every tick.
LED_CYCLE_STEP_S = 0.1
LED_GLOW_S = 0.3  # the stance light fades from quiet to talking brightness (and back) over this long


def scale_color(color: str, brightness: float) -> str:
    """RRGGBB with each channel multiplied by brightness (0.0-1.0)."""
    return "".join(f"{round(int(color[k:k + 2], 16) * brightness):02X}" for k in (0, 2, 4))


def cycle_color(colors: tuple[str, ...], period_s: float, t: float) -> str:
    """The color (RRGGBB) t seconds into a loop that blends evenly through colors and back to the first."""
    t = int(t / LED_CYCLE_STEP_S + 1e-6) * LED_CYCLE_STEP_S  # the epsilon stops 0.5 / 0.1 landing on 4.999...
    phase = (t % period_s) / period_s * len(colors)
    i = int(phase) % len(colors)
    frac = phase - int(phase)
    a, b = colors[i], colors[(i + 1) % len(colors)]
    return "".join(
        f"{round(int(a[k:k + 2], 16) + frac * (int(b[k:k + 2], 16) - int(a[k:k + 2], 16))):02X}" for k in (0, 2, 4)
    )


class State(Enum):
    IDLE = "idle"
    NOTICE = "notice"
    SAFETY = "safety"
    WATCHING = "watching"
    REACT = "react"
    STORY = "story"
    SPELL = "spell"
    TIP = "tip"
    MIMIC = "mimic"
    SLEEP = "sleep"
    FAREWELL = "farewell"
    PRESENT = "present"


# What each state does once its situation (and any `then` chain) finishes.
AFTER = {
    State.NOTICE: State.SAFETY,
    State.SAFETY: State.WATCHING,
    State.REACT: State.WATCHING,
    State.STORY: State.WATCHING,
    State.SPELL: State.WATCHING,
    State.TIP: State.WATCHING,
    State.MIMIC: State.WATCHING,
    State.FAREWELL: State.IDLE,
}

# After a reaction, wait at least this long before an extra that came due during it.
AFTER_REACT_PAUSE_S = 3.0

# States in which a gesture that can't be answered yet is remembered (see `remember_s`).
REMEMBER_IN = (State.NOTICE, State.SAFETY, State.TIP, State.STORY, State.SPELL)


class Show:
    def __init__(self, character: CharacterConfig, rig: Rig, audio: AudioPlayer, now: float,
                 rng: random.Random | None = None, microphone: MicrophoneInput | None = None):
        self.c = character
        self.cfg = character.show
        self.rig = rig
        self.audio = audio
        self.microphone = microphone
        self.rng = rng or random.Random()
        self.clips: dict[Line, Clip] = {
            line: load_clip(line) for sit in character.situations.values() for line in sit.lines
        }
        self._bags: dict[str, list[Line]] = {}
        self._last_line: dict[str, Line] = {}
        self._t0 = now  # phase origin for looping motions
        self._led_override = False  # the current situation set its own led / fx, so leave the strip alone
        self._stance_fx_key = None
        self._glow = 0.0            # stance light, 0.0 = quiet brightness to 1.0 = talking brightness
        self._last_drive = now
        self._talk_level = 0.0      # his loudness, smoothed, for the talk_motion nod

        self.state = State.IDLE
        self.situation: str | None = None  # playing now
        self.line: str | None = None       # text of the line playing now
        self._motion_start = 0.0
        self._jaw_open_until = 0.0
        self._jaw_cue_index = 0
        self._next_extra = 0.0
        self._last_extra: str | None = None  # not repeated back to back when there's a choice
        self.mimic = MimicTracker(self.cfg.mimic) if self.cfg.mimic else None
        self._mimic_ready = False   # this visit will mimic, and hasn't yet
        self._mimic_due = 0.0
        self._mimicking = False     # copying the guest's arms right now
        self._mimic_start = 0.0
        self._demo_session_active = False
        self._demo_interaction_active = False
        self._single_demo_part = False
        self._auto = False  # the automatic show: sleep between guests instead of idling
        self._pending: tuple[str, float] | None = None  # (gesture, when) waiting for the current line to end
        self._resume: State | None = None  # where a remembered reaction hands back to
        self._sleep_interaction_ready_at = 0.0
        self._wake_to_mimic = False
        self._enter(State.IDLE, now)

    # ------------------------------------------------------------ inputs

    def handle(self, event: Event, now: float) -> None:
        name = event.name
        if self.state is State.PRESENT:
            return
        if self._demo_session_active:
            if (name == GUEST_LEFT and self._demo_interaction_active
                    and self.state not in (State.SLEEP, State.FAREWELL)):
                self._enter(State.FAREWELL, now)
            elif (name == WAVE and self.state is State.SLEEP and self._demo_interaction_active
                  and now >= self._sleep_interaction_ready_at):
                self._wake_to_mimic = True
                self._enter(State.REACT, now, "demo_wave_back")
            return
        if name == GUEST_LEFT:
            if self.state not in (State.IDLE, State.SLEEP, State.FAREWELL):
                self._enter(State.FAREWELL, now)
        elif name == GUEST_ARRIVED:
            if self.state in (State.IDLE, State.SLEEP, State.FAREWELL):
                self._enter(State.NOTICE, now)
        elif name in self.cfg.reacts:
            react = self.cfg.reacts[name]
            if self.state is State.WATCHING or self.state.value in react.interrupts:
                self._pending = None
                self._enter(State.REACT, now, react.situation)
            elif react.remember_s > 0 and self.state in REMEMBER_IN:
                self._pending = (name, now)  # one slot: a repeat refreshes it, another gesture replaces it
                log.debug("remembering %s until the line ends", name)
            else:
                log.debug("ignoring %s during %s", name, self.state.value)

    def observe(self, pose: PoseFrame | None, now: float) -> None:
        """The primary guest's pose, once per vision frame (used by mimic mode)."""
        if self._mimicking and self.mimic is not None:
            self.mimic.observe(pose, now)

    def tick(self, now: float) -> None:
        """Once per main-loop tick: move the state machine on if it's time, then drive the rig."""
        # At most one of these happens per tick, checked in this order:
        if (self.situation is not None and self.state not in (State.SLEEP, State.PRESENT)
                and self._situation_done(now)):
            # The current beat finished: play the next one in its `then:` chain,
            # or move on to the state that follows this one.
            then = self.c.situations[self.situation].then
            if self._single_demo_part:
                self._single_demo_part = False
                self._enter(State.IDLE, now)
            elif then is not None:
                if then == "demo_sleep_transition" and self._demo_session_active:
                    self._demo_interaction_active = True
                    self._enter(State.SLEEP, now, then)
                else:
                    self._play(then, now)
            elif self._wake_to_mimic:
                self._wake_to_mimic = False
                self._enter(State.MIMIC, now)
            elif self._mimicking:
                self.situation = self.line = None  # the start line is done; keep mimicking
            elif self._demo_session_active:
                self._demo_interaction_active = True
                self._enter(State.SLEEP, now)
            elif self._auto and self.state is State.FAREWELL:
                self._enter(State.SLEEP, now, self.cfg.auto_sleep)
            else:
                nxt = self._resume if self.state is State.REACT and self._resume else AFTER[self.state]
                react = self._take_pending(now) if nxt in (State.SAFETY, State.WATCHING) else None
                if react is not None:
                    self._enter(State.REACT, now, react.situation)
                    self._resume = nxt  # after it, carry on to where the show was going
                else:
                    self._enter(nxt, now)
        elif self._mimicking and not self._demo_session_active and self.situation is None and self._mimic_mad(now):
            # The guest won't stop yanking his arms around: he gets mad, which ends it.
            self._mimicking = False
            self._play(self.cfg.mimic.mad, now)
        elif self._mimicking and not self._demo_session_active and self.situation is None and self._mimic_over(now):
            # Mimic ran out of time or the guest stood still: say the end line, if any.
            self._mimicking = False
            end = self.cfg.mimic.end
            if end is not None:
                self._play(end, now)
            else:
                self._enter(State.WATCHING, now)
        elif self.state is State.WATCHING and self._mimic_ready and now >= self._mimic_due:
            self._enter(State.MIMIC, now)  # this visit's mimic is due
        elif self.state is State.WATCHING and self.cfg.extras and now >= self._next_extra:
            # Time for an extra (story, spell or tip), never the same one twice in a row.
            choices = [x for x in self.cfg.extras if x != self._last_extra] or list(self.cfg.extras)
            self._last_extra = self.rng.choice(choices)
            self._enter(State(self._last_extra), now)
        self._run_fx_cues(now)
        self._run_jaw_cues(now)
        self._run_sound_cues(now)
        self._drive(now)

    def stop(self) -> None:
        """Shutdown: stop every audio track and release the output device."""
        if self.microphone is not None:
            self.microphone.close()
        self.audio.close()

    # ------------------------------------------------------------ manual control (tools/puppeteer.py)

    def perform(self, situation: str, now: float) -> None:
        """Play one situation straight away, cutting off whatever is happening.

        It plays the way a reaction does, so Ulric waits in WATCHING afterwards.
        """
        if situation not in self.c.situations:
            raise KeyError(f"no situation called {situation!r}")
        self._enter(State.REACT, now, situation)
        self._resume = None

    def start_auto(self, now: float) -> None:
        """Start the automatic show: sleep until a guest arrives, run a visit, sleep again."""
        if self.cfg.auto_sleep is None:
            raise ValueError("character.yaml has no show.auto_sleep, so there's no automatic show")
        self._demo_session_active = False
        self._demo_interaction_active = False
        self._single_demo_part = False
        self._wake_to_mimic = False
        self._auto = True
        self._enter(State.SLEEP, now, self.cfg.auto_sleep)

    def start_present(self, now: float) -> None:
        """Presenting mode: hold show.present, silent and still with the lights on, until another mode starts."""
        if self.cfg.present is None:
            raise ValueError("character.yaml has no show.present, so there's no presenting mode")
        self._auto = False
        self._demo_session_active = False
        self._demo_interaction_active = False
        self._single_demo_part = False
        self._wake_to_mimic = False
        self._enter(State.PRESENT, now, self.cfg.present)

    def start_demo(self, now: float) -> None:
        """Start the full demo routine and its sleep-to-wave interaction loop."""
        if self._demo_session_active and not self._demo_interaction_active:
            log.info("demo sequence is already running")
            return
        self._auto = False
        self._demo_session_active = True
        self._demo_interaction_active = False
        self._single_demo_part = False
        self._wake_to_mimic = False
        self.perform("demo_intro", now)

    def start_demo_part(self, situation: str, now: float) -> None:
        """Play only one of the demo's three dialogue scenes, then return to idle."""
        if situation not in ("demo_greeting", "demo_backstory", "demo_ride_safety"):
            raise ValueError(f"{situation!r} is not a standalone demo scene")
        self._auto = False
        self._demo_session_active = False
        self._demo_interaction_active = False
        self._single_demo_part = True
        self._wake_to_mimic = False
        self.perform(situation, now)

    def start_interaction(self, now: float) -> None:
        """Start the sleep/wave/mimic interaction without playing the demo scenes."""
        self._auto = False
        self._demo_session_active = True
        self._demo_interaction_active = True
        self._single_demo_part = False
        self._wake_to_mimic = False
        self._enter(State.SLEEP, now, "demo_sleep")

    def reset(self, now: float) -> None:
        """Go straight back to IDLE (no farewell), cutting off whatever is happening."""
        self._auto = False
        self._demo_session_active = False
        self._demo_interaction_active = False
        self._single_demo_part = False
        self._wake_to_mimic = False
        self._enter(State.IDLE, now)

    # ------------------------------------------------------------ internals

    @property
    def stance(self) -> Stance:
        return self.cfg.idle if self.state is State.IDLE else self.cfg.watching

    def _enter(self, state: State, now: float, situation: str | None = None) -> None:
        if state is not self.state:
            log.info("show: %s -> %s", self.state.value, state.value)
        previous = self.state
        self._resume = None
        if state in (State.IDLE, State.SLEEP, State.NOTICE, State.FAREWELL, State.PRESENT):
            self._pending = None  # a gesture from the last guest doesn't carry over
        if state in (State.IDLE, State.PRESENT):
            self.audio.stop_all()
        if state is State.IDLE:
            if self.cfg.idle.ambience is not None:
                ambience = self.cfg.idle.ambience
                self.audio.play_ambience(ambience.path, ambience.volume)
        else:
            self.audio.stop_transients()
            if previous is State.IDLE:
                next_situation = situation or state.value
                if next_situation not in self.c.situations or self.c.situations[next_situation].ambience is None:
                    self.audio.stop_ambience()
        if self.microphone is not None:
            if state is State.MIMIC and self._demo_session_active:
                self.microphone.start()
            else:
                self.microphone.stop()
        self.state = state
        self.situation = self.line = None
        self._jaw_open_until = 0.0
        self._mimicking = False
        self._led_override = False  # back to the stance light (sent by _drive; that also ends any effect)
        if state is State.IDLE:
            self._mimic_ready = False
        elif state is State.FAREWELL:
            self._wake_to_mimic = False
        elif state is State.NOTICE and self.mimic is not None:
            self._mimic_ready = self.rng.random() < self.cfg.mimic.chance  # decided once per visit

        if state in (State.IDLE, State.WATCHING):
            if state is State.WATCHING:
                if previous is State.REACT:  # keep the countdowns that were running
                    self._next_extra = max(self._next_extra, now + AFTER_REACT_PAUSE_S)
                    self._mimic_due = max(self._mimic_due, now + AFTER_REACT_PAUSE_S)
                else:
                    lo, hi = self.cfg.extra_gap_s
                    self._next_extra = now + self.rng.uniform(lo, hi)
                    if self._mimic_ready:
                        lo, hi = self.cfg.mimic.wait_s
                        self._mimic_due = now + self.rng.uniform(lo, hi)
        elif state is State.MIMIC:
            self._mimic_ready = False  # once per visit
            self._mimicking = True
            self._mimic_start = now
            if self.mimic is not None:
                self.mimic.reset(now)
                if self.cfg.mimic.start is not None and not self._demo_session_active:
                    self._play(self.cfg.mimic.start, now)
            else:
                log.warning("mimic started without pose tracking; arms will stay at rest")
        elif state is State.SLEEP:
            self._wake_to_mimic = False
            delay = self.c.situations[situation].interaction_delay_s if situation is not None else None
            self._sleep_interaction_ready_at = now + (delay or 0.0)
            self._play(situation or "demo_sleep", now)
        else:
            self._play(situation or state.value, now)

    def _play(self, name: str, now: float) -> None:
        sit = self.c.situations[name]
        if sit.one_of:
            # A chooser: pick one of its situations. Choosers listing the same
            # situations share a rotation, so `safety` and `tip` don't repeat each other.
            name = self._pick(sit.one_of, sit.one_of)
            sit = self.c.situations[name]
        line = self._pick(name, sit.lines) if sit.lines else None
        self.situation, self.line = name, line.text if line is not None else None
        if line is not None:
            self.audio.play(self.clips[line], now, line.volume)
        else:
            self.audio.stop()
        if sit.ambience is not None:
            self.audio.play_ambience(sit.ambience.path, sit.ambience.volume)
        for sound in sit.sound:
            self.audio.play_effect(sound.path, sound.volume)
        if sit.sound_loop is not None:
            self.audio.play_looping_effect(
                sit.sound_loop.sound.path, sit.sound_loop.sound.volume, sit.sound_loop.gap_s,
            )
        self._motion_start = now
        self._fx_cue_index = 0
        self._jaw_cue_index = 0
        self._sound_cue_index = 0
        self._jaw_open_until = now + sit.jaw_open_s if sit.jaw_open_s is not None else 0.0
        self._led_override = sit.led is not None or sit.fx is not None
        if sit.led is not None:
            self.rig.set_led(sit.led)
        if sit.fx is not None:
            self.rig.fx(sit.fx.name, sit.fx.color)
        log.info("play [%s]%s", name, f" {line.text}" if line is not None else "")

    def _run_fx_cues(self, now: float) -> None:
        if self.situation is None:
            return
        cues = self.c.situations[self.situation].fx_cues
        elapsed = now - self._motion_start
        while self._fx_cue_index < len(cues) and elapsed >= cues[self._fx_cue_index].at_s:
            cue = cues[self._fx_cue_index]
            self.rig.fx(cue.fx.name, cue.fx.color)
            self._led_override = True
            self._stance_fx_key = None
            self._fx_cue_index += 1

    def _run_jaw_cues(self, now: float) -> None:
        if self.situation is None:
            return
        cues = self.c.situations[self.situation].jaw_cues
        elapsed = now - self._motion_start
        while self._jaw_cue_index < len(cues) and elapsed >= cues[self._jaw_cue_index].at_s:
            cue: JawCue = cues[self._jaw_cue_index]
            self._jaw_open_until = max(self._jaw_open_until, self._motion_start + cue.at_s + cue.duration_s)
            self._jaw_cue_index += 1

    def _run_sound_cues(self, now: float) -> None:
        if self.situation is None:
            return
        cues = self.c.situations[self.situation].sound_cues
        elapsed = now - self._motion_start
        while self._sound_cue_index < len(cues) and elapsed >= cues[self._sound_cue_index].at_s:
            cue: SoundCue = cues[self._sound_cue_index]
            self.audio.play_effect(cue.sound.path, cue.sound.volume)
            self._sound_cue_index += 1

    def _pick(self, name, lines: tuple) -> Any:
        """Random item, no repeats until every one has been used, never the same twice in a row."""
        bag = self._bags.get(name)
        if not bag:
            bag = self._bags[name] = list(lines)
            self.rng.shuffle(bag)
            if len(bag) > 1 and bag[-1] == self._last_line.get(name):
                bag[0], bag[-1] = bag[-1], bag[0]
        line = self._last_line[name] = bag.pop()
        return line

    def _take_pending(self, now: float):
        """The remembered reaction, if it's still fresh; clears the slot either way."""
        pending, self._pending = self._pending, None
        if pending is None:
            return None
        name, at = pending
        react = self.cfg.reacts[name]
        return react if now - at <= react.remember_s else None

    def _mimic_mad(self, now: float) -> bool:
        m = self.cfg.mimic
        return (m.mad is not None and now - self._mimic_start >= m.mad_after_s
                and self.mimic.busy_for(now) >= m.mad_busy_s)

    def _mimic_over(self, now: float) -> bool:
        m = self.cfg.mimic
        return now - self._mimic_start >= m.duration_s or self.mimic.still_for(now) >= m.still_s

    def _situation_done(self, now: float) -> bool:
        if self.audio.playing(now):
            return False
        sit = self.c.situations[self.situation]
        motion_done = sit.motion is None or now - self._motion_start >= self.c.motions[sit.motion].duration
        duration_done = sit.duration_s is None or now - self._motion_start >= sit.duration_s
        jaw_done = sit.jaw_open_s is None or now - self._motion_start >= sit.jaw_open_s
        jaw_cues_done = not sit.jaw_cues or now - self._motion_start >= max(
            cue.at_s + cue.duration_s for cue in sit.jaw_cues
        )
        return motion_done and duration_done and jaw_done and jaw_cues_done

    def _drive(self, now: float) -> None:
        """Set every rig channel: stance pose, then its loop, then the situation's motion; jaw from audio.

        Also sets the stance light (blending a led: [...] cycle), brighter while
        a line plays, unless the situation set its own led or fx.
        """
        stance = self.stance
        targets = dict.fromkeys(self.rig.channels, 0.0)
        targets.update(stance.pose)
        if stance.loop is not None:
            targets.update(sample(self.c.motions[stance.loop], now - self._t0))
        motion = self.c.situations[self.situation].motion if self.situation else None
        if motion is not None:
            targets.update(sample(self.c.motions[motion], now - self._motion_start))
        if self._mimicking and self.mimic is not None:
            targets.update(self.mimic.targets)
        if self._mimicking and self._demo_session_active:
            targets.update(sample(self.c.motions["demo_mimic"], now - self._mimic_start))
        dt, self._last_drive = max(0.0, now - self._last_drive), now
        talking = 1.0 if self.audio.playing(now) else 0.0
        step = dt / LED_GLOW_S
        self._glow = min(talking, self._glow + step) if talking > self._glow else max(talking, self._glow - step)
        if self.cfg.talk_motion is not None:
            self._add_talk_motion(targets, self.cfg.talk_motion, now, dt)
        level = self.audio.level(now)
        if self._mimicking and not self.audio.playing(now) and self.microphone is not None:
            level = self.microphone.level
        if self.situation is not None and self.c.situations[self.situation].sound_loop is not None:
            level = self.audio.loop_level()
        if now < self._jaw_open_until:
            targets[self.cfg.jaw_channel] = 1.0
        else:
            targets[self.cfg.jaw_channel] = level if level >= self.cfg.jaw_threshold else 0.0
        if self._led_override:
            self._stance_fx_key = None
        elif stance.fx is not None:
            key = (self.state, stance.fx)
            if key != self._stance_fx_key:
                self.rig.fx(stance.fx.name, stance.fx.color)
                self._stance_fx_key = key
        else:
            self._stance_fx_key = None
            color = cycle_color(stance.led_cycle, stance.led_cycle_s, now - self._t0) if stance.led_cycle else stance.led
            quiet = self.cfg.led_quiet
            # Rounded so a fade is a handful of serial lines, not one every tick.
            self.rig.set_led(scale_color(color, round((quiet + (1 - quiet) * self._glow) * 20) / 20))
        for ch, pos in targets.items():
            self.rig.set(ch, pos)

    def _add_talk_motion(self, targets: dict[str, float], talk: TalkMotion, now: float, dt: float) -> None:
        """While a line plays, layer a small nod, sway and hand drift over whatever the motion says.

        The nod follows his (smoothed) loudness, so his head dips on the words
        he leans on. The sway and hand drift are slow sine waves at unrelated
        speeds, so they don't visibly repeat. All of it fades in and out with
        the line (the same fade as the stance light). The rig clamps the result
        to each channel's range. Arms are left alone while he copies a guest.
        """
        level = self.audio.level(now) if self.audio.playing(now) else 0.0
        k = 1.0 if talk.smoothing_s <= 0 else min(1.0, dt / talk.smoothing_s)
        self._talk_level += (level - self._talk_level) * k
        g = self._glow
        if g <= 0.0:
            return
        t = now - self._t0
        targets[HEAD_CHANNEL] -= g * talk.nod * self._talk_level
        wave = (math.sin(2 * math.pi * 0.11 * t) + 0.6 * math.sin(2 * math.pi * 0.27 * t + 1.3)) / 1.6
        targets[TILT_CHANNEL] += g * talk.sway * wave
        if not self._mimicking:
            for i, ch in enumerate(talk.arms):
                phase = 2 * math.pi * (0.17 + 0.06 * i) * t + 2.1 * i
                targets[ch] += g * talk.hands * (0.5 - 0.5 * math.cos(phase))

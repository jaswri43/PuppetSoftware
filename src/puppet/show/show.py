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

MIMIC (optional, `show.mimic`): on some visits (`chance`), after `wait_s` of
WATCHING, Ulric copies the guest's arms for up to `duration_s`, ending early
once their arms have been still for `still_s`. Once per visit. Optional start
and end situations play a line as it begins and ends. Waves are ignored
during it; reactions may interrupt it if their `interrupts:` list "mimic".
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
    FAREWELL = "farewell"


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
        self._led_override = False  # the current situation set its own led / fx, so leave the strip alone
        self._glow = 0.0            # stance light, 0.0 = quiet brightness to 1.0 = talking brightness
        self._last_drive = now

        self.state = State.IDLE
        self.situation: str | None = None  # playing now
        self.line: str | None = None       # text of the line playing now
        self._motion_start = 0.0
        self._next_extra = 0.0
        self._last_extra: str | None = None  # not repeated back to back when there's a choice
        self.mimic = MimicTracker(self.cfg.mimic) if self.cfg.mimic else None
        self._mimic_ready = False   # this visit will mimic, and hasn't yet
        self._mimic_due = 0.0
        self._mimicking = False     # copying the guest's arms right now
        self._mimic_start = 0.0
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

    def observe(self, pose: PoseFrame | None, now: float) -> None:
        """The primary guest's pose, once per vision frame (used by mimic mode)."""
        if self._mimicking:
            self.mimic.observe(pose, now)

    def tick(self, now: float) -> None:
        """Once per main-loop tick: move the state machine on if it's time, then drive the rig."""
        # At most one of these happens per tick, checked in this order:
        if self.situation is not None and self._situation_done(now):
            # The current beat finished: play the next one in its `then:` chain,
            # or move on to the state that follows this one.
            then = self.c.situations[self.situation].then
            if then is not None:
                self._play(then, now)
            elif self._mimicking:
                self.situation = self.line = None  # the start line is done; keep mimicking
            else:
                self._enter(AFTER[self.state], now)
        elif self._mimicking and self.situation is None and self._mimic_over(now):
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
        self._drive(now)

    def stop(self) -> None:
        """Shutdown: silence the current line."""
        self.audio.stop()

    # ------------------------------------------------------------ manual control (tools/puppeteer.py)

    def perform(self, situation: str, now: float) -> None:
        """Play one situation straight away, cutting off whatever is happening.

        It plays the way a reaction does, so Ulric waits in WATCHING afterwards.
        """
        if situation not in self.c.situations:
            raise KeyError(f"no situation called {situation!r}")
        self._enter(State.REACT, now, situation)

    def reset(self, now: float) -> None:
        """Go straight back to IDLE (no farewell), cutting off whatever is happening."""
        self._enter(State.IDLE, now)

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
        self._mimicking = False
        self._led_override = False  # back to the stance light (sent by _drive; that also ends any effect)
        if state is State.IDLE:
            self._mimic_ready = False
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
            self.mimic.reset(now)
            if self.cfg.mimic.start is not None:
                self._play(self.cfg.mimic.start, now)
        else:
            self._play(situation or state.value, now)

    def _play(self, name: str, now: float) -> None:
        sit = self.c.situations[name]
        line = self._pick(name, sit.lines)
        self.situation, self.line = name, line.text
        self.audio.play(self.clips[line], now)
        self._motion_start = now
        self._led_override = sit.led is not None or sit.fx is not None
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

    def _mimic_over(self, now: float) -> bool:
        m = self.cfg.mimic
        return now - self._mimic_start >= m.duration_s or self.mimic.still_for(now) >= m.still_s

    def _situation_done(self, now: float) -> bool:
        if self.audio.playing(now):
            return False
        motion = self.c.situations[self.situation].motion
        return motion is None or now - self._motion_start >= self.c.motions[motion].duration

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
        if self._mimicking:
            targets.update(self.mimic.targets)
        level = self.audio.level(now)
        targets[self.cfg.jaw_channel] = level if level >= self.cfg.jaw_threshold else 0.0
        dt, self._last_drive = max(0.0, now - self._last_drive), now
        talking = 1.0 if self.audio.playing(now) else 0.0
        step = dt / LED_GLOW_S
        self._glow = min(talking, self._glow + step) if talking > self._glow else max(talking, self._glow - step)
        if not self._led_override:
            color = cycle_color(stance.led_cycle, stance.led_cycle_s, now - self._t0) if stance.led_cycle else stance.led
            quiet = self.cfg.led_quiet
            # Rounded so a fade is a handful of serial lines, not one every tick.
            self.rig.set_led(scale_color(color, round((quiet + (1 - quiet) * self._glow) * 20) / 20))
        for ch, pos in targets.items():
            self.rig.set(ch, pos)

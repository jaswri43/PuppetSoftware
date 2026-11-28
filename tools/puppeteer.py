"""Puppeteer: make Ulric do things from the keyboard, without the camera.

    python tools/puppeteer.py                                 # mock: no Arduino needed
    python tools/puppeteer.py --backend serial                # on the real rig
    python tools/puppeteer.py --backend serial --port COM3

Press Enter on a blank line to start the demo routine, or type a number or a
name from the menu. There are three kinds:

  guest events  arrive, leave, wave, ... These go through the show's normal
                rules, as if the camera had seen them, so you can walk through
                a whole visit. Like the real show, Ulric ignores some of them
                at some moments (e.g. a wave during the safety talk).
  situations    one beat (line, motion and lights), played straight away,
                whatever he's doing. Afterwards he waits in the watching pose.
  motions       just the movement, played once over whatever he's doing,
                with no line. Handy for tuning motions in character.yaml.

Also: idle (straight back to sleep, no farewell), menu, quit.

The random extras (story, spell, tip) are off unless you pass --extras, so
only what you ask for happens. Mimic mode needs the camera, so it's off.
Servos go to rest and the lights go off on exit (including Ctrl+C).
"""

from __future__ import annotations

import argparse
import logging
import os
import queue
import sys
import threading
import time
from dataclasses import dataclass, replace

from puppet.config import Config, ConfigError, load_config
from puppet.events import GUEST_ARRIVED, GUEST_LEFT, Event
from puppet.output.backends import make_backend
from puppet.output.rig import Rig
from puppet.show.audio import AudioPlayer
from puppet.show.motion import sample
from puppet.show.show import Show

log = logging.getLogger("puppeteer")


@dataclass(frozen=True)
class Action:
    kind: str   # "event", "situation" or "motion"
    name: str   # the event name, or its name in character.yaml
    label: str  # what the menu shows and what you can type


def build_menu(cfg: Config) -> list[Action]:
    """Everything Ulric can be asked to do, in menu order (numbered from 1)."""
    c = cfg.character
    events = [Action("event", GUEST_ARRIVED, "arrive"), Action("event", GUEST_LEFT, "leave")]
    events += [Action("event", name, name) for name in c.show.reacts]  # the gestures he reacts to
    situations = [Action("situation", name, name) for name in c.situations]
    motions = [Action("motion", name, name) for name in c.motions]
    return events + situations + motions


def print_menu(menu: list[Action]) -> None:
    headings = {
        "event": "Guest events (the show decides what to do, as if the camera saw it)",
        "situation": "Situations (line + motion + lights, straight away)",
        "motion": "Motions only (no line)",
    }
    for kind, heading in headings.items():
        print(f"\n{heading}:")
        items = [f"{i:>3} {a.label:<14}" for i, a in enumerate(menu, 1) if a.kind == kind]
        for row in range(0, len(items), 4):
            print("".join(items[row:row + 4]))
    print("\nAlso: blank Enter starts the demo, idle (back to sleep), menu, quit. "
          "A name in two lists means the first one; "
          "use the number for the other.\n")


def find(text: str, menu: list[Action]) -> Action | None:
    """The menu entry for a typed number or name."""
    if text.isdigit():
        i = int(text)
        return menu[i - 1] if 1 <= i <= len(menu) else None
    return next((a for a in menu if a.label == text), None)


def why_ignored(action: Action) -> str:
    """Why the show didn't respond to a guest event (the rules are in show/show.py)."""
    if action.name == GUEST_ARRIVED:
        return "he already has a guest (type leave or idle first)"
    if action.name == GUEST_LEFT:
        return "there's no guest to say goodbye to"
    return ("he only reacts while watching, or during a beat listed in its interrupts: "
            "(type arrive and wait for the safety talk to finish)")


def read_commands(commands: queue.Queue[str | None]) -> None:
    """Background input: q exits immediately on Windows; other menu choices end with Enter."""
    if os.name == "nt" and sys.stdin.isatty():
        import msvcrt

        buffer: list[str] = []
        while True:
            key = msvcrt.getwch()
            if key == "\x03":
                commands.put(None)
                return
            if key in ("\x00", "\xe0"):
                continue
            if key in ("\r", "\n"):
                print()
                commands.put("".join(buffer).strip().lower())
                buffer.clear()
            elif key == "\b":
                if buffer:
                    buffer.pop()
                    print("\b \b", end="", flush=True)
            elif not buffer and key.lower() == "q":
                print("q")
                commands.put("q")
            elif key.isprintable():
                buffer.append(key.lower())
                print(key, end="", flush=True)
        return

    try:
        while True:
            commands.put(input().strip().lower())
    except (EOFError, KeyboardInterrupt):
        commands.put(None)


def run(cfg: Config, sound: bool) -> None:
    out = cfg.hardware.output
    backend = make_backend(cfg)
    rig = Rig(cfg.hardware.servos, backend, out.min_change_deg, max_step_deg=out.max_speed_dps / out.rate_hz,
              head=cfg.hardware.head)
    show = Show(cfg.character, rig, AudioPlayer(sound), time.monotonic())
    menu = build_menu(cfg)
    print_menu(menu)

    commands: queue.Queue[str | None] = queue.Queue()
    threading.Thread(target=read_commands, args=(commands,), daemon=True).start()
    preview: tuple[str, float] | None = None  # (motion, start time) while a motion-only preview plays
    next_resend = time.monotonic() + out.resend_s
    try:
        while True:
            now = time.monotonic()

            # 1. Whatever was typed since the last tick.
            while not commands.empty():
                text = commands.get_nowait()
                if text is None or text in ("q", "quit", "exit"):
                    return
                if text == "":
                    preview = None
                    show.start_demo(now)
                    continue
                if text in ("menu", "help", "?"):
                    print_menu(menu)
                    continue
                if text == "idle":
                    preview = None
                    show.reset(now)
                    continue
                action = find(text, menu)
                if action is None:
                    print(f"  no {text!r} in the menu (type menu to see it again)")
                elif action.kind == "event":
                    before = (show.state, show.situation)
                    show.handle(Event(action.name, now), now)
                    if (show.state, show.situation) == before:
                        print(f"  ignored while {show.state.value}: {why_ignored(action)}")
                elif action.kind == "situation":
                    show.perform(action.name, now)
                else:
                    preview = (action.name, now)
                    log.info("motion %s (%.1f s)", action.name, cfg.character.motions[action.name].duration)

            # 2. The show sets every channel; a motion preview then overrides the channels it moves.
            show.tick(now)
            if preview is not None:
                motion = cfg.character.motions[preview[0]]
                t = now - preview[1]
                if t < motion.duration:
                    for channel, pos in sample(motion, t).items():
                        rig.set(channel, pos)
                else:
                    preview = None

            # 3. Send what changed (same as the main app's loop).
            if now >= next_resend and cfg.app.backend == "serial":
                rig.resend_all()
                next_resend = now + out.resend_s
            rig.tick()
            backend.tick(now)
            backend.read_lines()
            time.sleep(1.0 / out.rate_hz)
    finally:
        show.stop()
        try:
            rig.park()
        except Exception:  # e.g. the USB cable was pulled; still close the port
            log.exception("could not send servos to rest")
        backend.close()


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--backend", choices=("mock", "serial"), help="default: config/app.yaml")
    p.add_argument("--port", help="serial port, e.g. COM3 (default: config/hardware.yaml, usually auto)")
    p.add_argument("--no-audio", action="store_true", help="don't play voice lines (timing and jaw still run)")
    p.add_argument("--extras", action="store_true", help="let Ulric start random extras while watching")
    args = p.parse_args()

    # Show what Ulric does (state changes, lines, errors) but not every servo
    # command; those still go to the log file in logs/.
    console = logging.StreamHandler(sys.stdout)  # same stream as the menu, so they stay in order
    console.addFilter(lambda r: r.name != "puppet.serial" or r.levelno >= logging.WARNING)
    logging.basicConfig(level=logging.INFO, format="%(message)s", handlers=[console])

    try:
        cfg = load_config()
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    show_cfg = replace(cfg.character.show, mimic=None, extras=cfg.character.show.extras if args.extras else ())
    cfg = replace(cfg, character=replace(cfg.character, show=show_cfg))
    if args.backend is not None:
        cfg = replace(cfg, app=replace(cfg.app, backend=args.backend))
    if args.port is not None:
        cfg = replace(cfg, hardware=replace(cfg.hardware, serial=replace(cfg.hardware.serial, port=args.port)))

    try:
        run(cfg, sound=not args.no_audio)
    except KeyboardInterrupt:
        pass
    except (RuntimeError, OSError) as e:  # e.g. no Arduino found, or the port is busy
        print(f"error: {e}", file=sys.stderr)
        return 1
    print("servos at rest, lights off")
    return 0


if __name__ == "__main__":
    sys.exit(main())

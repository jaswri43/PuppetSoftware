"""Find each servo's rest / min / max with the arrow keys and save them to config/hardware.yaml.

    python tools/calibrate.py [--port COM3]

Keys: 1-5 pick a servo, Left/Right nudge 1 degree, Up/Down nudge 5 degrees
(2 for the jaw, a direct-drive micro servo with a small range and hard stops
inside the head), r / n / x save the current angle as rest / min / max, q quits.
Nudging only clamps to 0-180, so you can find the real mechanical limits.
Saving edits just that number in hardware.yaml; comments and layout are kept.
All servos go to rest on start and on exit.
"""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import replace
from pathlib import Path

from _bench import Bench, run_tool

from puppet.config import ConfigError, update_servo_value

SMALL_STEP, LARGE_STEP = 1, 5
# Smaller steps so the jaw isn't driven hard into the head's mechanical stops.
STEPS_BY_CHANNEL = {"jaw": (1, 2)}
SAVE_KEYS = {"r": "rest", "n": "min", "x": "max"}

# read_key() returns one keypress without waiting for Enter. Windows and
# macOS/Linux need different code for that.
if os.name == "nt":
    import msvcrt

    def read_key() -> str:
        """One keypress: 'left' / 'right' / 'up' / 'down', 'quit' for Ctrl+C, else the lowercase char."""
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):  # arrow keys arrive as a prefix + code
            return {"K": "left", "M": "right", "H": "up", "P": "down"}.get(msvcrt.getwch(), "")
        return "quit" if ch == "\x03" else ch.lower()
else:
    import termios
    import tty

    def read_key() -> str:
        """One keypress: 'left' / 'right' / 'up' / 'down', else the lowercase char."""
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            ch = sys.stdin.read(1)
            if ch == "\x1b":
                return {"[D": "left", "[C": "right", "[A": "up", "[B": "down"}.get(sys.stdin.read(2), "")
            return ch.lower()
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)


def steps_for(channel: str) -> tuple[int, int]:
    return STEPS_BY_CHANNEL.get(channel, (SMALL_STEP, LARGE_STEP))


def draw(bench: Bench, selected: str, angles: dict[str, int], message: str) -> None:
    small, large = steps_for(selected)
    lines = ["Servo calibration -> config/hardware.yaml", ""]
    for i, (name, s) in enumerate(bench.servos.items(), 1):
        mark = ">" if name == selected else " "
        lines.append(f"{mark} {i}) {name:<5} angle {angles[name]:>3}    rest {s.rest:>3}   min {s.min:>3}   max {s.max:>3}")
    lines += [
        "",
        f"1-{len(angles)} pick servo   Left/Right +-{small}   Up/Down +-{large}",
        "r save as rest   n save as min   x save as max   q quit",
        "",
        message,
        "",
        "From Arduino:",
        *bench.received()[-3:],
    ]
    sys.stdout.write("\x1b[2J\x1b[H" + "\n".join(lines) + "\n")
    sys.stdout.flush()


def save(bench: Bench, path: Path, name: str, key: str, angle: int) -> str:
    new = replace(bench.servos[name], **{key: angle})
    if not new.min <= new.rest <= new.max:
        return (f"NOT saved: {name} would be min {new.min} / rest {new.rest} / max {new.max}, "
                "but the app needs min <= rest <= max")
    try:
        bench.servos[name] = update_servo_value(path, name, key, angle).servos[name]
    except ConfigError as e:
        return f"NOT saved: {e}"
    return f"saved {name}.{key} = {angle}"


def run(bench: Bench) -> None:
    """The key loop: redraw the screen, wait for a key, act on it."""
    path =bench.cfg.root / "config" / "hardware.yaml"
    names = list(bench.servos)
    angles = {name: s.rest for name, s in bench.servos.items()}  # Bench sent everything to rest
    selected = names[0]
    message = "servos at rest"
    while True:
        draw(bench, selected, angles, message)
        key = read_key()
        if key in ("q", "quit"):
            return
        if key.isdigit() and 1 <= int(key) <= len(names):
            selected = names[int(key) - 1]
            message = f"selected {selected}"
        elif key in ("left", "right", "down", "up"):
            small, large = steps_for(selected)
            step = {"left": -small, "right": small, "down": -large, "up": large}[key]
            angles[selected] = min(180, max(0, angles[selected] + step))
            bench.send_angle(selected, angles[selected])
            message = ""
        elif key in SAVE_KEYS:
            message = save(bench, path, selected, SAVE_KEYS[key], angles[selected])


def print_firmware_rests(bench: Bench) -> None:
    """Show saved calibration and the subset that must be copied to firmware."""
    print("\nSaved calibration in config/hardware.yaml:")
    print(f"{'servo':<6} {'min':>3} {'rest':>4} {'max':>3}")
    for name, s in bench.servos.items():
        print(f"{name:<6} {s.min:>3} {s.rest:>4} {s.max:>3}")
    print("\nOnly rest angles are duplicated in firmware/puppet_muscle/puppet_muscle.ino "
          "(re-upload after changing):")
    for s in bench.servos.values():
        print(f"const uint8_t {'REST_' + s.cmd:<9} = {s.rest};")


if __name__ == "__main__":
    os.system("")  # turns on ANSI escape handling (used to clear the screen) in Windows consoles
    # WARNING level: logging every serial line at INFO would scroll the screen away.
    sys.exit(run_tool(__doc__.splitlines()[0], run, on_exit=print_firmware_rests, log_level=logging.WARNING))

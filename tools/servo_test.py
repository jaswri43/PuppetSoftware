"""Bench-test each servo: sweep it slowly between two angles, or send single angles.

    python tools/servo_test.py [--port COM3]

All servos go to rest on start and on exit (including Ctrl+C).
"""

from __future__ import annotations

import argparse
import itertools
import logging
import sys
import time

from _bench import Bench, port_arg

from puppet.config import ConfigError

# Default sweep speed, degrees per second. The jaw is a direct-drive micro
# servo with hard stops inside the head, so it defaults to a gentler sweep.
DEFAULT_SPEED = 30
SPEED_BY_CHANNEL = {"jaw": 10}

def ask_int(prompt: str, default: int, lo: int = 0, hi: int = 180) -> int:
    while True:
        raw = input(f"{prompt} [{default}]: ").strip()
        if not raw:
            return default
        try:
            value = int(raw)
        except ValueError:
            print("  enter a whole number")
            continue
        if lo <= value <= hi:
            return value
        print(f"  must be {lo}-{hi}")


def warn_limits(bench: Bench, channel: str, *angles: int) -> None:
    s = bench.servos[channel]
    if any(not s.min <= a <= s.max for a in angles):
        print(f"  careful: outside {channel}'s configured range {s.min}-{s.max} (config/hardware.yaml)")


def sweep(bench: Bench, channel: str) -> None:
    s = bench.servos[channel]
    a = ask_int("from angle", s.min)
    b = ask_int("to angle", s.max)
    speed = ask_int("speed, degrees per second", SPEED_BY_CHANNEL.get(channel, DEFAULT_SPEED), lo=1, hi=360)
    warn_limits(bench, channel, a, b)
    step = 1 if b >= a else -1
    path = list(range(a, b, step)) + list(range(b, a, -step)) or [a]
    print(f"sweeping {channel} {a} <-> {b}; Ctrl+C to stop")
    try:
        for angle in itertools.cycle(path):
            bench.send_angle(channel, angle)
            time.sleep(1 / speed)
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        bench.send_angle(channel, s.rest)


def single(bench: Bench, channel: str) -> None:
    print("enter angles 0-180; blank line to go back")
    while True:
        raw = input(f"{channel} angle: ").strip()
        if not raw:
            return
        if not raw.isdigit() or int(raw) > 180:
            print("  must be 0-180")
            continue
        warn_limits(bench, channel, int(raw))
        bench.send_angle(channel, int(raw))


def menu(bench: Bench) -> None:
    names = list(bench.servos)
    while True:
        print()
        for i, name in enumerate(names, 1):
            s = bench.servos[name]
            print(f"  {i}) {name:<5} ({s.cmd}: rest {s.rest}, min {s.min}, max {s.max})")
        choice = input("servo number, or q to quit: ").strip().lower()
        if choice == "q":
            return
        if not choice.isdigit() or not 1 <= int(choice) <= len(names):
            continue
        channel = names[int(choice) - 1]
        action = input("[s]weep, single [a]ngle, or Enter to go back: ").strip().lower()
        if action == "s":
            sweep(bench, channel)
        elif action == "a":
            single(bench, channel)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    port_arg(p)
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    try:
        bench = Bench(args.port)
    except (ConfigError, RuntimeError, OSError) as e:  # OSError covers serial.SerialException
        print(f"error: {e}", file=sys.stderr)
        return 1
    try:
        menu(bench)
    except (KeyboardInterrupt, EOFError):
        print()
    finally:
        print("sending servos to rest")
        bench.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

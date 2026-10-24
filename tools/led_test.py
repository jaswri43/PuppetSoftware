"""Bench-test the LED strip: solid colors, each FX, and a servo jitter test.

    python tools/led_test.py [--port COM3]

The jitter test holds one servo still while RAINBOW redraws the strip at
~30 fps. FastLED blocks interrupts while it writes the strip, so if the servo
twitches during RAINBOW but not before it, that's the cause.
LEDs turn off and all servos go to rest on exit (including Ctrl+C).
"""

from __future__ import annotations

import argparse
import logging
import sys

from _bench import Bench, port_arg

from puppet.config import ConfigError
from puppet.output import protocol


def ask_color(bench: Bench, prompt: str) -> str | None:
    """RRGGBB hex or a color name from the character; blank returns None."""
    names = bench.cfg.character.colors
    while True:
        raw = input(f"{prompt} (RRGGBB or {'/'.join(names)}; blank to go back): ").strip()
        if not raw:
            return None
        if raw in names:
            return names[raw]
        try:
            return protocol.normalize_color(raw)
        except protocol.ProtocolError as e:
            print(f"  {e}")


def ask_int(prompt: str, default: int, lo: int = 0, hi: int = 180) -> int:
    while True:
        raw = input(f"{prompt} [{default}]: ").strip()
        if not raw:
            return default
        if raw.isdigit() and lo <= int(raw) <= hi:
            return int(raw)
        print(f"  must be a whole number {lo}-{hi}")


def jitter_test(bench: Bench) -> None:
    names = list(bench.servos)
    for i, name in enumerate(names, 1):
        print(f"  {i}) {name}")
    choice = ask_int("servo to hold", 1, lo=1, hi=len(names))
    channel = names[choice - 1]
    s = bench.servos[channel]
    angle = ask_int(f"{channel} angle to hold", (s.min + s.max) // 2)
    bench.send_line(protocol.fx("OFF"))
    bench.send_angle(channel, angle)
    try:
        input(f"{channel} holding at {angle} with LEDs static. Watch it, then press Enter to start RAINBOW...")
        bench.send_line(protocol.fx("RAINBOW"))
        input("RAINBOW running. Watch for twitching, then press Enter to stop...")
    finally:
        bench.send_line(protocol.fx("OFF"))
        bench.send_angle(channel, s.rest)


def menu(bench: Bench) -> None:
    while True:
        print()
        print("  1) solid color      2) FX:FIZZLE    3) FX:RAINBOW")
        print("  4) FX:FLASH         5) FX:OFF       6) jitter test")
        choice = input("choice, or q to quit: ").strip().lower()
        if choice == "q":
            return
        if choice == "1" and (color := ask_color(bench, "color")):
            bench.send_line(protocol.led(color))
        elif choice == "2":
            bench.send_line(protocol.fx("FIZZLE"))
        elif choice == "3":
            bench.send_line(protocol.fx("RAINBOW"))
        elif choice == "4" and (color := ask_color(bench, "flash color")):
            bench.send_line(protocol.fx("FLASH", color))
        elif choice == "5":
            bench.send_line(protocol.fx("OFF"))
        elif choice == "6":
            jitter_test(bench)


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
        print("turning LEDs off and sending servos to rest")
        try:
            bench.send_line(protocol.fx("OFF"))
            bench.send_line(protocol.led("000000"))
        finally:
            bench.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

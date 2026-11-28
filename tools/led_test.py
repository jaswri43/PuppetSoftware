"""Bench-test the LED strip: solid colors, each FX, and a servo jitter test.

    python tools/led_test.py [--port COM3]

The jitter test holds one servo still while RAINBOW redraws the strip at
~30 fps. FastLED blocks interrupts while it writes the strip, so if the servo
twitches during RAINBOW but not before it, that's the cause.
LEDs turn off and all servos go to rest on exit (including Ctrl+C). New
lighting effects: MOON, LIGHTNING, AMBIENT, SWEEP, SOLID, EDGEOUT, FADETO,
FADEAMBIENT, CANDLE, CANDLEOUT, and CANDLEIN.
"""

from __future__ import annotations

import sys

from _bench import Bench, ask_int, run_tool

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
        print("  1) solid color      2) FX:FIZZLE     3) FX:RAINBOW")
        print("  4) FX:FLASH         5) FX:OFF        6) jitter test")
        print("  7) FX:MOON          8) FX:LIGHTNING  9) FX:SWEEP")
        print(" 10) FX:AMBIENT      11) FX:FADE      12) FX:SOLID")
        print(" 13) FX:EDGEOUT      14) FX:FADETO    15) FX:FADEAMBIENT")
        print(" 16) FX:CANDLE       17) FX:CANDLEOUT 18) FX:CANDLEIN")
        print(" 19) FX:BATTLE")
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
        elif choice == "7":
            bench.send_line(protocol.fx("MOON"))
        elif choice == "8" and (color := ask_color(bench, "blue after lightning")):
            bench.send_line(protocol.fx("LIGHTNING", color))
        elif choice == "9" and (color := ask_color(bench, "sweep color")):
            bench.send_line(protocol.fx("SWEEP", color))
        elif choice == "10" and (color := ask_color(bench, "ambient color")):
            bench.send_line(protocol.fx("AMBIENT", color))
        elif choice == "11" and (color := ask_color(bench, "fade from color")):
            bench.send_line(protocol.fx("FADE", color))
        elif choice == "12" and (color := ask_color(bench, "solid color")):
            bench.send_line(protocol.fx("SOLID", color))
        elif choice == "13" and (color := ask_color(bench, "edge-out color")):
            bench.send_line(protocol.fx("EDGEOUT", color))
        elif choice == "14" and (color := ask_color(bench, "fade-to color")):
            bench.send_line(protocol.fx("FADETO", color))
        elif choice == "15" and (color := ask_color(bench, "fade-to ambient color")):
            bench.send_line(protocol.fx("FADEAMBIENT", color))
        elif choice == "16" and (color := ask_color(bench, "candle color")):
            bench.send_line(protocol.fx("CANDLE", color))
        elif choice == "17" and (color := ask_color(bench, "candle fade-out color")):
            bench.send_line(protocol.fx("CANDLEOUT", color))
        elif choice == "18" and (color := ask_color(bench, "candle fade-in color")):
            bench.send_line(protocol.fx("CANDLEIN", color))
        elif choice == "19":
            bench.send_line(protocol.fx("BATTLE"))


def lights_off(bench: Bench) -> None:
    print("turning LEDs off")
    bench.send_line(protocol.fx("OFF"))
    bench.send_line(protocol.led("000000"))


if __name__ == "__main__":
    sys.exit(run_tool(__doc__.splitlines()[0], menu, on_exit=lights_off))

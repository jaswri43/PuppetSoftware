"""Pick an LED color: Ulric idles while the lights cycle through every hue; Space stops on one.

    python tools/color_picker.py [--port COM3]

Keys: Space stops the cycle and prints the color it stopped on (RRGGBB);
Space again carries on. While stopped, Left/Right nudge the hue a little.
q (or Ctrl+C) quits. Paste a color you like into the colors: list at the top
of content/ulric/character.yaml (booth_blue / booth_purple / booth_pink are
the idle / watching cycle).

The colors are fully saturated and full brightness; the firmware caps the
strip at about 40%, the same as in the show. Servos go to rest and the lights
go off on exit.
"""

from __future__ import annotations

import argparse
import colorsys
import logging
import os
import queue
import sys
import threading
import time
from dataclasses import replace

from calibrate import read_key

from puppet.config import Config, ConfigError, load_config
from puppet.output.backends import make_backend
from puppet.output.rig import Rig
from puppet.show.motion import sample

CYCLE_S = 24.0         # one trip round the color wheel
COLOR_STEP_S = 0.1     # how often the color changes; faster makes the firmware drop more lines
NUDGE_DEG = 2.0        # Left/Right while stopped


def hue_to_hex(hue_deg: float) -> str:
    r, g, b = colorsys.hsv_to_rgb((hue_deg % 360) / 360, 1.0, 1.0)
    return f"{round(r * 255):02X}{round(g * 255):02X}{round(b * 255):02X}"


def read_keys(keys: queue.Queue[str]) -> None:
    """Background thread: hand each keypress to the main loop."""
    while True:
        key = read_key()
        keys.put(key)
        if key in ("q", "quit"):
            return


def run(cfg: Config) -> None:
    out = cfg.hardware.output
    backend = make_backend(cfg)
    rig = Rig(cfg.hardware.servos, backend, out.min_change_deg, max_step_deg=out.max_speed_dps / out.rate_hz,
              head=cfg.hardware.head)
    # The idle pose and breathing, driven here rather than by the show, which would
    # fight the picker for the strip.
    idle = cfg.character.show.idle
    t0 = time.monotonic()

    keys: queue.Queue[str] = queue.Queue()
    threading.Thread(target=read_keys, args=(keys,), daemon=True).start()
    print("Space stops on a color (and carries on), Left/Right nudge it while stopped, q quits.\n")

    hue = 0.0
    running = True
    next_step = next_resend = time.monotonic()
    try:
        while True:
            now = time.monotonic()
            while not keys.empty():
                key = keys.get_nowait()
                if key in ("q", "quit"):
                    return
                if key == " ":
                    running = not running
                    if running:
                        print("\ncycling")
                    else:
                        print(f"\rstopped on {hue_to_hex(hue)}   (hue {hue % 360:.0f} deg)        ")
                elif not running and key in ("left", "right"):
                    hue += NUDGE_DEG if key == "right" else -NUDGE_DEG
                    print(f"\rstopped on {hue_to_hex(hue)}   (hue {hue % 360:.0f} deg)        ")

            if running and now >= next_step:
                hue += 360 * COLOR_STEP_S / CYCLE_S
                next_step = now + COLOR_STEP_S
                sys.stdout.write(f"\r  {hue_to_hex(hue)}   (hue {hue % 360:3.0f} deg)   Space to stop ")
                sys.stdout.flush()

            pose = dict.fromkeys(rig.channels, 0.0)
            pose.update(idle.pose)
            if idle.loop is not None:
                pose.update(sample(cfg.character.motions[idle.loop], now - t0))
            for ch, pos in pose.items():
                rig.set(ch, pos)
            rig.set_led(hue_to_hex(hue))
            if now >= next_resend:
                rig.resend_all()
                next_resend = now + out.resend_s
            rig.tick()
            backend.tick(now)
            backend.read_lines()
            time.sleep(1.0 / out.rate_hz)
    finally:
        try:
            rig.park()
        except Exception:  # e.g. the USB cable was pulled; still close the port
            logging.exception("could not send servos to rest")
        backend.close()


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--port", help="serial port, e.g. COM3 (default: config/hardware.yaml, usually auto)")
    args = p.parse_args()
    # WARNING level: logging every serial line would scroll the color readout away.
    logging.basicConfig(level=logging.WARNING, format="\n%(levelname)s %(name)s: %(message)s")

    try:
        cfg = load_config()
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    cfg = replace(cfg, app=replace(cfg.app, backend="serial"))  # there's nothing to see without the strip
    if args.port is not None:
        cfg = replace(cfg, hardware=replace(cfg.hardware, serial=replace(cfg.hardware.serial, port=args.port)))

    try:
        run(cfg)
    except KeyboardInterrupt:
        pass
    except (RuntimeError, OSError) as e:  # e.g. no Arduino found, or the port is busy
        print(f"error: {e}", file=sys.stderr)
        return 1
    print("\nservos at rest, lights off")
    return 0


if __name__ == "__main__":
    os.system("")  # turns on ANSI/carriage-return handling in Windows consoles
    sys.exit(main())

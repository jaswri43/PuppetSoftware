"""Shared by the bench tools (servo_test, calibrate, led_test).

Each tool calls run_tool() with the function that does its job. run_tool
connects to the Arduino, keeps its watchdog fed while the tool waits for
keyboard input, and always sends the servos back to rest on the way out,
including after Ctrl+C or an error.
"""

from __future__ import annotations

import argparse
import logging
import sys
import threading
import time
from typing import Callable

from puppet.config import Config, ConfigError, ServoConfig, load_config
from puppet.output import protocol
from puppet.output.backends import SerialBackend
from puppet.output.rig import Rig


class Bench:
    """A SerialBackend plus a background thread that sends heartbeats and reads replies.

    The tools block on input(), so without the thread the firmware's watchdog
    would ease every servo back to rest 1.5 s after each command.
    """

    def __init__(self, port: str | None):
        self.cfg: Config = load_config()
        s = self.cfg.hardware.serial
        self.backend = SerialBackend(port or s.port, s.baud, s.ready_timeout_s, self.cfg.app.log_dir,
                                     self.cfg.app.recent_lines)
        # Edited in place by calibrate.py, so rest_all() uses freshly saved rests.
        self.servos: dict[str, ServoConfig] = dict(self.cfg.hardware.servos)
        # No head mixing here: the tools move each physical servo on its own.
        self._rig = Rig(self.servos, self.backend, min_change_deg=0)
        self._lock = threading.Lock()  # the backend is shared with the keepalive thread
        self._stop = threading.Event()
        with self._lock:
            self._rig.rest_all()
        self._thread = threading.Thread(target=self._keepalive, daemon=True)
        self._thread.start()

    def _keepalive(self) -> None:
        while not self._stop.wait(0.1):
            with self._lock:
                self.backend.tick(time.monotonic())
                self.backend.read_lines()

    def send_angle(self, channel: str, angle: int) -> None:
        self.send_line(protocol.servo(self.servos[channel].cmd, angle))

    def send_line(self, line: str) -> None:
        """Send any protocol line (built with puppet.output.protocol)."""
        with self._lock:
            self.backend.send(line)

    def received(self) -> list[str]:
        """Recent lines from the Arduino (READY, ERR ...), newest last."""
        with self._lock:
            return [ln for ln in self.backend.recent_lines if ln.startswith("<-")]

    def close(self) -> None:
        self._stop.set()
        self._thread.join()
        with self._lock:
            try:
                self._rig.rest_all()
            finally:
                self.backend.close()


def ask_int(prompt: str, default: int, lo: int = 0, hi: int = 180) -> int:
    """Ask for a whole number in lo..hi; a blank answer takes the default."""
    while True:
        raw = input(f"{prompt} [{default}]: ").strip()
        if not raw:
            return default
        if raw.isdigit() and lo <= int(raw) <= hi:
            return int(raw)
        print(f"  must be a whole number {lo}-{hi}")


def run_tool(description: str, body: Callable[[Bench], None],
             on_exit: Callable[[Bench], None] | None = None, log_level: int = logging.INFO) -> int:
    """Parse --port, connect, run body(bench), then clean up. Returns the exit code.

    on_exit runs before the servos go to rest (e.g. to turn the LEDs off).
    """
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--port", help="serial port, e.g. COM3 (default: config/hardware.yaml, usually auto)")
    args = p.parse_args()
    logging.basicConfig(level=log_level, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    try:
        bench = Bench(args.port)
    except (ConfigError, RuntimeError, OSError) as e:  # OSError covers serial.SerialException
        print(f"error: {e}", file=sys.stderr)
        return 1
    try:
        body(bench)
    except (KeyboardInterrupt, EOFError):
        print()
    finally:
        try:
            if on_exit is not None:
                on_exit(bench)
        finally:
            print("sending servos to rest")
            bench.close()
    return 0

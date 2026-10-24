"""Shared by the bench tools: connect to the Arduino, keep its watchdog fed, rest on exit."""

from __future__ import annotations

import argparse
import threading
import time

from puppet.config import Config, ServoConfig, load_config
from puppet.output import protocol
from puppet.output.backends import SerialBackend
from puppet.output.rig import Rig


def port_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument("--port", help="serial port, e.g. COM3 (default: config/hardware.yaml, usually auto)")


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
        self._rig = Rig(self.servos, self.backend, min_change_deg=0)
        self._lock = threading.Lock()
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

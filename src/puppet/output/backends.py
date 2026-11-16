"""Where command lines go: a mock for laptop development, or the real serial port."""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol, Sequence

from puppet.config import Config
from puppet.output import protocol

log = logging.getLogger("puppet.serial")


@dataclass
class RigState:
    """What the rig should be doing, according to the lines sent so far."""

    angles: dict[str, int | None] = field(default_factory=lambda: dict.fromkeys(protocol.SERVO_CMDS))
    led: str | None = None
    last_fx: str | None = None  # e.g. "FLASH E0584A"
    last_fx_at: float | None = None  # time.monotonic() when sent

    def apply(self, cmd: protocol.Command) -> None:
        if cmd.kind == "servo":
            self.angles[cmd.target] = cmd.angle
        elif cmd.kind == "led":
            self.led = cmd.color
        elif cmd.kind == "fx":
            self.last_fx = cmd.target if cmd.color is None else f"{cmd.target} {cmd.color}"
            self.last_fx_at = time.monotonic()
        # "ping" changes nothing


class Backend(Protocol):
    state: RigState
    recent_lines: Sequence[str]

    def send(self, line: str) -> None: ...
    def read_lines(self) -> list[str]: ...
    def tick(self, now: float) -> None: ...  # once per main-loop tick (heartbeat)
    def close(self) -> None: ...


def _open_log_file(log_dir: Path) -> logging.Handler:
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / f"serial_{datetime.now():%Y%m%d_%H%M%S}.log"
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.info("logging serial traffic to %s", path)
    return handler


class _LoggingBackend:
    """Shared bookkeeping: validation, virtual state, recent lines, log file."""

    def __init__(self, log_dir: Path, recent: int):
        self.state = RigState()
        self.recent_lines: deque[str] = deque(maxlen=recent)
        self._handler = _open_log_file(log_dir)

    def _record(self, line: str) -> bool:
        """Validate and record a line. Returns False (and logs loudly) if invalid."""
        try:
            cmd = protocol.parse(line)
        except protocol.ProtocolError as e:
            log.error("!!! INVALID COMMAND NOT SENT: %s", e)
            self.recent_lines.append(f"!! {line.strip()}")
            return False
        self.state.apply(cmd)
        if cmd.kind == "ping":  # heartbeat; too frequent for the overlay or info log
            log.debug("-> %s", line.strip())
        else:
            self.recent_lines.append(line.strip())
            log.info("-> %s", line.strip())
        return True

    def tick(self, now: float) -> None:
        pass

    def close(self) -> None:
        log.removeHandler(self._handler)
        self._handler.close()


class MockBackend(_LoggingBackend):
    """Pretends to be the Arduino: validates, tracks virtual state, logs."""

    def __init__(self, log_dir: Path, recent: int = 12):
        super().__init__(log_dir, recent)
        log.info("mock backend ready (no hardware)")

    def send(self, line: str) -> None:
        self._record(line)

    def read_lines(self) -> list[str]:
        return []


# Arduino Uno/Mega/Nano (official, CH340, FTDI, CP210x clones)
_ARDUINO_VIDS = {0x2341, 0x2A03, 0x1A86, 0x0403, 0x10C4}
_ARDUINO_HINTS = ("arduino", "ch340", "usb serial", "usbmodem", "usbserial", "ttyacm", "ttyusb")


def find_arduino_port() -> str | None:
    from serial.tools import list_ports

    for p in list_ports.comports():
        text = f"{p.device} {p.description} {p.manufacturer or ''}".lower()
        if p.vid in _ARDUINO_VIDS or any(h in text for h in _ARDUINO_HINTS):
            return p.device
    return None


class SerialBackend(_LoggingBackend):
    """Real hardware over USB serial (firmware/puppet_muscle).

    Lines received from the Arduino are logged and shown in recent_lines with
    a "<- " prefix; ERR replies are logged as errors.
    """

    # The firmware eases servos to rest after 1.5 s without a valid line, and
    # the rig only sends on change, so tick() sends PING when we've been quiet.
    HEARTBEAT_S = 0.5

    def __init__(self, port: str, baud: int, ready_timeout_s: float, log_dir: Path, recent: int = 12):
        import serial

        super().__init__(log_dir, recent)
        try:
            if port == "auto":
                found = find_arduino_port()
                if found is None:
                    raise RuntimeError("no Arduino-like serial port found; pass --port explicitly")
                port = found
            log.info("opening %s at %d baud", port, baud)
            self._serial = serial.Serial(port, baud, timeout=0, write_timeout=0.5)
        except Exception:
            super().close()
            raise
        self._buffer = b""
        self._last_send = time.monotonic()
        self._serial.reset_input_buffer()  # drop anything left over from before the reset
        self._wait_for_ready(ready_timeout_s)

    def _wait_for_ready(self, timeout_s: float) -> None:
        # Opening the port resets most Arduinos; they print READY once setup() is done.
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if protocol.READY in self.read_lines():
                log.info("Arduino READY")
                return
            time.sleep(0.05)
        log.warning("no READY from Arduino within %.1fs; continuing anyway", timeout_s)

    def send(self, line: str) -> None:
        if self._record(line):
            self._serial.write(line.encode("ascii"))
            self._last_send = time.monotonic()

    def tick(self, now: float) -> None:
        if now - self._last_send >= self.HEARTBEAT_S:
            self.send(protocol.ping())

    def read_lines(self) -> list[str]:
        waiting = self._serial.in_waiting
        if waiting:
            self._buffer += self._serial.read(waiting)
        *lines, self._buffer = self._buffer.split(b"\n")
        out = [ln.decode("ascii", errors="replace").strip() for ln in lines]
        out = [ln for ln in out if ln]
        for ln in out:
            if ln == protocol.PONG:
                log.debug("<- %s", ln)
                continue
            self.recent_lines.append(f"<- {ln}")
            if ln.startswith(protocol.ERR_PREFIX):
                log.error("!!! ARDUINO REJECTED A LINE: <- %s", ln)
            else:
                log.info("<- %s", ln)
        return out

    def close(self) -> None:
        self._serial.close()
        super().close()


def make_backend(cfg: Config) -> Backend:
    """The backend config/app.yaml asks for: the real Arduino (serial) or the mock."""
    if cfg.app.backend == "serial":
        s = cfg.hardware.serial
        return SerialBackend(s.port, s.baud, s.ready_timeout_s, cfg.app.log_dir, cfg.app.recent_lines)
    return MockBackend(cfg.app.log_dir, cfg.app.recent_lines)

import time

import pytest

from puppet.output.backends import SerialBackend


class FakeSerial:
    """Stands in for serial.Serial: the 'Arduino' prints READY when the port is reset."""

    def __init__(self, port, baud, timeout=None, write_timeout=None):
        self.port = port
        self.incoming = b""
        self.written: list[str] = []
        self.closed = False

    @property
    def in_waiting(self):
        return len(self.incoming)

    def read(self, n):
        data, self.incoming = self.incoming[:n], self.incoming[n:]
        return data

    def reset_input_buffer(self):
        self.incoming = b"READY\r\n"  # opening the port resets the Uno, which then boots

    def write(self, data):
        self.written.append(data.decode("ascii"))

    def close(self):
        self.closed = True


@pytest.fixture
def backend(tmp_path, monkeypatch):
    monkeypatch.setattr("serial.Serial", FakeSerial)
    b = SerialBackend("COM9", 115200, ready_timeout_s=1.0, log_dir=tmp_path)
    yield b
    if not b._serial.closed:
        b.close()


def test_waits_for_ready_and_sends_valid_lines(backend):
    assert list(backend.recent_lines) == ["<- READY"]
    backend.send("LEAR:90\n")
    backend.send("LEAR:999\n")  # invalid: never written
    assert backend._serial.written == ["LEAR:90\n"]


def test_heartbeat_only_when_quiet(backend):
    backend.send("LEAR:90\n")
    backend.tick(time.monotonic())
    assert backend._serial.written == ["LEAR:90\n"]
    backend.tick(time.monotonic() + SerialBackend.HEARTBEAT_S)
    assert backend._serial.written == ["LEAR:90\n", "PING\n"]
    assert "PING" not in backend.recent_lines  # heartbeats stay out of the overlay


def test_received_lines_are_shown_and_err_logged(backend, caplog):
    backend._serial.incoming = b"PONG\r\nERR LEAR:abc\r\npartial"
    with caplog.at_level("INFO", logger="puppet.serial"):
        assert backend.read_lines() == ["PONG", "ERR LEAR:abc"]
    assert list(backend.recent_lines)[-1] == "<- ERR LEAR:abc"
    assert "<- PONG" not in backend.recent_lines
    assert any(r.levelname == "ERROR" and "ERR LEAR:abc" in r.getMessage() for r in caplog.records)
    backend._serial.incoming = b"\n"
    assert backend.read_lines() == ["partial"]

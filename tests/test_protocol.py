import pytest

from puppet.output import protocol
from puppet.output.protocol import Command, ProtocolError


@pytest.mark.parametrize(
    "line, expected",
    [
        ("HEAD:0\n", Command("servo", "HEAD", angle=0)),
        ("JAW:180\n", Command("servo", "JAW", angle=180)),
        ("LARM:45", Command("servo", "LARM", angle=45)),
        ("LED:7D4CC9\n", Command("led", "LED", color="7D4CC9")),
        ("FX:FIZZLE\n", Command("fx", "FIZZLE")),
        ("FX:RAINBOW\n", Command("fx", "RAINBOW")),
        ("FX:FLASH E0584A\n", Command("fx", "FLASH", color="E0584A")),
        ("FX:OFF\n", Command("fx", "OFF")),
        ("PING\n", Command("ping", "PING")),
    ],
)
def test_valid_lines(line, expected):
    assert protocol.parse(line) == expected


@pytest.mark.parametrize(
    "line",
    [
        "", "\n", "HEAD", "HEAD:", "HEAD:181", "HEAD:-1", "HEAD:090", "HEAD:abc", "HEAD:90 ", "HEAD:9.5",
        "NECK:90", "head:90", "LED:7D4CC", "LED:XYZ123", "LED:7d4cc9", "LED:#7D4CC9",
        "FX:FLASH", "FX:FLASH 12345", "FX:RAINBOW FF0000", "FX:BOOM", "FX:",
        "HEAD:90\r\n", "HEAD:90\nJAW:90\n", "FX:OFF 000000", "PING:", "PONG",
    ],
)
def test_invalid_lines(line):
    with pytest.raises(ProtocolError):
        protocol.parse(line)


def test_builders_produce_valid_newline_terminated_lines():
    lines = [
        protocol.servo("RARM", 120),
        protocol.led("e0a44a"),
        protocol.fx("FLASH", "e0584a"),
        protocol.fx("RAINBOW"),
        protocol.fx("OFF"),
        protocol.ping(),
    ]
    assert lines == ["RARM:120\n", "LED:E0A44A\n", "FX:FLASH E0584A\n", "FX:RAINBOW\n", "FX:OFF\n", "PING\n"]
    for line in lines:
        protocol.parse(line)


@pytest.mark.parametrize(
    "build",
    [
        lambda: protocol.servo("HEAD", 181),
        lambda: protocol.servo("HEAD", 90.0),
        lambda: protocol.servo("NECK", 90),
        lambda: protocol.led("purple"),
        lambda: protocol.fx("FLASH"),
        lambda: protocol.fx("FIZZLE", "FFFFFF"),
        lambda: protocol.fx("BOOM"),
    ],
)
def test_builders_reject_bad_input(build):
    with pytest.raises(ProtocolError):
        build()

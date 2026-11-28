import pytest

from puppet.output import protocol
from puppet.output.protocol import Command, ProtocolError


@pytest.mark.parametrize(
    "line, expected",
    [
        ("LEAR:0\n", Command("servo", "LEAR", angle=0)),
        ("JAW:180\n", Command("servo", "JAW", angle=180)),
        ("LARM:45", Command("servo", "LARM", angle=45)),
        ("LED:7D4CC9\n", Command("led", "LED", color="7D4CC9")),
        ("FX:FIZZLE\n", Command("fx", "FIZZLE")),
        ("FX:RAINBOW\n", Command("fx", "RAINBOW")),
        ("FX:FLASH E0584A\n", Command("fx", "FLASH", color="E0584A")),
        ("FX:FADE 500000\n", Command("fx", "FADE", color="500000")),
        ("FX:FADETO FFC34A\n", Command("fx", "FADETO", color="FFC34A")),
        ("FX:FADEAMBIENT 5E9FDF\n", Command("fx", "FADEAMBIENT", color="5E9FDF")),
        ("FX:CANDLE FF781A\n", Command("fx", "CANDLE", color="FF781A")),
        ("FX:CANDLEOUT FF781A\n", Command("fx", "CANDLEOUT", color="FF781A")),
        ("FX:CANDLEIN FF781A\n", Command("fx", "CANDLEIN", color="FF781A")),
        ("FX:SOLID FFC34A\n", Command("fx", "SOLID", color="FFC34A")),
        ("FX:EDGEOUT FFC34A\n", Command("fx", "EDGEOUT", color="FFC34A")),
        ("FX:BATTLE\n", Command("fx", "BATTLE")),
        ("FX:MOON\n", Command("fx", "MOON")),
        ("FX:LIGHTNING 68B5FF\n", Command("fx", "LIGHTNING", color="68B5FF")),
        ("FX:AMBIENT 68B5FF\n", Command("fx", "AMBIENT", color="68B5FF")),
        ("FX:SWEEP 7ABEFF\n", Command("fx", "SWEEP", color="7ABEFF")),
        ("FX:OFF\n", Command("fx", "OFF")),
        ("PING\n", Command("ping", "PING")),
    ],
)
def test_valid_lines(line, expected):
    assert protocol.parse(line) == expected


@pytest.mark.parametrize(
    "line",
    [
        "", "\n", "LEAR", "LEAR:", "LEAR:181", "LEAR:-1", "LEAR:090", "LEAR:abc", "LEAR:90 ", "LEAR:9.5",
        "HEAD:90", "lear:90", "LED:7D4CC", "LED:XYZ123", "LED:7d4cc9", "LED:#7D4CC9",
        "FX:FLASH", "FX:FLASH 12345", "FX:FADE", "FX:FADE 12345", "FX:FADETO", "FX:FADETO 12345",
        "FX:FADEAMBIENT", "FX:FADEAMBIENT 12345", "FX:SOLID", "FX:SOLID XYZ123",
        "FX:CANDLE", "FX:CANDLE 12345", "FX:CANDLEOUT", "FX:CANDLEOUT 12345",
        "FX:CANDLEIN", "FX:CANDLEIN 12345",
        "FX:EDGEOUT", "FX:EDGEOUT 12345", "FX:BATTLE FF0000", "FX:RAINBOW FF0000", "FX:BOOM", "FX:",
        "FX:MOON FF0000", "FX:LIGHTNING", "FX:LIGHTNING 12345", "FX:AMBIENT", "FX:AMBIENT 12345",
        "FX:SWEEP", "FX:SWEEP 12345",
        "LEAR:90\r\n", "LEAR:90\nJAW:90\n", "FX:OFF 000000", "PING:", "PONG",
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
        protocol.fx("FADE", "500000"),
        protocol.fx("FADETO", "FFC34A"),
        protocol.fx("FADEAMBIENT", "5E9FDF"),
        protocol.fx("CANDLE", "FF781A"),
        protocol.fx("CANDLEOUT", "FF781A"),
        protocol.fx("CANDLEIN", "FF781A"),
        protocol.fx("SOLID", "FFC34A"),
        protocol.fx("EDGEOUT", "FFC34A"),
        protocol.fx("BATTLE"),
        protocol.fx("RAINBOW"),
        protocol.fx("OFF"),
        protocol.fx("MOON"),
        protocol.fx("LIGHTNING", "68B5FF"),
        protocol.fx("AMBIENT", "68B5FF"),
        protocol.fx("SWEEP", "7ABEFF"),
        protocol.ping(),
    ]
    assert lines == [
        "RARM:120\n", "LED:E0A44A\n", "FX:FLASH E0584A\n", "FX:FADE 500000\n", "FX:FADETO FFC34A\n",
        "FX:FADEAMBIENT 5E9FDF\n", "FX:CANDLE FF781A\n", "FX:CANDLEOUT FF781A\n",
        "FX:CANDLEIN FF781A\n", "FX:SOLID FFC34A\n", "FX:EDGEOUT FFC34A\n", "FX:BATTLE\n",
        "FX:RAINBOW\n", "FX:OFF\n",
        "FX:MOON\n", "FX:LIGHTNING 68B5FF\n", "FX:AMBIENT 68B5FF\n", "FX:SWEEP 7ABEFF\n", "PING\n",
    ]
    for line in lines:
        protocol.parse(line)


@pytest.mark.parametrize(
    "build",
    [
        lambda: protocol.servo("LEAR", 181),
        lambda: protocol.servo("LEAR", 90.0),
        lambda: protocol.servo("NECK", 90),
        lambda: protocol.led("purple"),
        lambda: protocol.fx("FLASH"),
        lambda: protocol.fx("FIZZLE", "FFFFFF"),
        lambda: protocol.fx("BOOM"),
        lambda: protocol.fx("SWEEP"),
        lambda: protocol.fx("AMBIENT"),
        lambda: protocol.fx("MOON", "FFFFFF"),
        lambda: protocol.fx("BATTLE", "FFFFFF"),
    ],
)
def test_builders_reject_bad_input(build):
    with pytest.raises(ProtocolError):
        build()

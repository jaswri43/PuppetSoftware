"""Serial protocol between the brain and the Arduino.

Newline-terminated ASCII lines at 115200 baud:

    LEAR:<0-180>  REAR:<0-180>  LARM:<0-180>  RARM:<0-180>  JAW:<0-180>
    LED:<RRGGBB>
    FX:FIZZLE | FX:RAINBOW | FX:FLASH <RRGGBB> | FX:FADE <RRGGBB> | FX:FADETO <RRGGBB>
    FX:FADEAMBIENT <RRGGBB> | FX:CANDLE <RRGGBB> | FX:CANDLEOUT <RRGGBB>
    FX:CANDLEIN <RRGGBB> | FX:SOLID <RRGGBB> | FX:EDGEOUT <RRGGBB> | FX:BATTLE | FX:MOON
    FX:LIGHTNING <RRGGBB> | FX:AMBIENT <RRGGBB> | FX:SWEEP <RRGGBB> | FX:OFF
    PING   (Arduino replies PONG; also used as a heartbeat)
    @<id> <command>   (serial backend wrapper; Arduino replies ACK <id>)

The Arduino prints READY on boot, ACK <id> for accepted wrapped commands, ERR
<line> when it can't parse a line, and WATCHDOG when no valid line has arrived
for 1.5 s (it then eases the servos to rest until commands resume). See
firmware/puppet_muscle/puppet_muscle.ino.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SERVO_CMDS = ("LEAR", "REAR", "LARM", "RARM", "JAW")
FX_NAMES = (
    "FIZZLE", "RAINBOW", "FLASH", "FADE", "FADETO", "FADEAMBIENT", "CANDLE", "CANDLEOUT", "CANDLEIN",
    "SOLID", "EDGEOUT", "BATTLE", "MOON",
    "LIGHTNING", "AMBIENT", "SWEEP", "OFF",
)
FX_WITH_COLOR = (
    "FLASH", "FADE", "FADETO", "FADEAMBIENT", "CANDLE", "CANDLEOUT", "CANDLEIN", "SOLID", "EDGEOUT",
    "LIGHTNING", "AMBIENT", "SWEEP",
)

PING = "PING"
PONG = "PONG"
READY = "READY"
ERR_PREFIX = "ERR"
ACK_PREFIX = "ACK "

_HEX_RE = re.compile(r"[0-9A-F]{6}")
_ANGLE_RE = re.compile(r"0|[1-9][0-9]{0,2}")


class ProtocolError(ValueError):
    pass


@dataclass(frozen=True)
class Command:
    kind: str                # "servo" | "led" | "fx" | "ping"
    target: str              # servo cmd (LEAR...), "LED", fx name, or "PING"
    angle: int | None = None
    color: str | None = None


def normalize_color(color: str) -> str:
    """Uppercase and validate an RRGGBB hex string."""
    c = color.strip().upper()
    if not _HEX_RE.fullmatch(c):
        raise ProtocolError(f"invalid color {color!r}: expected RRGGBB hex")
    return c


def servo(cmd: str, angle: int) -> str:
    if cmd not in SERVO_CMDS:
        raise ProtocolError(f"unknown servo {cmd!r}")
    if not isinstance(angle, int) or not 0 <= angle <= 180:
        raise ProtocolError(f"servo angle must be an int 0-180, got {angle!r}")
    return f"{cmd}:{angle}\n"


def led(color: str) -> str:
    return f"LED:{normalize_color(color)}\n"


def fx(name: str, color: str | None = None) -> str:
    if name not in FX_NAMES:
        raise ProtocolError(f"unknown FX {name!r}")
    if name in FX_WITH_COLOR:
        if color is None:
            raise ProtocolError(f"FX:{name} needs a color")
        return f"FX:{name} {normalize_color(color)}\n"
    if color is not None:
        raise ProtocolError(f"FX:{name} takes no color")
    return f"FX:{name}\n"


def ping() -> str:
    return f"{PING}\n"


def parse(line: str) -> Command:
    """Parse and validate one line (trailing newline optional)."""
    body = line[:-1] if line.endswith("\n") else line
    if "\n" in body or "\r" in body:
        raise ProtocolError(f"{line!r}: embedded newline")
    if body == PING:
        return Command("ping", PING)
    head, sep, arg = body.partition(":")
    if not sep:
        raise ProtocolError(f"{line!r}: missing ':'")

    if head in SERVO_CMDS:
        if not _ANGLE_RE.fullmatch(arg) or int(arg) > 180:
            raise ProtocolError(f"{line!r}: angle must be 0-180")
        return Command("servo", head, angle=int(arg))

    if head == "LED":
        if not _HEX_RE.fullmatch(arg):
            raise ProtocolError(f"{line!r}: color must be uppercase RRGGBB")
        return Command("led", "LED", color=arg)

    if head == "FX":
        name, space, color = arg.partition(" ")
        if name not in FX_NAMES:
            raise ProtocolError(f"{line!r}: unknown FX {name!r}")
        if name in FX_WITH_COLOR:
            if not space or not _HEX_RE.fullmatch(color):
                raise ProtocolError(f"{line!r}: FX:{name} needs ' RRGGBB'")
            return Command("fx", name, color=color)
        if space:
            raise ProtocolError(f"{line!r}: FX:{name} takes no argument")
        return Command("fx", name)

    raise ProtocolError(f"{line!r}: unknown command {head!r}")

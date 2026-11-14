"""Load config/*.yaml and content/<theme>/character.yaml into dataclasses.

Every key is required; anything missing or the wrong type raises ConfigError
naming the file and key path.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from puppet.events import EVENT_NAMES
from puppet.output import protocol


class ConfigError(Exception):
    pass


# ---------------------------------------------------------------- dataclasses

@dataclass(frozen=True)
class AppConfig:
    theme: str
    backend: str
    log_dir: Path
    recent_lines: int


@dataclass(frozen=True)
class SerialConfig:
    port: str
    baud: int
    ready_timeout_s: float


@dataclass(frozen=True)
class OutputConfig:
    rate_hz: float
    min_change_deg: int
    resend_s: float


@dataclass(frozen=True)
class ServoConfig:
    cmd: str
    rest: int
    min: int
    max: int
    invert: bool = False


@dataclass(frozen=True)
class HardwareConfig:
    serial: SerialConfig
    output: OutputConfig
    servos: dict[str, ServoConfig]


@dataclass(frozen=True)
class CameraConfig:
    source: int | str
    width: int
    height: int
    mirror_display: bool


@dataclass(frozen=True)
class PoseConfig:
    model: Path
    num_poses: int
    min_visibility: float


@dataclass(frozen=True)
class PresenceConfig:
    arrive_seconds: float
    center_band: tuple[float, float]
    leave_seconds: float
    linger_seconds: float


@dataclass(frozen=True)
class TrackingConfig:
    match_distance: float
    lost_seconds: float
    switch_margin: float
    switch_seconds: float
    center_weight: float


@dataclass(frozen=True)
class WaveConfig:
    window_s: float
    min_reversals: int
    min_amplitude: float
    cooldown_s: float


@dataclass(frozen=True)
class ArmsUpConfig:
    head_top_offset: float
    hold_s: float
    cooldown_s: float


@dataclass(frozen=True)
class TooCloseConfig:
    shoulder_width_frac: float
    hold_s: float
    cooldown_s: float


@dataclass(frozen=True)
class GesturesConfig:
    wave: WaveConfig
    arms_up: ArmsUpConfig
    too_close: TooCloseConfig


@dataclass(frozen=True)
class VisionConfig:
    camera: CameraConfig
    pose: PoseConfig
    tracking: TrackingConfig
    presence: PresenceConfig
    gestures: GesturesConfig


@dataclass(frozen=True)
class LedAction:
    color: str  # RRGGBB, resolved from the character's colors table


@dataclass(frozen=True)
class ServoAction:
    channel: str
    pos: float


@dataclass(frozen=True)
class FxAction:
    name: str
    color: str | None  # RRGGBB


Action = LedAction | ServoAction | FxAction


@dataclass(frozen=True)
class Reaction:
    actions: tuple[Action, ...]
    hold_s: float


@dataclass(frozen=True)
class CharacterConfig:
    name: str
    colors: dict[str, str]
    reactions: dict[str, Reaction]


@dataclass(frozen=True)
class Config:
    root: Path
    app: AppConfig
    hardware: HardwareConfig
    vision: VisionConfig
    character: CharacterConfig


# ---------------------------------------------------------------- helpers

def _label(where: str, key: str) -> str:
    """'vision.yaml:' + 'camera' -> 'vision.yaml: camera'; 'vision.yaml: camera' + 'width' -> '...camera.width'."""
    return f"{where} {key}" if where.endswith(":") else f"{where}.{key}"


def _sub(d: dict, key: str, where: str) -> tuple[dict, str]:
    """Return a nested mapping and its path label."""
    return _get(d, key, dict, where), _label(where, key)


def _get(d: Any, key: str, kind: type, where: str) -> Any:
    label = _label(where, key)
    if not isinstance(d, dict):
        raise ConfigError(f"{where} must be a mapping")
    if key not in d:
        raise ConfigError(f"{label} is missing")
    value = d[key]
    if kind is float and isinstance(value, int) and not isinstance(value, bool):
        value = float(value)
    ok = isinstance(value, kind) and not (isinstance(value, bool) and kind is not bool)
    if not ok:
        raise ConfigError(f"{label} must be {kind.__name__}, got {value!r}")
    return value


def _num(d: dict, key: str, where: str, lo: float | None = None, hi: float | None = None) -> float:
    v = _get(d, key, float, where)
    _check_range(v, key, where, lo, hi)
    return v


def _int(d: dict, key: str, where: str, lo: int | None = None, hi: int | None = None) -> int:
    v = _get(d, key, int, where)
    _check_range(v, key, where, lo, hi)
    return v


def _check_range(v: float, key: str, where: str, lo: float | None, hi: float | None) -> None:
    label = _label(where, key)
    if lo is not None and v < lo:
        raise ConfigError(f"{label} must be >= {lo}, got {v}")
    if hi is not None and v > hi:
        raise ConfigError(f"{label} must be <= {hi}, got {v}")


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        raise ConfigError(f"{path}: file not found")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ConfigError(f"{path}: invalid YAML: {e}") from e
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: top level must be a mapping")
    return data


def _color(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise ConfigError(f"{label} must be a quoted RRGGBB string, got {value!r}")
    try:
        return protocol.normalize_color(value)
    except protocol.ProtocolError as e:
        raise ConfigError(f"{label}: {e}") from e


# ---------------------------------------------------------------- loaders

def load_app(path: Path, root: Path) -> AppConfig:
    d, w = _read_yaml(path), f"{path.name}:"
    backend = _get(d, "backend", str, w)
    if backend not in ("mock", "serial"):
        raise ConfigError(f"{_label(w, 'backend')} must be 'mock' or 'serial', got {backend!r}")
    return AppConfig(
        theme=_get(d, "theme", str, w),
        backend=backend,
        log_dir=root / _get(d, "log_dir", str, w),
        recent_lines=_int(d, "recent_lines", w, lo=1),
    )


def load_hardware(path: Path) -> HardwareConfig:
    d, w = _read_yaml(path), f"{path.name}:"
    s, sw = _sub(d, "serial", w)
    o, ow = _sub(d, "output", w)
    servos_d, svw = _sub(d, "servos", w)
    if not servos_d:
        raise ConfigError(f"{svw} must define at least one servo")

    servos: dict[str, ServoConfig] = {}
    for name in servos_d:
        sd, sdw = _sub(servos_d, name, svw)
        cmd = _get(sd, "cmd", str, sdw)
        if cmd not in protocol.SERVO_CMDS:
            raise ConfigError(f"{_label(sdw, 'cmd')} must be one of {protocol.SERVO_CMDS}, got {cmd!r}")
        servo = ServoConfig(
            cmd=cmd,
            rest=_int(sd, "rest", sdw, 0, 180),
            min=_int(sd, "min", sdw, 0, 180),
            max=_int(sd, "max", sdw, 0, 180),
            invert=_get(sd, "invert", bool, sdw) if "invert" in sd else False,
        )
        if not servo.min <= servo.rest <= servo.max:
            raise ConfigError(f"{sdw}: need min <= rest <= max, got {servo.min}/{servo.rest}/{servo.max}")
        servos[name] = servo
    cmds = [sv.cmd for sv in servos.values()]
    if len(set(cmds)) != len(cmds):
        raise ConfigError(f"{svw}: two servos share the same cmd")

    return HardwareConfig(
        serial=SerialConfig(
            port=_get(s, "port", str, sw),
            baud=_int(s, "baud", sw, lo=1),
            ready_timeout_s=_num(s, "ready_timeout_s", sw, lo=0),
        ),
        output=OutputConfig(
            rate_hz=_num(o, "rate_hz", ow, lo=1, hi=1000),
            min_change_deg=_int(o, "min_change_deg", ow, lo=0, hi=180),
            resend_s=_num(o, "resend_s", ow, lo=0.1),
        ),
        servos=servos,
    )


def load_vision(path: Path, root: Path) -> VisionConfig:
    d, w = _read_yaml(path), f"{path.name}:"
    c, cw = _sub(d, "camera", w)
    p, pw = _sub(d, "pose", w)
    tr, trw = _sub(d, "tracking", w)
    pr, prw = _sub(d, "presence", w)
    g, gw = _sub(d, "gestures", w)
    wv, wvw = _sub(g, "wave", gw)
    au, auw = _sub(g, "arms_up", gw)
    tc, tcw = _sub(g, "too_close", gw)

    source = c.get("source")
    if not isinstance(source, (int, str)) or isinstance(source, bool):
        raise ConfigError(f"{_label(cw, 'source')} must be a webcam index or a video path, got {source!r}")

    band = pr.get("center_band")
    if (not isinstance(band, list) or len(band) != 2
            or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in band)
            or not 0 <= band[0] < band[1] <= 1):
        raise ConfigError(f"{_label(prw, 'center_band')} must be [lo, hi] with 0 <= lo < hi <= 1, got {band!r}")

    return VisionConfig(
        camera=CameraConfig(
            source=source,
            width=_int(c, "width", cw, lo=1),
            height=_int(c, "height", cw, lo=1),
            mirror_display=_get(c, "mirror_display", bool, cw),
        ),
        pose=PoseConfig(
            model=root / _get(p, "model", str, pw),
            num_poses=_int(p, "num_poses", pw, lo=1),
            min_visibility=_num(p, "min_visibility", pw, 0, 1),
        ),
        tracking=TrackingConfig(
            match_distance=_num(tr, "match_distance", trw, lo=0),
            lost_seconds=_num(tr, "lost_seconds", trw, lo=0),
            switch_margin=_num(tr, "switch_margin", trw, lo=1),
            switch_seconds=_num(tr, "switch_seconds", trw, lo=0),
            center_weight=_num(tr, "center_weight", trw, 0, 1),
        ),
        presence=PresenceConfig(
            arrive_seconds=_num(pr, "arrive_seconds", prw, lo=0),
            center_band=(float(band[0]), float(band[1])),
            leave_seconds=_num(pr, "leave_seconds", prw, lo=0),
            linger_seconds=_num(pr, "linger_seconds", prw, lo=0),
        ),
        gestures=GesturesConfig(
            wave=WaveConfig(
                window_s=_num(wv, "window_s", wvw, lo=0),
                min_reversals=_int(wv, "min_reversals", wvw, lo=1),
                min_amplitude=_num(wv, "min_amplitude", wvw, lo=0),
                cooldown_s=_num(wv, "cooldown_s", wvw, lo=0),
            ),
            arms_up=ArmsUpConfig(
                head_top_offset=_num(au, "head_top_offset", auw),
                hold_s=_num(au, "hold_s", auw, lo=0),
                cooldown_s=_num(au, "cooldown_s", auw, lo=0),
            ),
            too_close=TooCloseConfig(
                shoulder_width_frac=_num(tc, "shoulder_width_frac", tcw, 0, 1),
                hold_s=_num(tc, "hold_s", tcw, lo=0),
                cooldown_s=_num(tc, "cooldown_s", tcw, lo=0),
            ),
        ),
    )


def load_character(path: Path, channels: set[str]) -> CharacterConfig:
    d, w = _read_yaml(path), f"{path.parent.name}/{path.name}:"
    colors_d, cw = _sub(d, "colors", w)
    colors = {name: _color(v, _label(cw, name)) for name, v in colors_d.items()}

    def color_ref(value: Any, label: str) -> str:
        if value not in colors:
            raise ConfigError(f"{label}: unknown color {value!r}; known: {sorted(colors)}")
        return colors[value]

    reactions_d, rw = _sub(d, "reactions", w)
    reactions: dict[str, Reaction] = {}
    for event, rd in reactions_d.items():
        ew = _label(rw, event)
        if event not in EVENT_NAMES:
            raise ConfigError(f"{ew}: unknown event; known: {list(EVENT_NAMES)}")
        actions_raw = _get(rd, "actions", list, ew)
        actions: list[Action] = []
        for i, a in enumerate(actions_raw):
            aw = f"{ew}.actions[{i}]"
            if not isinstance(a, dict):
                raise ConfigError(f"{aw} must be a mapping")
            if "led" in a:
                actions.append(LedAction(color_ref(a["led"], f"{aw}.led")))
            elif "servo" in a:
                ch = _get(a, "servo", str, aw)
                if ch not in channels:
                    raise ConfigError(f"{aw}.servo: unknown channel {ch!r}; hardware.yaml has {sorted(channels)}")
                actions.append(ServoAction(ch, _num(a, "pos", aw, 0, 1)))
            elif "fx" in a:
                name = _get(a, "fx", str, aw)
                if name not in protocol.FX_NAMES:
                    raise ConfigError(f"{aw}.fx must be one of {protocol.FX_NAMES}, got {name!r}")
                needs_color = name in protocol.FX_WITH_COLOR
                if needs_color != ("color" in a):
                    raise ConfigError(f"{aw}: FX {name} {'needs' if needs_color else 'takes no'} color")
                color = color_ref(a["color"], f"{aw}.color") if needs_color else None
                actions.append(FxAction(name, color))
            else:
                raise ConfigError(f"{aw} must have one of: led, servo, fx")
        reactions[event] = Reaction(tuple(actions), _num(rd, "hold_s", ew, lo=0))

    return CharacterConfig(name=_get(d, "name", str, w), colors=colors, reactions=reactions)


def update_servo_value(path: Path, servo: str, key: str, value: int) -> HardwareConfig:
    """Set servos.<servo>.<key> in hardware.yaml in place, keeping comments and layout.

    Only handles the one-line `name: {cmd: HEAD, rest: 90, ...}` style the file
    uses. The result is re-validated; on failure the file is left unchanged.
    """
    original = path.read_bytes().decode("utf-8")  # bytes: keep the file's line endings
    m = re.search(rf"^([ \t]+{re.escape(servo)}:[ \t]*\{{)([^}}\n]*)\}}", original, re.M)
    if m is None:
        raise ConfigError(f"{path.name}: no one-line `{servo}: {{...}}` entry under servos to edit")
    body, n = re.subn(rf"(\b{re.escape(key)}:[ \t]*)-?\d+", rf"\g<1>{value}", m.group(2))
    if n != 1:
        raise ConfigError(f"{path.name}: servos.{servo} has no numeric {key!r} to edit")
    path.write_bytes((original[:m.start(2)] + body + original[m.end(2):]).encode("utf-8"))
    try:
        return load_hardware(path)
    except ConfigError:
        path.write_bytes(original.encode("utf-8"))
        raise


def default_root() -> Path:
    """Project root: the current directory if it has config/, else the repo this file lives in."""
    cwd = Path.cwd()
    if (cwd / "config" / "app.yaml").exists():
        return cwd
    return Path(__file__).resolve().parents[2]


def load_config(root: Path | None = None) -> Config:
    root = root or default_root()
    app = load_app(root / "config" / "app.yaml", root)
    hardware = load_hardware(root / "config" / "hardware.yaml")
    vision = load_vision(root / "config" / "vision.yaml", root)
    character = load_character(root / "content" / app.theme / "character.yaml", set(hardware.servos))
    return Config(root=root, app=app, hardware=hardware, vision=vision, character=character)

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

from puppet.events import ARMS_UP, TOO_CLOSE, WAVE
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
    max_speed_dps: float


@dataclass(frozen=True)
class ServoConfig:
    cmd: str
    rest: int
    min: int
    max: int
    invert: bool = False


@dataclass(frozen=True)
class HeadConfig:
    """The head hangs from two strings, one per ear, each on its own servo.

    Content animates the virtual channels `head` (pitch, 0..1) and `tilt`
    (-1..1, 0 = level); the rig mixes them into the two ear servos.
    """

    left_ear: str      # servo channel pulling Ulric's left ear
    right_ear: str
    tilt_range: float  # tilt +-1.0 moves the ears this far apart (normalized), each way


# Virtual channels content animates when hardware.yaml has a `head:` section.
HEAD_CHANNEL = "head"
TILT_CHANNEL = "tilt"   # -1.0..1.0; positive looks toward Ulric's left (left ear higher)


@dataclass(frozen=True)
class HardwareConfig:
    serial: SerialConfig
    output: OutputConfig
    servos: dict[str, ServoConfig]
    head: HeadConfig | None = None  # None: no ear mixing; content drives servos directly

    @property
    def channels(self) -> tuple[str, ...]:
        """Channels content can animate: each servo, except that the ears become head + tilt."""
        if self.head is None:
            return tuple(self.servos)
        ears = (self.head.left_ear, self.head.right_ear)
        return (*(ch for ch in self.servos if ch not in ears), HEAD_CHANNEL, TILT_CHANNEL)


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
class Line:
    text: str
    file: Path | None  # WAV in content/<theme>/audio/; None = silent stand-in


@dataclass(frozen=True)
class Motion:
    tracks: dict[str, tuple[tuple[float, float], ...]]  # channel -> ((seconds, pos), ...)
    loop: bool = False

    @property
    def duration(self) -> float:
        return max((keys[-1][0] for keys in self.tracks.values()), default=0.0)


@dataclass(frozen=True)
class Fx:
    name: str
    color: str | None  # RRGGBB


@dataclass(frozen=True)
class Situation:
    """One beat of the show: a line, a motion and lights, played together."""

    lines: tuple[Line, ...]
    motion: str | None
    led: str | None  # RRGGBB, set when it starts
    fx: Fx | None    # started after led
    then: str | None  # situation that follows straight on (e.g. spell -> spell_fail)


@dataclass(frozen=True)
class Stance:
    """What Ulric does between situations."""

    pose: dict[str, float]
    loop: str | None  # motion played on repeat over the pose
    led: str          # RRGGBB


@dataclass(frozen=True)
class React:
    situation: str
    interrupts: tuple[str, ...]  # show states it may cut short besides watching


@dataclass(frozen=True)
class MimicConfig:
    chance: float                          # per visit
    wait_s: tuple[float, float]            # time watching before it starts
    duration_s: float                      # longest it runs
    still_s: float                         # ends after the guest's arms are still this long
    still_threshold_sw: float              # wrist movement (shoulder widths) that counts as moving
    mirror: bool                           # Ulric's left arm copies the guest's right, like a mirror
    left_arm: str                          # Ulric's left-arm channel
    right_arm: str
    wrist_range_sw: tuple[float, float]    # wrist below shoulder (shoulder widths) -> arm 0.0, -> arm 1.0
    smoothing_s: float
    start: str | None                      # situation played as it begins
    end: str | None                        # situation played when it ends


@dataclass(frozen=True)
class ShowConfig:
    idle: Stance
    watching: Stance
    extras: tuple[str, ...]  # show states picked at random while a guest waits
    extra_gap_s: tuple[float, float]
    reacts: dict[str, React]  # gesture event -> reaction
    jaw_channel: str
    jaw_threshold: float
    mimic: MimicConfig | None = None  # None: no mimic mode


@dataclass(frozen=True)
class CharacterConfig:
    name: str
    colors: dict[str, str]
    motions: dict[str, Motion]
    situations: dict[str, Situation]
    show: ShowConfig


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

    head = None
    if "head" in d:
        h, hw = _sub(d, "head", w)
        ears = []
        for key in ("left_ear", "right_ear"):
            ear = _get(h, key, str, hw)
            if ear not in servos:
                raise ConfigError(f"{_label(hw, key)}: unknown servo {ear!r}; servos has {sorted(servos)}")
            ears.append(ear)
        if ears[0] == ears[1]:
            raise ConfigError(f"{hw}: left_ear and right_ear must be different servos")
        for name in (HEAD_CHANNEL, TILT_CHANNEL):
            if name in servos:
                raise ConfigError(f"{svw}: {name!r} is the head's mixed channel, so no servo can be named that")
        head = HeadConfig(ears[0], ears[1], _num(h, "tilt_range", hw, 0, 0.5))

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
            max_speed_dps=_num(o, "max_speed_dps", ow, lo=1),
        ),
        servos=servos,
        head=head,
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


# Situations the show always plays; extras and reactions name their own.
REQUIRED_SITUATIONS = ("notice", "safety", "farewell")
EXTRA_STATES = ("story", "spell", "tip")  # show states that can be extras (each plays the situation of the same name)
INTERRUPTIBLE_STATES = (*EXTRA_STATES, "mimic")  # states a reaction may list in `interrupts`
GESTURE_EVENTS = (WAVE, ARMS_UP, TOO_CLOSE)


def load_character(path: Path, channels: set[str]) -> CharacterConfig:
    """Load content/<theme>/character.yaml. Audio files live in its audio/ folder."""
    d, w = _read_yaml(path), f"{path.parent.name}/{path.name}:"
    audio_dir = path.parent / "audio"

    colors_d, cw = _sub(d, "colors", w)
    colors = {name: _color(v, _label(cw, name)) for name, v in colors_d.items()}

    def color_ref(value: Any, label: str) -> str:
        if value not in colors:
            raise ConfigError(f"{label}: unknown color {value!r}; known: {sorted(colors)}")
        return colors[value]

    show_d, shw = _sub(d, "show", w)
    jaw_d, jw = _sub(show_d, "jaw", shw)
    jaw = _get(jaw_d, "channel", str, jw)
    if jaw not in channels:
        raise ConfigError(f"{_label(jw, 'channel')}: unknown channel {jaw!r}; hardware.yaml has {sorted(channels)}")

    def channel_ref(ch: Any, label: str) -> str:
        if ch == jaw:
            raise ConfigError(f"{label}: {jaw!r} follows the audio and can't be animated")
        if ch not in channels:
            raise ConfigError(f"{label}: unknown channel {ch!r}; hardware.yaml has {sorted(channels)}")
        return ch

    def pos_min(ch: str) -> float:
        """Lowest position a channel takes: tilt goes both ways from level, everything else 0..1."""
        return -1.0 if ch == TILT_CHANNEL else 0.0

    motions_d, mw = _sub(d, "motions", w)
    motions: dict[str, Motion] = {}
    for name, md in motions_d.items():
        mdw = _label(mw, name)
        if not isinstance(md, dict):
            raise ConfigError(f"{mdw} must be a mapping")
        tracks: dict[str, tuple[tuple[float, float], ...]] = {}
        for ch, keys in md.items():
            if ch == "loop":
                continue
            kw = _label(mdw, str(ch))
            channel_ref(ch, kw)
            if not isinstance(keys, list) or not keys:
                raise ConfigError(f"{kw} must be a list of [seconds, position] keyframes")
            parsed: list[tuple[float, float]] = []
            for i, k in enumerate(keys):
                if (not isinstance(k, list) or len(k) != 2
                        or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in k)):
                    raise ConfigError(f"{kw}[{i}] must be [seconds, position], got {k!r}")
                t, pos = float(k[0]), float(k[1])
                lo = pos_min(ch)
                if not lo <= pos <= 1:
                    raise ConfigError(f"{kw}[{i}]: position must be {lo:.1f}-1.0, got {pos}")
                if (i == 0 and t != 0) or (parsed and t < parsed[-1][0]):
                    raise ConfigError(f"{kw}[{i}]: times must start at 0 and never go backwards")
                parsed.append((t, pos))
            tracks[ch] = tuple(parsed)
        if not tracks:
            raise ConfigError(f"{mdw} must animate at least one channel")
        motions[name] = Motion(tracks, _get(md, "loop", bool, mdw) if "loop" in md else False)

    def motion_ref(value: Any, label: str) -> str:
        if value not in motions:
            raise ConfigError(f"{label}: unknown motion {value!r}; known: {sorted(motions)}")
        return value

    def fx_ref(value: Any, label: str) -> Fx:
        parts = value.split() if isinstance(value, str) else []
        if not parts or parts[0] not in protocol.FX_NAMES or len(parts) > 2:
            raise ConfigError(f"{label} must be one of {protocol.FX_NAMES} (FLASH takes a color), got {value!r}")
        needs_color = parts[0] in protocol.FX_WITH_COLOR
        if needs_color != (len(parts) == 2):
            raise ConfigError(f"{label}: FX {parts[0]} {'needs' if needs_color else 'takes no'} color")
        return Fx(parts[0], color_ref(parts[1], label) if needs_color else None)

    sits_d, sw = _sub(d, "situations", w)
    situations: dict[str, Situation] = {}
    for name, sd in sits_d.items():
        sdw = _label(sw, name)
        lines_raw = _get(sd, "lines", list, sdw)
        if not lines_raw:
            raise ConfigError(f"{_label(sdw, 'lines')} needs at least one line")
        lines = []
        for i, ld in enumerate(lines_raw):
            lw = f"{sdw}.lines[{i}]"
            if isinstance(ld, str):
                lines.append(Line(ld, None))
            elif isinstance(ld, dict):
                lines.append(Line(_get(ld, "text", str, lw), audio_dir / _get(ld, "file", str, lw)))
            else:
                raise ConfigError(f"{lw} must be text or {{text: ..., file: ...}}")
        situations[name] = Situation(
            lines=tuple(lines),
            motion=motion_ref(sd["motion"], _label(sdw, "motion")) if "motion" in sd else None,
            led=color_ref(sd["led"], _label(sdw, "led")) if "led" in sd else None,
            fx=fx_ref(sd["fx"], _label(sdw, "fx")) if "fx" in sd else None,
            then=_get(sd, "then", str, sdw) if "then" in sd else None,
        )

    def situation_ref(value: Any, label: str) -> str:
        if value not in situations:
            raise ConfigError(f"{label}: unknown situation {value!r}; known: {sorted(situations)}")
        return value

    for name in REQUIRED_SITUATIONS:
        situation_ref(name, f"{sw} (required)")
    for name, sit in situations.items():
        seen = {name}
        while sit.then is not None:
            situation_ref(sit.then, _label(_label(sw, name), "then"))
            if sit.then in seen:
                raise ConfigError(f"{_label(sw, name)}: 'then' chain loops back to {sit.then!r}")
            seen.add(sit.then)
            sit = situations[sit.then]

    def stance(key: str) -> Stance:
        sd, sdw = _sub(show_d, key, shw)
        pose_d, pw = _sub(sd, "pose", sdw)
        pose = {channel_ref(ch, _label(pw, str(ch))): _num(pose_d, ch, pw, pos_min(ch), 1) for ch in pose_d}
        loop = motion_ref(sd["loop"], _label(sdw, "loop")) if "loop" in sd else None
        return Stance(pose, loop, color_ref(_get(sd, "led", str, sdw), _label(sdw, "led")))

    extras = tuple(_get(show_d, "extras", list, shw))
    for x in extras:
        if x not in EXTRA_STATES:
            raise ConfigError(f"{_label(shw, 'extras')}: {x!r} isn't an extra; choose from {list(EXTRA_STATES)}")
        situation_ref(x, _label(shw, "extras"))
    gap = _get(show_d, "extra_gap_s", list, shw)
    if (len(gap) != 2 or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in gap)
            or not 0 <= gap[0] <= gap[1]):
        raise ConfigError(f"{_label(shw, 'extra_gap_s')} must be [min, max] seconds, got {gap!r}")

    reacts_d, rw = _sub(show_d, "reacts", shw)
    reacts: dict[str, React] = {}
    for event, rd in reacts_d.items():
        ew = _label(rw, event)
        if event not in GESTURE_EVENTS:
            raise ConfigError(f"{ew}: only gestures can trigger reactions: {list(GESTURE_EVENTS)}")
        interrupts = tuple(_get(rd, "interrupts", list, ew)) if "interrupts" in rd else ()
        for s in interrupts:
            if s not in INTERRUPTIBLE_STATES:
                raise ConfigError(f"{_label(ew, 'interrupts')}: can only interrupt {list(INTERRUPTIBLE_STATES)}, got {s!r}")
        reacts[event] = React(situation_ref(_get(rd, "situation", str, ew), _label(ew, "situation")), interrupts)

    def num_pair(dd: dict, key: str, where: str) -> tuple[float, float]:
        v = _get(dd, key, list, where)
        if len(v) != 2 or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
            raise ConfigError(f"{_label(where, key)} must be [a, b], got {v!r}")
        return float(v[0]), float(v[1])

    mimic = None
    if "mimic" in show_d:
        md, mw = _sub(show_d, "mimic", shw)
        wait = num_pair(md, "wait_s", mw)
        if not 0 <= wait[0] <= wait[1]:
            raise ConfigError(f"{_label(mw, 'wait_s')} must be [min, max] seconds, got {list(wait)}")
        wrist = num_pair(md, "wrist_range_sw", mw)
        if wrist[0] <= wrist[1]:
            raise ConfigError(f"{_label(mw, 'wrist_range_sw')}: the arm-down value must be larger "
                              f"(lower on screen) than the arm-up value, got {list(wrist)}")
        mimic = MimicConfig(
            chance=_num(md, "chance", mw, 0, 1),
            wait_s=wait,
            duration_s=_num(md, "duration_s", mw, lo=0.1),
            still_s=_num(md, "still_s", mw, lo=0.1),
            still_threshold_sw=_num(md, "still_threshold_sw", mw, lo=0),
            mirror=_get(md, "mirror", bool, mw),
            left_arm=channel_ref(_get(md, "left_arm", str, mw), _label(mw, "left_arm")),
            right_arm=channel_ref(_get(md, "right_arm", str, mw), _label(mw, "right_arm")),
            wrist_range_sw=wrist,
            smoothing_s=_num(md, "smoothing_s", mw, lo=0),
            start=situation_ref(md["start"], _label(mw, "start")) if "start" in md else None,
            end=situation_ref(md["end"], _label(mw, "end")) if "end" in md else None,
        )

    return CharacterConfig(
        name=_get(d, "name", str, w),
        colors=colors,
        motions=motions,
        situations=situations,
        show=ShowConfig(
            idle=stance("idle"),
            watching=stance("watching"),
            extras=extras,
            extra_gap_s=(float(gap[0]), float(gap[1])),
            reacts=reacts,
            jaw_channel=jaw,
            jaw_threshold=_num(jaw_d, "threshold", jw, 0, 1),
            mimic=mimic,
        ),
    )


def update_servo_value(path: Path, servo: str, key: str, value: int) -> HardwareConfig:
    """Set servos.<servo>.<key> in hardware.yaml in place, keeping comments and layout.

    Only handles the one-line `name: {cmd: LEAR, rest: 90, ...}` style the file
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
    character = load_character(root / "content" / app.theme / "character.yaml", set(hardware.channels))
    return Config(root=root, app=app, hardware=hardware, vision=vision, character=character)

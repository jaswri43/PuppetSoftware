"""Synthetic PoseFrame builders. Square frame (aspect 1) unless stated."""

from __future__ import annotations

from pathlib import Path

import pytest

from puppet.config import (
    ArmsUpConfig,
    GesturesConfig,
    HeadConfig,
    PresenceConfig,
    ServoConfig,
    TooCloseConfig,
    TrackingConfig,
    WaveConfig,
)
from puppet.vision.pose import PoseFrame

Point = tuple[float, float]


def make_pose(
    t: float,
    *,
    cx: float = 0.5,
    sw: float = 0.2,
    shoulder_y: float = 0.5,
    left_wrist: Point | None = None,
    right_wrist: Point | None = None,
    left_elbow: Point | None = None,
    right_elbow: Point | None = None,
    hidden: tuple[str, ...] = (),
    aspect: float = 1.0,
) -> PoseFrame:
    """A standing guest with arms hanging down unless overridden.

    Subject's left shoulder is at larger x (unmirrored camera view).
    """
    ls, rs = (cx + sw / 2, shoulder_y), (cx - sw / 2, shoulder_y)
    points = {
        "nose": (cx, shoulder_y - 0.15),
        "left_shoulder": ls,
        "right_shoulder": rs,
        "left_elbow": left_elbow or (ls[0], shoulder_y + 0.15),
        "right_elbow": right_elbow or (rs[0], shoulder_y + 0.15),
        "left_wrist": left_wrist or (ls[0], shoulder_y + 0.3),
        "right_wrist": right_wrist or (rs[0], shoulder_y + 0.3),
    }
    full = {n: (x, y, 0.0 if n in hidden else 0.99) for n, (x, y) in points.items()}
    return PoseFrame.from_points(t, full, aspect, min_visibility=0.5)


def frames(start: float, stop: float, fps: float = 30.0):
    """Timestamps from start (inclusive) to stop (exclusive), computed without drift."""
    n = 0
    while (t := start + n / fps) < stop - 1e-9:
        yield t
        n += 1


@pytest.fixture
def presence_cfg() -> PresenceConfig:
    return PresenceConfig(arrive_seconds=1.0, center_band=(0.25, 0.75), leave_seconds=2.0, linger_seconds=8.0)


@pytest.fixture
def tracking_cfg() -> TrackingConfig:
    return TrackingConfig(
        match_distance=0.75, lost_seconds=0.5, switch_margin=1.25, switch_seconds=0.5, center_weight=0.5
    )


@pytest.fixture
def gestures_cfg() -> GesturesConfig:
    return GesturesConfig(
        wave=WaveConfig(window_s=1.5, min_reversals=2, min_amplitude=0.25, cooldown_s=3.0),
        arms_up=ArmsUpConfig(head_top_offset=0.5, hold_s=0.3, cooldown_s=4.0),
        too_close=TooCloseConfig(shoulder_width_frac=0.45, hold_s=0.5, cooldown_s=5.0),
    )


@pytest.fixture
def servos() -> dict[str, ServoConfig]:
    return {
        "lear": ServoConfig("LEAR", rest=90, min=60, max=130),
        "rear": ServoConfig("REAR", rest=90, min=50, max=90, invert=True),  # mounted mirrored
        "larm": ServoConfig("LARM", rest=20, min=10, max=150),
        "rarm": ServoConfig("RARM", rest=20, min=10, max=150),
        "jaw": ServoConfig("JAW", rest=90, min=80, max=120, invert=True),
    }


@pytest.fixture
def head() -> HeadConfig:
    return HeadConfig(left_ear="lear", right_ear="rear", tilt_range=0.25)


@pytest.fixture
def project_root() -> Path:
    return Path(__file__).resolve().parents[1]

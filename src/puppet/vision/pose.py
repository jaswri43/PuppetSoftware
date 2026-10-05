"""Pose detection and our own PoseFrame model.

This is the only module that touches mediapipe (imported lazily inside
PoseDetector so tests and tools don't need it).

Coordinates are MediaPipe-normalized and unmirrored: x in [0, 1] of frame
width, y in [0, 1] of frame height, y increasing downward. Lengths such as
shoulder_width are in frame-width units; convert to height units with
`aspect` (width / height).
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Protocol

import cv2
import numpy as np

log = logging.getLogger(__name__)

LANDMARK_NAMES = (
    "nose", "left_eye_inner", "left_eye", "left_eye_outer",
    "right_eye_inner", "right_eye", "right_eye_outer", "left_ear", "right_ear",
    "mouth_left", "mouth_right", "left_shoulder", "right_shoulder",
    "left_elbow", "right_elbow", "left_wrist", "right_wrist",
    "left_pinky", "right_pinky", "left_index", "right_index",
    "left_thumb", "right_thumb", "left_hip", "right_hip",
    "left_knee", "right_knee", "left_ankle", "right_ankle",
    "left_heel", "right_heel", "left_foot_index", "right_foot_index",
)

SKELETON = (
    ("left_ear", "left_eye"), ("left_eye", "nose"), ("nose", "right_eye"), ("right_eye", "right_ear"),
    ("left_shoulder", "right_shoulder"),
    ("left_shoulder", "left_elbow"), ("left_elbow", "left_wrist"),
    ("right_shoulder", "right_elbow"), ("right_elbow", "right_wrist"),
    ("left_shoulder", "left_hip"), ("right_shoulder", "right_hip"), ("left_hip", "right_hip"),
    ("left_hip", "left_knee"), ("left_knee", "left_ankle"),
    ("right_hip", "right_knee"), ("right_knee", "right_ankle"),
)


@dataclass(frozen=True)
class Landmark:
    x: float
    y: float
    visibility: float


@dataclass(frozen=True)
class PoseFrame:
    timestamp: float
    aspect: float                              # frame width / height
    landmarks: Mapping[str, Landmark]          # only landmarks >= min_visibility
    shoulder_mid: tuple[float, float] | None
    shoulder_width: float | None               # frame-width units

    @classmethod
    def from_points(
        cls,
        timestamp: float,
        points: Mapping[str, tuple[float, float, float]],
        aspect: float,
        min_visibility: float,
    ) -> PoseFrame:
        """Build from name -> (x, y, visibility), dropping low-visibility points."""
        lms = {n: Landmark(x, y, v) for n, (x, y, v) in points.items() if v >= min_visibility}
        ls, rs = lms.get("left_shoulder"), lms.get("right_shoulder")
        mid = width = None
        if ls and rs:
            mid = ((ls.x + rs.x) / 2, (ls.y + rs.y) / 2)
            width = math.hypot(ls.x - rs.x, (ls.y - rs.y) / aspect)
        return cls(timestamp, aspect, lms, mid, width)

    def get(self, name: str) -> Landmark | None:
        return self.landmarks.get(name)

    def head_top_y(self, offset: float) -> float | None:
        """Estimated top of head: nose y minus `offset` shoulder widths (in height units)."""
        nose = self.get("nose")
        if nose is None or not self.shoulder_width:
            return None
        return nose.y - offset * self.shoulder_width * self.aspect


def select_primary(poses: list[PoseFrame]) -> PoseFrame | None:
    """Primary guest = largest shoulder width (closest person). Poses without one rank last."""
    if not poses:
        return None
    return max(poses, key=lambda p: p.shoulder_width or 0.0)


class PoseDetector:
    """MediaPipe PoseLandmarker in VIDEO mode."""

    def __init__(self, model_path: Path, num_poses: int, min_visibility: float):
        if not model_path.exists():
            raise FileNotFoundError(
                f"pose model not found at {model_path}. Run: python tools/download_model.py"
            )
        import mediapipe as mp

        self._mp = mp
        options = mp.tasks.vision.PoseLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=str(model_path)),
            running_mode=mp.tasks.vision.RunningMode.VIDEO,
            num_poses=num_poses,
        )
        self._landmarker = mp.tasks.vision.PoseLandmarker.create_from_options(options)
        self._min_visibility = min_visibility
        self._last_ms = -1

    def detect(self, frame_bgr: np.ndarray, timestamp: float) -> list[PoseFrame]:
        # VIDEO mode requires strictly increasing integer-ms timestamps.
        ts_ms = max(int(timestamp * 1000), self._last_ms + 1)
        self._last_ms = ts_ms
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
        result = self._landmarker.detect_for_video(image, ts_ms)

        h, w = frame_bgr.shape[:2]
        poses = []
        for pose in result.pose_landmarks:
            points = {
                name: (lm.x, lm.y, lm.visibility if lm.visibility is not None else 0.0)
                for name, lm in zip(LANDMARK_NAMES, pose)
            }
            poses.append(PoseFrame.from_points(timestamp, points, w / h, self._min_visibility))
        return poses

    def close(self) -> None:
        self._landmarker.close()


@dataclass(frozen=True)
class VisionResult:
    seq: int
    timestamp: float
    frame: np.ndarray            # BGR, unmirrored
    poses: list[PoseFrame]
    primary: PoseFrame | None


class FrameSource(Protocol):
    is_file: bool

    def read(self) -> tuple[np.ndarray, float]: ...
    def release(self) -> None: ...


class VisionWorker(threading.Thread):
    """Capture + inference on a background thread.

    Every result is queued for the main thread's logic (so recorded clips
    give repeatable events even if the main loop is slower than inference),
    and the newest one is kept for display. Video files are paced to real time.
    """

    def __init__(self, camera: FrameSource, detector: PoseDetector, max_pending: int = 256):
        super().__init__(name="vision", daemon=True)
        self._camera = camera
        self._detector = detector
        self._lock = threading.Lock()
        self._pending: deque[VisionResult] = deque(maxlen=max_pending)
        self._latest: VisionResult | None = None
        self._stop_event = threading.Event()
        self.error: BaseException | None = None
        self.fps = 0.0

    def run(self) -> None:
        seq = 0
        pace_origin: tuple[float, float] | None = None  # (wall, video ts)
        last_wall = None
        try:
            while not self._stop_event.is_set():
                frame, ts = self._camera.read()
                if self._camera.is_file:
                    now = time.monotonic()
                    if pace_origin is None or ts < pace_origin[1]:
                        pace_origin = (now, ts)
                    delay = pace_origin[0] + (ts - pace_origin[1]) - now
                    if delay > 0:
                        time.sleep(delay)
                    elif delay < -0.5:  # inference slower than real time: re-anchor, don't burst later
                        pace_origin = (now, ts)
                poses = self._detector.detect(frame, ts)
                result = VisionResult(seq, ts, frame, poses, select_primary(poses))
                seq += 1
                with self._lock:
                    if len(self._pending) == self._pending.maxlen:
                        log.warning("vision results piling up; dropping oldest")
                    self._pending.append(result)
                    self._latest = result
                now = time.monotonic()
                if last_wall is not None and now > last_wall:
                    self.fps = 0.9 * self.fps + 0.1 / (now - last_wall)
                last_wall = now
        except BaseException as e:  # surfaced to the main thread via .error
            log.exception("vision worker crashed")
            self.error = e
        finally:
            self._camera.release()
            self._detector.close()

    def drain(self) -> list[VisionResult]:
        """All results produced since the last drain, oldest first."""
        with self._lock:
            out = list(self._pending)
            self._pending.clear()
        return out

    @property
    def latest(self) -> VisionResult | None:
        with self._lock:
            return self._latest

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        if self.is_alive():
            self.join(timeout)

"""Frame capture from a webcam or a looping video file."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import cv2
import numpy as np


class Camera:
    """Yields (frame_bgr, timestamp_s).

    Webcam timestamps come from time.monotonic(). Video files use their own
    timeline (frame index / fps) and loop forever; each loop continues the
    timeline, so timestamps always increase and runs are repeatable.
    """

    MAX_CONSECUTIVE_FAILURES = 30

    def __init__(self, source: int | str, width: int, height: int):
        self.is_file = isinstance(source, str) and not source.isdigit()
        if self.is_file:
            path = Path(source)
            if not path.exists():
                raise FileNotFoundError(f"video file not found: {path}")
            self._cap = cv2.VideoCapture(str(path))
        else:
            # On Windows the default backend (MSMF) can hang forever in native code
            # opening some webcams, where Ctrl+C can't interrupt it. DirectShow doesn't.
            api = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
            self._cap = cv2.VideoCapture(int(source), api)
            self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        if not self._cap.isOpened():
            raise RuntimeError(f"could not open video source {source!r}")

        fps = self._cap.get(cv2.CAP_PROP_FPS) if self.is_file else 0.0
        self._frame_dt = 1.0 / fps if fps and fps > 0 else 1.0 / 30
        self._frame_index = 0     # frames read this loop
        self._loop_offset = 0.0   # timeline seconds of all previous loops
        self._failures = 0

    def read(self) -> tuple[np.ndarray, float]:
        while True:
            ok, frame = self._cap.read()
            if ok:
                self._failures = 0
                break
            if self.is_file and self._frame_index > 0:
                self._loop_offset += self._frame_index * self._frame_dt
                self._frame_index = 0
                self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                continue
            self._failures += 1
            if self._failures >= self.MAX_CONSECUTIVE_FAILURES:
                raise RuntimeError("camera stopped delivering frames")
            time.sleep(0.01)

        if self.is_file:
            ts = self._loop_offset + self._frame_index * self._frame_dt
            self._frame_index += 1
        else:
            ts = time.monotonic()
        return frame, ts

    def release(self) -> None:
        self._cap.release()

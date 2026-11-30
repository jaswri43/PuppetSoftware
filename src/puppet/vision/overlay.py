"""Debug overlay window. Draws only; owns no logic.

Landmarks are unmirrored; when mirror is on, the frame and every x coordinate
are flipped here, at draw time.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Sequence

import cv2
import numpy as np

from puppet.config import ServoConfig, VisionConfig
from puppet.events import Event
from puppet.output.backends import RigState
from puppet.vision.gestures import GestureMetrics
from puppet.vision.pose import SKELETON, PoseFrame, VisionResult
from puppet.vision.presence import PresenceState

WINDOW_NAME = "puppet debug"
FONT = cv2.FONT_HERSHEY_SIMPLEX
WHITE = (255, 255, 255)
GREY = (150, 150, 150)
DIM = (90, 90, 90)
GREEN = (80, 220, 80)
YELLOW = (60, 220, 240)
RED = (60, 60, 230)
CYAN = (220, 200, 60)
EVENT_HIGHLIGHT_S = 1.0

PRESENCE_COLORS = {
    PresenceState.ABSENT: GREY,
    PresenceState.ARRIVING: YELLOW,
    PresenceState.PRESENT: GREEN,
}


@dataclass(frozen=True)
class OverlayData:
    result: VisionResult | None
    presence_state: PresenceState
    presence_time: float
    metrics: GestureMetrics
    events: Sequence[tuple[Event, float]]   # (event, time.monotonic() when handled), newest last
    rig: RigState
    show_state: str
    show_line: str | None   # line being said, shown as a subtitle
    serial_lines: Sequence[str]
    vision_fps: float
    loop_fps: float


class Overlay:
    def __init__(self, vision: VisionConfig, servos: dict[str, ServoConfig]):
        self.cfg = vision
        self.servos = servos
        self.mirror = vision.camera.mirror_display
        self.show_metrics = True
        self.last_key: str | None = None

    def show(self, d: OverlayData) -> bool:
        """Draw one frame and expose any mode hotkey in last_key."""
        cv2.imshow(WINDOW_NAME, self.render(d))
        if not self.handle_key(cv2.waitKey(1)):
            return False
        return cv2.getWindowProperty(WINDOW_NAME, cv2.WND_PROP_VISIBLE) >= 1

    def handle_key(self, key: int) -> bool:
        """Record a show hotkey, or handle one of the overlay display toggles."""
        key &= 0xFF
        self.last_key = None
        char = chr(key).lower() if key < 128 else ""
        if char == "q":
            self.last_key = "q"
        elif key in (10, 13):
            self.last_key = "enter"
        elif char and char in "12345678":
            self.last_key = char
        if char == "m":
            self.mirror = not self.mirror
        elif char == "d":
            self.show_metrics = not self.show_metrics
        return True

    # ------------------------------------------------------------ render

    def render(self, d: OverlayData) -> np.ndarray:
        if d.result is None:
            img = np.zeros((self.cfg.camera.height, self.cfg.camera.width, 3), np.uint8)
            _text(img, "waiting for camera...", 20, 40, WHITE, 0.8)
            return img

        img = d.result.frame.copy()
        if self.mirror:
            img = cv2.flip(img, 1)
        self._w, self._h = img.shape[1], img.shape[0]

        self._draw_center_band(img)
        for pose in d.result.poses:
            if pose is not d.result.primary:
                self._draw_pose(img, pose, DIM, 1)
        if d.result.primary is not None:
            self._draw_pose(img, d.result.primary, GREEN, 2)
            self._draw_primary_guides(img, d.result.primary)
        self._draw_too_close(img, d.result.primary)

        self._draw_status_panel(img, d)
        self._draw_rig_panel(img, d.rig)
        self._draw_serial_panel(img, d.serial_lines)
        self._draw_subtitle(img, d.show_line)
        _text(img, "q rest  Enter show  1-3 scenes  4 sleep  5 puppet  6 sliders  m mirror  d stats",
              10, self._h - 10, GREY, 0.45)
        return img

    def _px(self, x: float, y: float) -> tuple[int, int]:
        if self.mirror:
            x = 1.0 - x
        return int(x * self._w), int(y * self._h)

    def _draw_center_band(self, img: np.ndarray) -> None:
        for bx in self.cfg.presence.center_band:
            x, _ = self._px(bx, 0)
            cv2.line(img, (x, 0), (x, self._h), CYAN, 1)

    def _draw_pose(self, img: np.ndarray, pose: PoseFrame, color: tuple, thickness: int) -> None:
        for a, b in SKELETON:
            la, lb = pose.get(a), pose.get(b)
            if la and lb:
                cv2.line(img, self._px(la.x, la.y), self._px(lb.x, lb.y), color, thickness)
        for lm in pose.landmarks.values():
            cv2.circle(img, self._px(lm.x, lm.y), 2 + thickness, color, -1)

    def _draw_primary_guides(self, img: np.ndarray, pose: PoseFrame) -> None:
        head_top = pose.head_top_y(self.cfg.gestures.arms_up.head_top_offset)
        nose = pose.get("nose")
        if head_top is not None and nose is not None and pose.shoulder_width:
            x0, y = self._px(nose.x - pose.shoulder_width / 2, head_top)
            x1, _ = self._px(nose.x + pose.shoulder_width / 2, head_top)
            cv2.line(img, (x0, y), (x1, y), YELLOW, 1)
            _text(img, "head top", min(x0, x1), y - 4, YELLOW, 0.4)
        if pose.shoulder_mid is not None:
            cv2.drawMarker(img, self._px(*pose.shoulder_mid), CYAN, cv2.MARKER_CROSS, 14, 2)

    def _draw_too_close(self, img: np.ndarray, primary: PoseFrame | None) -> None:
        """Live indicator (even before arrival) so the threshold is easy to calibrate."""
        width = primary.shoulder_width if primary else None
        if width is not None and width >= self.cfg.gestures.too_close.shoulder_width_frac:
            cv2.rectangle(img, (0, 0), (self._w - 1, self._h - 1), RED, 8)
            _text(img, "TOO CLOSE", self._w // 2 - 70, 40, RED, 1.0, 2)

    def _draw_status_panel(self, img: np.ndarray, d: OverlayData) -> None:
        lines: list[tuple[str, tuple]] = [
            (f"vision {d.vision_fps:4.1f} fps   loop {d.loop_fps:4.1f} fps", WHITE),
            (f"guest: {d.presence_state.value.upper()}  {d.presence_time:5.1f}s{_guest_tag(d.result)}",
             PRESENCE_COLORS[d.presence_state]),
            (f"show:  {d.show_state.upper()}", CYAN),
        ]
        if self.show_metrics:
            g = self.cfg.gestures
            m = d.metrics
            margin = "--" if m.arms_up_margin is None else f"{m.arms_up_margin:+.2f}"
            frac = "--" if m.too_close_frac is None else f"{m.too_close_frac:.2f}"
            lines += [
                ("", WHITE),
                (f"wave reversals   {m.wave_reversals} / {g.wave.min_reversals}", WHITE),
                (f"arms_up margin   {margin} sw (>0)  held {m.arms_up_held:.1f}/{g.arms_up.hold_s}s", WHITE),
                (f"too_close width  {frac} / {g.too_close.shoulder_width_frac}  held {m.too_close_held:.1f}/{g.too_close.hold_s}s", WHITE),
            ]
        lines.append(("", WHITE))
        now = time.monotonic()
        for event, at in list(d.events)[-6:][::-1]:
            age = now - at
            color = YELLOW if age < EVENT_HIGHLIGHT_S else GREY
            lines.append((f"{'>> ' if age < EVENT_HIGHLIGHT_S else '   '}{event.name}  ({age:.0f}s ago)", color))

        _panel(img, 8, 8, 470, 12 + 20 * len(lines))
        for i, (s, color) in enumerate(lines):
            _text(img, s, 16, 28 + 20 * i, color)

    def _draw_rig_panel(self, img: np.ndarray, rig: RigState) -> None:
        x0, y0, bar_w = self._w - 300, 8, 180
        _panel(img, x0, y0, 292, 40 + 26 * len(self.servos) + 60)
        _text(img, "virtual rig", x0 + 8, y0 + 20, WHITE)
        y = y0 + 44
        for ch, s in self.servos.items():
            angle = rig.angles.get(s.cmd)
            bx = x0 + 60
            _text(img, ch, x0 + 8, y + 4, WHITE, 0.45)
            cv2.rectangle(img, (bx, y - 8), (bx + bar_w, y + 6), DIM, 1)
            for mark, color in ((s.min, RED), (s.max, RED), (s.rest, CYAN)):
                mx = bx + int(bar_w * mark / 180)
                cv2.line(img, (mx, y - 10), (mx, y + 8), color, 1)
            if angle is not None:
                cv2.rectangle(img, (bx, y - 6), (bx + int(bar_w * angle / 180), y + 4), GREEN, -1)
            _text(img, "--" if angle is None else f"{angle:3d}", bx + bar_w + 8, y + 4, WHITE, 0.45)
            y += 26

        _text(img, "LED", x0 + 8, y + 8, WHITE, 0.45)
        if rig.led:
            r, g, b = (int(rig.led[i:i + 2], 16) for i in (0, 2, 4))
            cv2.rectangle(img, (x0 + 60, y - 6), (x0 + 110, y + 12), (b, g, r), -1)
        cv2.rectangle(img, (x0 + 60, y - 6), (x0 + 110, y + 12), GREY, 1)
        _text(img, rig.led or "--", x0 + 118, y + 8, WHITE, 0.45)
        y += 28
        fx = "--"
        if rig.last_fx:
            fx = f"{rig.last_fx} ({time.monotonic() - (rig.last_fx_at or 0):.0f}s ago)"
        _text(img, f"FX   {fx}", x0 + 8, y + 8, WHITE, 0.45)

    def _draw_subtitle(self, img: np.ndarray, line: str | None) -> None:
        """What Ulric is saying, wrapped and centered near the bottom."""
        if not line:
            return
        rows, row = [], ""
        for word in line.split():
            if row and len(row) + 1 + len(word) > 60:
                rows.append(row)
                row = word
            else:
                row = f"{row} {word}".strip()
        rows.append(row)
        y0 = self._h - 40 - 30 * len(rows)
        for i, r in enumerate(rows):
            (tw, _), _ = cv2.getTextSize(r, FONT, 0.8, 2)
            x = (self._w - tw) // 2
            _panel(img, x - 8, y0 + 30 * i - 24, tw + 16, 32)
            _text(img, r, x, y0 + 30 * i, YELLOW, 0.8, 2)

    def _draw_serial_panel(self, img: np.ndarray, lines: Sequence[str]) -> None:
        shown = list(lines)[-10:]
        h = 30 + 18 * max(len(shown), 1)
        x0, y0 = self._w - 300, self._h - h - 8
        _panel(img, x0, y0, 292, h)
        _text(img, "serial", x0 + 8, y0 + 18, WHITE)
        for i, line in enumerate(shown):
            if line.startswith(("!!", "<- ERR")):
                color = RED
            elif line.startswith("<-"):
                color = CYAN  # received from the Arduino
            else:
                color = GREEN
            _text(img, line, x0 + 8, y0 + 38 + 18 * i, color, 0.45)


def _panel(img: np.ndarray, x: int, y: int, w: int, h: int) -> None:
    """Darken a rectangle so text on top stays readable."""
    x, y = max(0, x), max(0, y)
    roi = img[y:y + h, x:x + w]
    roi[:] = (roi * 0.3).astype(np.uint8)


def _text(img: np.ndarray, s: str, x: int, y: int, color: tuple, scale: float = 0.5, thickness: int = 1) -> None:
    cv2.putText(img, s, (x, y), FONT, scale, color, thickness, cv2.LINE_AA)


def _guest_tag(result: VisionResult | None) -> str:
    return "" if result is None or result.guest_id is None else f"   #{result.guest_id}"

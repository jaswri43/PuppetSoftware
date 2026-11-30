"""Mimic mode's arm tracking: the guest's wrist heights become Ulric's arm positions.

Each arm's position comes from how high the guest's wrist is relative to their
shoulder, measured in shoulder widths so it works near or far from the camera,
then smoothed. Mirrored (the default), Ulric's left arm copies the guest's
right arm, like a reflection. The tracker also notices when the guest's arms
stop moving, so the show can end the mimic, and when they won't stop moving,
so Ulric can get mad about it.
"""

from __future__ import annotations

import math

# A pause in the guest's arm movement at least this long ends a "busy" stretch.
BUSY_GAP_S = 0.75

from puppet.config import MimicConfig
from puppet.vision.pose import PoseFrame


class MimicTracker:
    def __init__(self, cfg: MimicConfig):
        self.cfg = cfg
        self.targets: dict[str, float] = {}
        self.reset(0.0)

    def reset(self, now: float) -> None:
        """Start a new mimic: arms from rest, and the stillness clock from now."""
        self.targets = {self.cfg.left_arm: 0.0, self.cfg.right_arm: 0.0}
        self.last_move = now
        self.busy_since: float | None = None  # start of the current nonstop-moving stretch
        self._anchor: dict[str, tuple[float, float]] = {}
        self._last_t: float | None = None

    def observe(self, pose: PoseFrame | None, now: float) -> None:
        """Update from one vision frame. Missing landmarks hold the last position."""
        if pose is None or not pose.shoulder_width or pose.shoulder_mid is None:
            return
        cfg = self.cfg
        sw_h = pose.shoulder_width * pose.aspect  # shoulder width in frame-height units
        if self._last_t is None or cfg.smoothing_s <= 0:
            alpha = 1.0
        else:
            alpha = 1 - math.exp(-max(0.0, now - self._last_t) / cfg.smoothing_s)
        self._last_t = now

        sources = {  # Ulric's arm channel -> the guest's side it copies
            cfg.left_arm: "right" if cfg.mirror else "left",
            cfg.right_arm: "left" if cfg.mirror else "right",
        }
        down, up = cfg.wrist_range_sw
        wrists: dict[str, tuple[float, float]] = {}
        for channel, side in sources.items():
            shoulder, wrist = pose.get(f"{side}_shoulder"), pose.get(f"{side}_wrist")
            if shoulder is None or wrist is None:
                continue
            below = (wrist.y - shoulder.y) / sw_h  # positive = wrist below the shoulder
            level = min(1.0, max(0.0, (down - below) / (down - up)))
            self.targets[channel] += alpha * (level - self.targets[channel])
            mx, my = pose.shoulder_mid
            wrists[side] = ((wrist.x - mx) / pose.shoulder_width, (wrist.y - my) / sw_h)

        # Moving = a wrist has left the spot it was at when it last "moved".
        moved = any(
            side in self._anchor and math.dist(pos, self._anchor[side]) > cfg.still_threshold_sw
            for side, pos in wrists.items()
        )
        if moved:
            if self.busy_since is None or now - self.last_move > BUSY_GAP_S:
                self.busy_since = now
            self.last_move = now
            self._anchor = dict(wrists)
        else:
            for side, pos in wrists.items():
                self._anchor.setdefault(side, pos)

    def still_for(self, now: float) -> float:
        return now - self.last_move

    def busy_for(self, now: float) -> float:
        """How long the guest's arms have been moving without a pause (0 if they've paused)."""
        if self.busy_since is None or now - self.last_move > BUSY_GAP_S:
            return 0.0
        return now - self.busy_since

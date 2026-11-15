"""Keyframed motions: sample a motion's channel positions at a point in time."""

from __future__ import annotations

from puppet.config import Motion


def sample(motion: Motion, t: float) -> dict[str, float]:
    """Each channel's position t seconds into the motion.

    Eases in and out between keyframes, so moves start and stop gently. Before
    the first keyframe or after the last one, the nearest keyframe holds.
    Looping motions wrap around.
    """
    if motion.loop and motion.duration > 0:
        t %= motion.duration
    return {ch: _track_at(keys, t) for ch, keys in motion.tracks.items()}


def _track_at(keys: tuple[tuple[float, float], ...], t: float) -> float:
    if t <= keys[0][0]:
        return keys[0][1]
    for (t0, p0), (t1, p1) in zip(keys, keys[1:]):
        if t < t1:
            u = (t - t0) / (t1 - t0)
            u = u * u * (3 - 2 * u)  # smoothstep
            return p0 + (p1 - p0) * u
    return keys[-1][1]

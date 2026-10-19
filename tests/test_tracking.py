import random

from conftest import frames, make_pose

from puppet.vision.pose import PrimaryTracker


def run(tracker, timeline):
    """timeline: iterable of (t, [poses]). Returns [(t, primary cx or None, guest_id)]."""
    out = []
    for t, poses in timeline:
        primary = tracker.update(poses, t)
        out.append((t, None if primary is None else round(primary.shoulder_mid[0], 3), tracker.guest_id))
    return out


def test_single_guest_is_locked(tracking_cfg):
    tracker = PrimaryTracker(tracking_cfg)
    out = run(tracker, ((t, [make_pose(t)]) for t in frames(0, 1)))
    assert {(cx, gid) for _, cx, gid in out} == {(0.5, 1)}


def test_similar_people_with_noisy_widths_do_not_flip(tracking_cfg):
    # Old behavior (widest wins each frame) would flip constantly here.
    rng = random.Random(1)
    tracker = PrimaryTracker(tracking_cfg)
    timeline = (
        (t, [make_pose(t, cx=0.4, sw=0.2 * rng.uniform(0.9, 1.1)),
             make_pose(t, cx=0.6, sw=0.2 * rng.uniform(0.9, 1.1))])
        for t in frames(0, 5)
    )
    out = run(tracker, timeline)
    assert len({cx for _, cx, _ in out}) == 1
    assert {gid for _, _, gid in out} == {1}


def test_guest_followed_while_walking(tracking_cfg):
    tracker = PrimaryTracker(tracking_cfg)
    run(tracker, [(0.0, [make_pose(0.0, cx=0.35)])])
    # Guest walks from 0.35 to 0.65, passing a stationary person of the same size standing behind at 0.5.
    timeline = ((t, [make_pose(t, cx=0.35 + 0.15 * t), make_pose(t, cx=0.5, shoulder_y=0.3)])
                for t in frames(0, 2))
    out = run(tracker, timeline)
    assert out[-1][1] > 0.6
    assert {gid for _, _, gid in out} == {1}


def test_clearly_closer_person_takes_over_after_switch_seconds(tracking_cfg):
    tracker = PrimaryTracker(tracking_cfg)
    run(tracker, ((t, [make_pose(t, cx=0.4)]) for t in frames(0, 1)))
    out = run(tracker, ((t, [make_pose(t, cx=0.4), make_pose(t, cx=0.6, sw=0.3)]) for t in frames(1, 2)))
    before = [o for o in out if o[0] < 1.5 - 1e-9]
    after = [o for o in out if o[0] >= 1.5 + 1e-9]
    assert {(cx, gid) for _, cx, gid in before} == {(0.4, 1)}
    assert {(cx, gid) for _, cx, gid in after} == {(0.6, 2)}


def test_brief_challenge_does_not_switch(tracking_cfg):
    tracker = PrimaryTracker(tracking_cfg)
    run(tracker, ((t, [make_pose(t, cx=0.4)]) for t in frames(0, 1)))
    out = run(tracker, ((t, [make_pose(t, cx=0.4), make_pose(t, cx=0.6, sw=0.3)]) for t in frames(1, 1.4)))
    out += run(tracker, ((t, [make_pose(t, cx=0.4), make_pose(t, cx=0.6)]) for t in frames(1.4, 2)))
    out += run(tracker, ((t, [make_pose(t, cx=0.4), make_pose(t, cx=0.6, sw=0.3)]) for t in frames(2, 2.4)))
    assert {(cx, gid) for _, cx, gid in out} == {(0.4, 1)}


def test_brief_dropout_keeps_the_lock(tracking_cfg):
    tracker = PrimaryTracker(tracking_cfg)
    run(tracker, ((t, [make_pose(t, cx=0.4), make_pose(t, cx=0.6, sw=0.15)]) for t in frames(0, 1)))
    gap = run(tracker, ((t, [make_pose(t, cx=0.6, sw=0.15)]) for t in frames(1, 1.4)))
    back = run(tracker, ((t, [make_pose(t, cx=0.4), make_pose(t, cx=0.6, sw=0.15)]) for t in frames(1.4, 2)))
    assert {(cx, gid) for _, cx, gid in gap} == {(None, 1)}
    assert {(cx, gid) for _, cx, gid in back} == {(0.4, 1)}


def test_guest_gone_past_lost_seconds_picks_someone_new(tracking_cfg):
    tracker = PrimaryTracker(tracking_cfg)
    run(tracker, ((t, [make_pose(t, cx=0.4), make_pose(t, cx=0.6, sw=0.15)]) for t in frames(0, 1)))
    out = run(tracker, ((t, [make_pose(t, cx=0.6, sw=0.15)]) for t in frames(1, 2)))
    assert out[-1][1:] == (0.6, 2)
    assert all(cx is None for t, cx, _ in out if t < 1.45)


def test_centered_person_preferred_over_slightly_closer_edge_person(tracking_cfg):
    tracker = PrimaryTracker(tracking_cfg)
    out = run(tracker, [(0.0, [make_pose(0.0, cx=0.9, sw=0.22), make_pose(0.0, cx=0.5, sw=0.2)])])
    assert out[0][1] == 0.5


def test_poses_without_shoulders_are_ignored(tracking_cfg):
    tracker = PrimaryTracker(tracking_cfg)
    assert tracker.update([make_pose(0.0, hidden=("left_shoulder",))], 0.0) is None
    assert tracker.guest_id is None

from conftest import frames, make_pose

from puppet.events import GUEST_ARRIVED, GUEST_LEFT, GUEST_LINGERING
from puppet.vision.presence import PresenceState, PresenceTracker


def run(tracker, timeline):
    """timeline: iterable of (t, pose_or_None). Returns [(name, t)]."""
    out = []
    for t, pose in timeline:
        out += [(e.name, e.timestamp) for e in tracker.update(pose, t)]
    return out


def arrive(tracker, until=1.5):
    return run(tracker, ((t, make_pose(t)) for t in frames(0, until)))


def test_arrives_after_one_second_centered(presence_cfg):
    tracker = PresenceTracker(presence_cfg)
    events = run(tracker, ((t, make_pose(t)) for t in frames(0, 0.99)))
    assert events == []
    assert tracker.state is PresenceState.ARRIVING

    events = run(tracker, [(1.0, make_pose(1.0))])
    assert events == [(GUEST_ARRIVED, 1.0)]
    assert tracker.state is PresenceState.PRESENT
    assert tracker.time_in_state(1.5) == 0.5


def test_no_arrival_when_off_center(presence_cfg):
    tracker = PresenceTracker(presence_cfg)
    events = run(tracker, ((t, make_pose(t, cx=0.1)) for t in frames(0, 5)))
    assert events == []
    assert tracker.state is PresenceState.ABSENT


def test_leaving_band_while_arriving_restarts_timer(presence_cfg):
    tracker = PresenceTracker(presence_cfg)
    timeline = [(t, make_pose(t)) for t in frames(0, 0.8)]
    timeline += [(0.8, make_pose(0.8, cx=0.9))]
    timeline += [(t, make_pose(t)) for t in frames(0.9, 1.88)]
    assert run(tracker, timeline) == []
    assert run(tracker, [(1.95, make_pose(1.95))]) == [(GUEST_ARRIVED, 1.95)]


def test_leaves_after_two_seconds_gone(presence_cfg):
    tracker = PresenceTracker(presence_cfg)
    arrive(tracker, until=1.5)  # last pose seen at ~1.467
    events = run(tracker, ((t, None) for t in frames(1.5, 3.45)))
    assert events == []
    events = run(tracker, [(3.5, None)])
    assert events == [(GUEST_LEFT, 3.5)]
    assert tracker.state is PresenceState.ABSENT


def test_brief_dropout_does_not_leave(presence_cfg):
    tracker = PresenceTracker(presence_cfg)
    arrive(tracker)
    timeline = [(t, None) for t in frames(1.5, 3.0)]
    timeline += [(t, make_pose(t)) for t in frames(3.0, 5.0)]
    assert GUEST_LEFT not in [name for name, _ in run(tracker, timeline)]


def test_off_center_after_arrival_stays_present(presence_cfg):
    tracker = PresenceTracker(presence_cfg)
    arrive(tracker)
    run(tracker, ((t, make_pose(t, cx=0.95)) for t in frames(1.5, 5.0)))
    assert tracker.state is PresenceState.PRESENT


def test_linger_fires_once_per_visit(presence_cfg):
    tracker = PresenceTracker(presence_cfg)
    events = run(tracker, ((t, make_pose(t)) for t in frames(0, 30)))
    names = [n for n, _ in events]
    assert names == [GUEST_ARRIVED, GUEST_LINGERING]
    assert events[1][1] >= 1.0 + 8.0 - 1e-9

    # leave and come back: lingering can fire again on the new visit
    events = run(tracker, ((t, None) for t in frames(30, 33)))
    events += run(tracker, ((t, make_pose(t)) for t in frames(33, 45)))
    assert [n for n, _ in events] == [GUEST_LEFT, GUEST_ARRIVED, GUEST_LINGERING]

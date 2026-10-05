from puppet.config import FxAction, LedAction, Reaction, ServoAction
from puppet.events import Event
from puppet.output.backends import MockBackend
from puppet.output.rig import Rig
from puppet.reactions import ReactionMapper

REACTIONS = {
    "arms_up": Reaction(
        (FxAction("FLASH", "E0584A"), ServoAction("larm", 0.8), ServoAction("rarm", 0.8)), hold_s=2.0
    ),
    "wave": Reaction((ServoAction("rarm", 0.7),), hold_s=1.5),
    "guest_left": Reaction((LedAction("7D4CC9"),), hold_s=0),
}


def setup(servos, tmp_path):
    backend = MockBackend(tmp_path)
    rig = Rig(servos, backend, 2)
    rig.tick()
    backend.recent_lines.clear()
    return backend, rig, ReactionMapper(REACTIONS, rig)


def step(mapper, rig, now):
    mapper.tick(now)
    rig.tick()


def test_actions_then_return_to_rest_after_hold(servos, tmp_path):
    backend, rig, mapper = setup(servos, tmp_path)
    mapper.handle(Event("arms_up", 0.0), now=10.0)
    step(mapper, rig, 10.0)
    assert list(backend.recent_lines) == ["LARM:124", "RARM:124", "FX:FLASH E0584A"]

    step(mapper, rig, 11.9)
    assert len(backend.recent_lines) == 3
    step(mapper, rig, 12.0)
    assert list(backend.recent_lines)[3:] == ["LARM:20", "RARM:20"]
    backend.close()


def test_later_reaction_extends_hold_on_shared_channel(servos, tmp_path):
    backend, rig, mapper = setup(servos, tmp_path)
    mapper.handle(Event("arms_up", 0.0), now=0.0)     # rarm rests at 2.0
    step(mapper, rig, 0.0)
    mapper.handle(Event("wave", 1.0), now=1.0)        # rarm rests at 2.5 instead
    step(mapper, rig, 1.0)
    step(mapper, rig, 2.0)
    assert backend.state.angles["LARM"] == 20
    assert backend.state.angles["RARM"] == 111
    step(mapper, rig, 2.5)
    assert backend.state.angles["RARM"] == 20
    backend.close()


def test_led_and_unmapped_events(servos, tmp_path):
    backend, rig, mapper = setup(servos, tmp_path)
    mapper.handle(Event("guest_left", 0.0), now=0.0)
    mapper.handle(Event("too_close", 0.0), now=0.0)   # no reaction configured: ignored
    step(mapper, rig, 0.0)
    assert list(backend.recent_lines) == ["LED:7D4CC9"]
    backend.close()

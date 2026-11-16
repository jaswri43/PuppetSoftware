import pytest

from puppet.config import ServoConfig
from puppet.output.backends import MockBackend
from puppet.output.rig import Rig, mix_head


@pytest.fixture
def backend(tmp_path):
    b = MockBackend(tmp_path)
    yield b
    b.close()


def sent(backend):
    return list(backend.recent_lines)


def make_rig(servos, backend, min_change_deg=2):
    rig = Rig(servos, backend, min_change_deg)
    rig.tick()  # startup: every channel goes to rest
    backend.recent_lines.clear()
    return rig


def test_mapping_and_clamping(servos, backend):
    rig = Rig(servos, backend, 2)
    assert rig.angle_for("lear", 0.0) == 90
    assert rig.angle_for("lear", 1.0) == 130
    assert rig.angle_for("lear", 0.5) == 110
    assert rig.angle_for("larm", 0.7) == 20 + round(0.7 * 130)
    assert rig.angle_for("lear", 5.0) == 130    # clamped to max
    assert rig.angle_for("lear", -1.0) == 90    # clamped to rest
    assert rig.angle_for("jaw", 1.0) == 80      # inverted: toward min
    assert rig.angle_for("jaw", 0.5) == 85


def test_inverted_range_with_rest_at_max(backend):
    # A jaw mounted so "open" is a lower angle than "closed" (rest).
    servos = {"jaw": ServoConfig("JAW", rest=105, min=90, max=105, invert=True)}
    rig = Rig(servos, backend, 2)
    assert rig.angle_for("jaw", 0.0) == 105
    assert rig.angle_for("jaw", 0.4) == 99
    assert rig.angle_for("jaw", 1.0) == 90
    assert rig.angle_for("jaw", 2.0) == 90     # clamped to min
    assert rig.angle_for("jaw", -1.0) == 105   # clamped to rest


def test_startup_tick_sends_rest_for_every_channel(servos, backend):
    Rig(servos, backend, 2).tick()
    assert sent(backend) == ["LEAR:90", "REAR:90", "LARM:20", "RARM:20", "JAW:90"]


def test_sends_only_on_change(servos, backend):
    rig = make_rig(servos, backend)
    rig.tick()
    assert sent(backend) == []

    rig.set("lear", 0.02)   # 90.8 -> 91: under min_change_deg
    rig.tick()
    assert sent(backend) == []

    rig.set("lear", 0.6)
    rig.tick()
    rig.tick()
    assert sent(backend) == ["LEAR:114"]
    assert backend.state.angles["LEAR"] == 114


def test_at_most_one_line_per_channel_per_tick(servos, backend):
    rig = make_rig(servos, backend)
    rig.set("rarm", 0.3)
    rig.set("rarm", 0.9)
    rig.set("larm", 0.5)
    rig.tick()
    assert sent(backend) == ["LARM:85", "RARM:137"]


def test_return_to_rest_always_sends(servos, backend):
    rig = make_rig(servos, backend, min_change_deg=5)
    rig.set("lear", 6 / 40)   # 96
    rig.tick()
    rig.set("lear", 1 / 40)   # 91: change of 5, sent
    rig.tick()
    rig.set("lear", 0.0)      # 90: change of 1 < 5, but it's rest
    rig.tick()
    assert sent(backend) == ["LEAR:96", "LEAR:91", "LEAR:90"]


def test_led_dedup_and_fx(servos, backend):
    rig = make_rig(servos, backend)
    rig.set_led("e0a44a")
    rig.tick()
    rig.set_led("E0A44A")
    rig.fx("FLASH", "E0584A")
    rig.tick()
    assert sent(backend) == ["LED:E0A44A", "FX:FLASH E0584A"]
    assert backend.state.led == "E0A44A"
    assert backend.state.last_fx == "FLASH E0584A"


def test_resend_all_repeats_current_angles_and_led(servos, backend):
    rig = make_rig(servos, backend)
    rig.set("lear", 0.5)
    rig.set_led("7D4CC9")
    rig.tick()
    backend.recent_lines.clear()

    rig.resend_all()
    rig.tick()
    assert sent(backend) == ["LEAR:110", "REAR:90", "LARM:20", "RARM:20", "JAW:90", "LED:7D4CC9"]
    rig.tick()  # back to sending only on change
    assert len(sent(backend)) == 6


def test_effect_owns_the_strip_until_next_led(servos, backend):
    rig = make_rig(servos, backend)
    rig.set_led("7D4CC9")
    rig.fx("RAINBOW")
    rig.tick()
    backend.recent_lines.clear()

    rig.resend_all()  # must not send LED:, which would stop the RAINBOW
    rig.tick()
    assert sent(backend) == ["LEAR:90", "REAR:90", "LARM:20", "RARM:20", "JAW:90"]
    rig.set_led("7D4CC9")  # same color as before the effect, but it's needed to end it
    rig.tick()
    assert sent(backend)[-1] == "LED:7D4CC9"


def test_speed_limit(servos, backend):
    rig = Rig(servos, backend, min_change_deg=1, max_step_deg=10)
    rig.tick()  # startup jumps straight to rest
    backend.recent_lines.clear()
    rig.set("lear", 1.0)  # 90 -> 130
    for _ in range(5):
        rig.tick()
    assert sent(backend) == ["LEAR:100", "LEAR:110", "LEAR:120", "LEAR:130"]


def test_resend_all_before_any_led_sends_no_led(servos, backend):
    rig = make_rig(servos, backend)
    rig.resend_all()
    rig.tick()
    assert sent(backend) == ["LEAR:90", "REAR:90", "LARM:20", "RARM:20", "JAW:90"]


def test_unknown_channel(servos, backend):
    with pytest.raises(KeyError):
        Rig(servos, backend, 2).set("tail", 0.5)


def test_mock_backend_flags_invalid_lines(backend, caplog):
    backend.send("LEAR:999\n")
    assert sent(backend) == ["!! LEAR:999"]
    assert backend.state.angles["LEAR"] is None
    assert "INVALID" in caplog.text


def test_rest_all_sends_every_rest_even_if_unchanged(servos, backend):
    rig = make_rig(servos, backend)
    rig.set("rarm", 1.0)
    rig.tick()
    backend.recent_lines.clear()
    rig.rest_all()
    assert sent(backend) == ["LEAR:90", "REAR:90", "LARM:20", "RARM:20", "JAW:90"]
    rig.tick()  # targets are back at rest, so nothing more to send
    assert sent(backend) == ["LEAR:90", "REAR:90", "LARM:20", "RARM:20", "JAW:90"]


def test_park_rests_servos_and_turns_lights_off(servos, backend):
    rig = make_rig(servos, backend)
    rig.set_led("E0A44A")
    rig.tick()
    backend.recent_lines.clear()
    rig.park()
    assert sent(backend) == ["LEAR:90", "REAR:90", "LARM:20", "RARM:20", "JAW:90", "FX:OFF", "LED:000000"]


# ---------------------------------------------------------------- head: two ear strings

@pytest.mark.parametrize(
    "pitch, tilt, expected",
    [
        (0.5, 0.0, (0.5, 0.5)),     # level: both ears together
        (0.5, 1.0, (0.75, 0.25)),   # looks to his left: left ear up, right ear down
        (0.5, -1.0, (0.25, 0.75)),
        (0.0, 1.0, (0.5, 0.0)),     # at rest the pair shifts up so the tilt still shows
        (1.0, -1.0, (0.5, 1.0)),    # fully raised: shifts down
        (2.0, 5.0, (1.0, 0.5)),     # out-of-range inputs are clamped first
    ],
)
def test_mix_head(pitch, tilt, expected):
    assert mix_head(pitch, tilt, 0.25) == pytest.approx(expected)


def test_head_and_tilt_drive_the_ears(servos, head, backend):
    rig = Rig(servos, backend, 1, head=head)
    assert rig.channels == ("larm", "rarm", "jaw", "head", "tilt")
    rig.tick()
    backend.recent_lines.clear()

    rig.set("head", 0.5)
    rig.tick()
    assert sent(backend) == ["LEAR:110", "REAR:70"]  # rear is inverted: pulling lowers its angle

    rig.set("tilt", 1.0)  # left ear 0.75, right ear 0.25
    rig.tick()
    assert sent(backend)[-2:] == ["LEAR:120", "REAR:80"]


def test_ears_cant_be_set_directly_when_mixing(servos, head, backend):
    rig = Rig(servos, backend, 1, head=head)
    with pytest.raises(KeyError):
        rig.set("lear", 0.5)


def test_rest_all_levels_the_head(servos, head, backend):
    rig = Rig(servos, backend, 1, head=head)
    rig.set("head", 1.0)
    rig.set("tilt", -1.0)
    rig.tick()
    rig.rest_all()
    backend.recent_lines.clear()
    rig.set("larm", 0.0)  # an unrelated set doesn't bring the old head pose back
    rig.set("tilt", 0.0)
    rig.tick()
    assert sent(backend) == []

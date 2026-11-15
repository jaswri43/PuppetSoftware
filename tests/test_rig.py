import pytest

from puppet.config import ServoConfig
from puppet.output.backends import MockBackend
from puppet.output.rig import Rig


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
    assert rig.angle_for("head", 0.0) == 90
    assert rig.angle_for("head", 1.0) == 130
    assert rig.angle_for("head", 0.5) == 110
    assert rig.angle_for("larm", 0.7) == 20 + round(0.7 * 130)
    assert rig.angle_for("head", 5.0) == 130    # clamped to max
    assert rig.angle_for("head", -1.0) == 90    # clamped to rest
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
    assert sent(backend) == ["HEAD:90", "LARM:20", "RARM:20", "JAW:90"]


def test_sends_only_on_change(servos, backend):
    rig = make_rig(servos, backend)
    rig.tick()
    assert sent(backend) == []

    rig.set("head", 0.02)   # 90.8 -> 91: under min_change_deg
    rig.tick()
    assert sent(backend) == []

    rig.set("head", 0.6)
    rig.tick()
    rig.tick()
    assert sent(backend) == ["HEAD:114"]
    assert backend.state.angles["HEAD"] == 114


def test_at_most_one_line_per_channel_per_tick(servos, backend):
    rig = make_rig(servos, backend)
    rig.set("rarm", 0.3)
    rig.set("rarm", 0.9)
    rig.set("larm", 0.5)
    rig.tick()
    assert sent(backend) == ["LARM:85", "RARM:137"]


def test_return_to_rest_always_sends(servos, backend):
    rig = make_rig(servos, backend, min_change_deg=5)
    rig.set("head", 6 / 40)   # 96
    rig.tick()
    rig.set("head", 1 / 40)   # 91: change of 5, sent
    rig.tick()
    rig.set("head", 0.0)      # 90: change of 1 < 5, but it's rest
    rig.tick()
    assert sent(backend) == ["HEAD:96", "HEAD:91", "HEAD:90"]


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
    rig.set("head", 0.5)
    rig.set_led("7D4CC9")
    rig.tick()
    backend.recent_lines.clear()

    rig.resend_all()
    rig.tick()
    assert sent(backend) == ["HEAD:110", "LARM:20", "RARM:20", "JAW:90", "LED:7D4CC9"]
    rig.tick()  # back to sending only on change
    assert len(sent(backend)) == 5


def test_effect_owns_the_strip_until_next_led(servos, backend):
    rig = make_rig(servos, backend)
    rig.set_led("7D4CC9")
    rig.fx("RAINBOW")
    rig.tick()
    backend.recent_lines.clear()

    rig.resend_all()  # must not send LED:, which would stop the RAINBOW
    rig.tick()
    assert sent(backend) == ["HEAD:90", "LARM:20", "RARM:20", "JAW:90"]
    rig.set_led("7D4CC9")  # same color as before the effect, but it's needed to end it
    rig.tick()
    assert sent(backend)[-1] == "LED:7D4CC9"


def test_speed_limit(servos, backend):
    rig = Rig(servos, backend, min_change_deg=1, max_step_deg=10)
    rig.tick()  # startup jumps straight to rest
    backend.recent_lines.clear()
    rig.set("head", 1.0)  # 90 -> 130
    for _ in range(5):
        rig.tick()
    assert sent(backend) == ["HEAD:100", "HEAD:110", "HEAD:120", "HEAD:130"]


def test_resend_all_before_any_led_sends_no_led(servos, backend):
    rig = make_rig(servos, backend)
    rig.resend_all()
    rig.tick()
    assert sent(backend) == ["HEAD:90", "LARM:20", "RARM:20", "JAW:90"]


def test_unknown_channel(servos, backend):
    with pytest.raises(KeyError):
        Rig(servos, backend, 2).set("tail", 0.5)


def test_mock_backend_flags_invalid_lines(backend, caplog):
    backend.send("HEAD:999\n")
    assert sent(backend) == ["!! HEAD:999"]
    assert backend.state.angles["HEAD"] is None
    assert "INVALID" in caplog.text


def test_rest_all_sends_every_rest_even_if_unchanged(servos, backend):
    rig = make_rig(servos, backend)
    rig.set("rarm", 1.0)
    rig.tick()
    backend.recent_lines.clear()
    rig.rest_all()
    assert sent(backend) == ["HEAD:90", "LARM:20", "RARM:20", "JAW:90"]
    rig.tick()  # targets are back at rest, so nothing more to send
    assert sent(backend) == ["HEAD:90", "LARM:20", "RARM:20", "JAW:90"]

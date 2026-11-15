import shutil

import pytest

from puppet.config import ConfigError, Fx, load_config, update_servo_value


def copy_project(project_root, tmp_path):
    shutil.copytree(project_root / "config", tmp_path / "config")
    shutil.copytree(project_root / "content", tmp_path / "content")
    return tmp_path


def test_shipped_config_loads(project_root):
    cfg = load_config(project_root)
    assert cfg.vision.gestures.wave.min_reversals == 3
    assert set(cfg.hardware.servos) == {"head", "larm", "rarm", "jaw"}
    assert cfg.hardware.output.resend_s > 0
    ch = cfg.character
    assert {"notice", "safety", "farewell"} <= set(ch.situations)
    assert ch.situations["too_close"].fx == Fx("FLASH", ch.colors["alarm"])
    assert "arms_up" not in ch.show.reacts  # undecided in the spec, so ignored for now


def test_shipped_jaw_rests_closed(project_root):
    # The jaw opens away from rest, so rest is its closed end of the range.
    jaw = load_config(project_root).hardware.servos["jaw"]
    assert jaw.rest == (jaw.max if jaw.invert else jaw.min)


@pytest.mark.parametrize(
    "file, old, new, message",
    [
        ("config/vision.yaml", "min_amplitude: 0.25", "min_amplitud: 0.25", "gestures.wave.min_amplitude is missing"),
        ("config/vision.yaml", "hold_s: 0.3", "hold_s: soon", "gestures.arms_up.hold_s must be float"),
        ("config/vision.yaml", "switch_margin: 1.25", "switch_margin: 0.8", "tracking.switch_margin must be >= 1"),
        ("config/hardware.yaml", "rest: 90, min: 60", "rest: 50, min: 60", "need min <= rest <= max"),
        ("config/hardware.yaml", "resend_s: 2.0", "resend_s: 0", "output.resend_s must be >= 0.1"),
        ("config/app.yaml", "backend: mock", "backend: wifi", "backend must be"),
        ("content/ulric/character.yaml", "fx: FLASH alarm", "fx: FLASH mauve", "unknown color 'mauve'"),
        ("content/ulric/character.yaml", "fx: FLASH alarm", "fx: FLASH", "FX FLASH needs color"),
        ("content/ulric/character.yaml", "motion: wave_back", "motion: wave_hello", "unknown motion 'wave_hello'"),
        ("content/ulric/character.yaml", "rarm: [[0, 0.0], [0.4, 0.65]", "tail: [[0, 0.0], [0.4, 0.65]",
         "unknown channel 'tail'"),
        ("content/ulric/character.yaml", "head: [[0, 0.3], [0.25, 0.05]", "jaw: [[0, 0.3], [0.25, 0.05]",
         "'jaw' follows the audio"),
        ("content/ulric/character.yaml", "[0.5, 0.75], [1.5, 0.7]", "[0.5, 0.75], [0.4, 0.7]", "never go backwards"),
        ("content/ulric/character.yaml", "  farewell:\n    motion: nod", "  goodbye:\n    motion: nod",
         "unknown situation 'farewell'"),
        ("content/ulric/character.yaml", "wave: {situation: wave}", "guest_left: {situation: wave}",
         "only gestures can trigger reactions"),
        ("content/ulric/character.yaml", "then: spell_fail", "then: spell", "'then' chain loops back to 'spell'"),
        ("content/ulric/character.yaml", "extras: [story, spell, tip]", "extras: [story, dance]", "isn't an extra"),
        ("content/ulric/character.yaml", "left_arm: larm", "left_arm: jaw", "'jaw' follows the audio"),
        ("content/ulric/character.yaml", "chance: 0.6", "chance: 60", "mimic.chance must be <= 1"),
        ("content/ulric/character.yaml", "wrist_range_sw: [1.2, -1.0]", "wrist_range_sw: [-1.0, 1.2]",
         "arm-down value must be larger"),
        ("content/ulric/character.yaml", "end: mimic_end", "end: mimic_finale", "unknown situation 'mimic_finale'"),
    ],
)
def test_bad_config_fails_with_clear_message(project_root, tmp_path, file, old, new, message):
    root = copy_project(project_root, tmp_path)
    path = root / file
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(ConfigError, match=message.replace("(", r"\(")):
        load_config(root)


def test_update_servo_value_edits_one_number_and_keeps_comments(project_root, tmp_path):
    root = copy_project(project_root, tmp_path)
    path = root / "config" / "hardware.yaml"
    before = path.read_bytes()
    hw = update_servo_value(path, "larm", "max", 140)
    assert hw.servos["larm"].max == 140
    old_line, new_line = b"{cmd: LARM, rest: 20, min: 10, max: 150", b"{cmd: LARM, rest: 20, min: 10, max: 140"
    assert path.read_bytes() == before.replace(old_line, new_line)
    assert load_config(root).hardware.servos["larm"].max == 140


def test_update_servo_value_rejects_invalid_result_and_leaves_file(project_root, tmp_path):
    root = copy_project(project_root, tmp_path)
    path = root / "config" / "hardware.yaml"
    before = path.read_bytes()
    with pytest.raises(ConfigError, match="need min <= rest <= max"):
        update_servo_value(path, "head", "rest", 10)  # below min 60
    with pytest.raises(ConfigError, match="no one-line"):
        update_servo_value(path, "tail", "rest", 90)
    assert path.read_bytes() == before

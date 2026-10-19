import shutil

import pytest

from puppet.config import ConfigError, LedAction, load_config


def copy_project(project_root, tmp_path):
    shutil.copytree(project_root / "config", tmp_path / "config")
    shutil.copytree(project_root / "content", tmp_path / "content")
    return tmp_path


def test_shipped_config_loads(project_root):
    cfg = load_config(project_root)
    assert cfg.vision.gestures.wave.min_reversals == 2
    assert set(cfg.hardware.servos) == {"head", "larm", "rarm", "jaw"}
    assert cfg.character.reactions["guest_left"].actions == (LedAction(cfg.character.colors["idle"]),)


@pytest.mark.parametrize(
    "file, old, new, message",
    [
        ("config/vision.yaml", "min_amplitude: 0.25", "min_amplitud: 0.25", "gestures.wave.min_amplitude is missing"),
        ("config/vision.yaml", "hold_s: 0.3", "hold_s: soon", "gestures.arms_up.hold_s must be float"),
        ("config/vision.yaml", "switch_margin: 1.25", "switch_margin: 0.8", "tracking.switch_margin must be >= 1"),
        ("config/hardware.yaml", "rest: 90, min: 60", "rest: 50, min: 60", "need min <= rest <= max"),
        ("config/app.yaml", "backend: mock", "backend: wifi", "backend must be"),
        ("content/ulric/character.yaml", "{led: idle}", "{led: mauve}", "unknown color 'mauve'"),
        ("content/ulric/character.yaml", "{servo: rarm, pos: 0.7}", "{servo: tail, pos: 0.7}", "unknown channel 'tail'"),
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

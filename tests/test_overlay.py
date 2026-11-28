from puppet.config import load_config
from puppet.vision.overlay import Overlay


def test_overlay_routes_show_mode_hotkeys(project_root):
    cfg = load_config(project_root)
    overlay = Overlay(cfg.vision, cfg.hardware.servos)

    for key, command in (
        (ord("q"), "q"),
        (13, "enter"),
        (ord("1"), "1"),
        (ord("4"), "4"),
        (ord("5"), "5"),
        (ord("6"), "6"),
    ):
        assert overlay.handle_key(key)
        assert overlay.last_key == command

    assert overlay.handle_key(-1)
    assert overlay.last_key is None

import re
import shutil

import pytest

from puppet.config import (
    AudioFile, ConfigError, Fx, FxCue, JawCue, SoundCue, SoundLoop, load_config, update_servo_value,
)


def copy_project(project_root, tmp_path):
    shutil.copytree(project_root / "config", tmp_path / "config")
    shutil.copytree(project_root / "content", tmp_path / "content")
    return tmp_path


def test_shipped_config_loads(project_root):
    cfg = load_config(project_root)
    assert cfg.vision.gestures.wave.min_reversals == 3
    assert set(cfg.hardware.servos) == {"lear", "rear", "larm", "rarm", "jaw"}
    assert set(cfg.hardware.channels) == {"head", "tilt", "larm", "rarm", "jaw"}
    assert (cfg.hardware.head.left_ear, cfg.hardware.head.right_ear) == ("lear", "rear")
    assert cfg.hardware.output.resend_s > 0
    ch = cfg.character
    assert {"notice", "safety", "farewell"} <= set(ch.situations)
    assert ch.situations["too_close"].fx == Fx("FLASH", ch.colors["alarm"])
    assert ch.situations["demo_intro"].ambience == AudioFile(
        project_root / "content" / "ulric" / "audio" / "demo_ambience.wav", 0.5,
    )
    assert ch.show.idle.ambience == ch.situations["demo_intro"].ambience
    assert ch.show.idle.fx == Fx("MOON", None)
    assert ch.show.idle.pose == {"head": 0.0}
    assert ch.situations["demo_lightning"].sound == (
        AudioFile(project_root / "content" / "ulric" / "audio" / "thunder.wav", 1.0),
        AudioFile(project_root / "content" / "ulric" / "audio" / "UlricYell.wav", 1.0),
    )
    assert ch.situations["demo_greeting"].lines[0].volume == 1.0
    assert ch.situations["demo_greeting"].fx_cues == (
        FxCue(13.5, Fx("FADE", ch.colors["dark_red"])),
    )
    assert ch.situations["demo_greeting"].then == "demo_backstory_wait"
    assert ch.situations["demo_backstory_wait"].duration_s == 2.0
    assert ch.situations["demo_backstory_wait"].then == "demo_backstory"
    assert ch.situations["demo_backstory"].lines[0].file.name == "UlricBackstory.wav"
    assert ch.situations["demo_backstory"].fx_cues == (
        FxCue(3.0, Fx("FADETO", ch.colors["demo_gold"])),
        FxCue(10.0, Fx("EDGEOUT", ch.colors["demo_gold"])),
        FxCue(18.25, Fx("BATTLE", None)),
        FxCue(25.0, Fx("FADETO", ch.colors["dark_pink"])),
        FxCue(28.0, Fx("FADEAMBIENT", ch.colors["demo_blue"])),
    )
    assert ch.situations["demo_backstory"].then == "demo_ride_safety_wait"
    assert ch.situations["demo_ride_safety_wait"].duration_s == 2.0
    assert ch.situations["demo_ride_safety_wait"].then == "demo_ride_safety"
    ride_safety = ch.situations["demo_ride_safety"]
    assert ride_safety.lines[0].file.name == "UlricRideSafety.wav"
    assert ride_safety.fx_cues == (
        FxCue(30.75, Fx("FLASH", ch.colors["dark_red"])),
        FxCue(48.15, Fx("LIGHTNING", ch.colors["demo_blue"])),
        FxCue(51.0, Fx("CANDLE", ch.colors["candle_orange"])),
        FxCue(53.0, Fx("CANDLEOUT", ch.colors["candle_orange"])),
        FxCue(59.5, Fx("SOLID", ch.colors["black"])),
    )
    assert ride_safety.then == "demo_sleep_transition"
    assert ride_safety.sound_cues == (
        SoundCue(30.75, AudioFile(project_root / "content" / "ulric" / "audio" / "Scream.wav", 1.0)),
    )
    assert ride_safety.jaw_cues == (JawCue(30.75, 2.25),)
    sleep = ch.situations["demo_sleep_transition"]
    assert sleep.interaction_delay_s == 2.7
    assert sleep.fx_cues == (
        FxCue(0.615, Fx("CANDLEIN", ch.colors["candle_orange"])),
        FxCue(2.615, Fx("FADEAMBIENT", ch.colors["demo_blue"])),
    )
    assert sleep.sound_loop == SoundLoop(
        AudioFile(project_root / "content" / "ulric" / "audio" / "UlricSnore.wav", 1.0), 0.75,
    )
    assert ch.situations["demo_sleep"].sound_loop == sleep.sound_loop
    assert ch.situations["demo_wave_back"].lines[0].file.name == "UlricHello.wav"
    assert ch.situations["farewell"].lines[0].file.name == "UlricGoodbye.wav"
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
        ("config/hardware.yaml", "rest: 90, min: 45", "rest: 30, min: 45", "need min <= rest <= max"),
        ("config/hardware.yaml", "resend_s: 2.0", "resend_s: 0", "output.resend_s must be >= 0.1"),
        ("config/app.yaml", "backend: mock", "backend: wifi", "backend must be"),
        ("content/ulric/character.yaml", "fx: FLASH alarm", "fx: FLASH mauve", "unknown color 'mauve'"),
        ("content/ulric/character.yaml", "fx: FLASH alarm", "fx: FLASH", "FX FLASH needs color"),
        ("content/ulric/character.yaml", "motion: wave_back", "motion: wave_hello", "unknown motion 'wave_hello'"),
        ("content/ulric/character.yaml", "rarm: [[0, 0.0], [0.4, 0.65]", "tail: [[0, 0.0], [0.4, 0.65]",
         "unknown channel 'tail'"),
        ("content/ulric/character.yaml", "head: [[0, 0.9], [0.25, 0.6]", "jaw: [[0, 0.9], [0.25, 0.6]",
         "'jaw' follows the audio"),
        ("content/ulric/character.yaml", "[0.7, 1.0], [1.6, 1.0]", "[0.7, 1.0], [0.4, 1.0]", "never go backwards"),
        ("content/ulric/character.yaml", "[1.0, 0.6], [1.6, 0.6]", "[1.0, -1.5], [1.6, 0.6]",
         "position must be -1.0-1.0"),
        ("content/ulric/character.yaml", "[0.25, 0.6], [0.5, 0.95]", "[0.25, -0.05], [0.5, 0.95]",
         "position must be 0.0-1.0"),
        ("content/ulric/character.yaml", "  nod:\n    head:", "  nod:\n    lear: [[0, 0.5]]\n    head:",
         "unknown channel 'lear'"),  # the ears are driven through head / tilt
        ("config/hardware.yaml", "right_ear: rear", "right_ear: neck", "unknown servo 'neck'"),
        ("config/hardware.yaml", "right_ear: rear", "right_ear: lear", "must be different servos"),
        ("config/hardware.yaml", "tilt_range: 0.25", "tilt_range: 0.8", "head.tilt_range must be <= 0.5"),
        ("config/hardware.yaml", "  larm: {cmd: LARM", "  tilt: {cmd: LARM", "no servo can be named that"),
        ("content/ulric/character.yaml", "  farewell:\n    motion: nod", "  goodbye:\n    motion: nod",
         "unknown situation 'farewell'"),
        ("content/ulric/character.yaml", "wave: {situation: wave,", "guest_left: {situation: wave,",
         "only gestures can trigger reactions"),
        ("content/ulric/character.yaml", "then: spell_fail", "then: spell_moon", "'then' chain loops back to 'spell_moon'"),
        ("content/ulric/character.yaml", "at_s: 13.5", "at_s: -1.0", "must be >= 0.0"),
        ("content/ulric/character.yaml", "volume: 0.5", "volume: 1.5", "volume must be <= 1"),
        ("content/ulric/character.yaml", "extras: [tip, spell, story, mimic]", "extras: [story, dance]", "isn't an extra"),
        ("content/ulric/character.yaml", "one_of: [safety_listen,", "one_of: [safety_sit,",
         "unknown situation 'safety_sit'"),
        ("content/ulric/character.yaml", "  tip:\n    one_of: [safety_listen,", "  tip:\n    one_of: [safety,",
         "is itself a one_of"),
        ("content/ulric/character.yaml", "    then: greeting", "    then: tip", "'then' must name one situation"),
        ("content/ulric/character.yaml", "auto_sleep: asleep", "auto_sleep: napping",
         "unknown situation 'napping'"),
        ("content/ulric/character.yaml", "left_arm: larm", "left_arm: jaw", "'jaw' follows the audio"),
        ("content/ulric/character.yaml", "chance: 0.0", "chance: 60", "mimic.chance must be <= 1"),
        ("content/ulric/character.yaml", "wrist_range_sw: [1.2, -0.7]", "wrist_range_sw: [-0.7, 1.2]",
         "arm-down value must be larger"),
        ("content/ulric/character.yaml", "end: mimic_end", "end: mimic_finale",
         "unknown situation 'mimic_finale'"),
        ("content/ulric/character.yaml", "led_quiet: 0.3", "led_quiet: 30", "show.led_quiet must be <= 1"),
        ("content/ulric/character.yaml", "led: booth_blue, fx: MOON", "led: [booth_blue]",
         "a cycle needs at least two colors"),
        ("content/ulric/character.yaml", "led: booth_blue, fx: MOON", "led: [booth_teal, booth_purple]",
         "unknown color 'booth_teal'"),
        ("content/ulric/character.yaml", "led: booth_blue, fx: MOON",
         "led: [booth_blue, booth_purple], fx: MOON", "can't be combined with a led color cycle"),
        ("content/ulric/character.yaml", "led: booth_blue, fx: MOON",
         "led: booth_blue, led_cycle_s: 15.0, fx: MOON", "only applies when led is a list"),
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
    # Read the current line rather than hardcoding it, so recalibrating the
    # real rig (which rewrites these numbers) doesn't break this test.
    old_line = re.search(rb"larm: \{cmd: LARM, rest: \d+, min: \d+, max: \d+", before).group()
    new_line = re.sub(rb"max: \d+$", b"max: 140", old_line)
    hw = update_servo_value(path, "larm", "max", 140)
    assert hw.servos["larm"].max == 140
    assert path.read_bytes() == before.replace(old_line, new_line)
    assert load_config(root).hardware.servos["larm"].max == 140


def test_update_servo_value_rejects_invalid_result_and_leaves_file(project_root, tmp_path):
    root = copy_project(project_root, tmp_path)
    path = root / "config" / "hardware.yaml"
    before = path.read_bytes()
    with pytest.raises(ConfigError, match="need min <= rest <= max"):
        update_servo_value(path, "jaw", "rest", 30)  # below min 45
    with pytest.raises(ConfigError, match="no one-line"):
        update_servo_value(path, "tail", "rest", 90)
    assert path.read_bytes() == before

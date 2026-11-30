"""python -m puppet [--auto] [--source 0|clip.mp4] [--backend mock|serial] [--port PORT] [--no-window] [--no-audio] [--mic-device N]

Data flows one way:
  camera -> pose (worker thread) -> presence + gestures -> events
         -> show (lines, motion, lights) -> rig -> backend
The camera and pose detection run on a background thread (VisionWorker). The
main thread runs a fixed-rate loop for everything else: events, the show,
servo output and the debug window.
"""

from __future__ import annotations

import argparse
import logging
import os
import select
import subprocess
import sys
import time
from collections import deque
from dataclasses import replace
from pathlib import Path

import cv2

from puppet.config import Config, ConfigError, load_config
from puppet.events import Event
from puppet.output.backends import make_backend
from puppet.output.rig import Rig
from puppet.show.audio import AudioPlayer, MicrophoneInput
from puppet.show.show import Show, State
from puppet.vision.camera import Camera
from puppet.vision.gestures import GestureEngine
from puppet.vision.overlay import WINDOW_NAME, Overlay, OverlayData
from puppet.vision.pose import PoseDetector, PrimaryTracker, VisionWorker
from puppet.vision.presence import PresenceState, PresenceTracker

log = logging.getLogger("puppet")


def read_console_commands() -> list[str]:
    """Poll mode hotkeys without consuming input in a thread needed by child tools."""
    commands: list[str] = []
    if os.name == "nt":
        import msvcrt

        while msvcrt.kbhit():
            key = msvcrt.getwch()
            if key == "\x03":
                raise KeyboardInterrupt
            if key in ("\x00", "\xe0"):
                continue
            if key in ("\r", "\n"):
                commands.append("enter")
            elif key.lower() in "q12345678":
                commands.append(key.lower())
        return commands

    while select.select([sys.stdin], [], [], 0)[0]:
        line = sys.stdin.readline()
        if line == "":
            break
        command = line.strip().lower()
        commands.append(command or "enter")
    return commands


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="puppet", description=__doc__.splitlines()[0])
    p.add_argument("--auto", action="store_true",
                   help="start in the automatic show (Ulric sleeps until a guest walks up); same as key 7")
    p.add_argument("--source", help="webcam index or video file (default: config/vision.yaml)")
    p.add_argument("--backend", choices=("mock", "serial"), help="default: config/app.yaml")
    p.add_argument("--port", help="serial port, e.g. COM3 (default: config/hardware.yaml)")
    p.add_argument("--no-window", action="store_true", help="run headless; Ctrl+C to quit")
    p.add_argument("--no-audio", action="store_true", help="don't play voice lines (timing and jaw still run)")
    p.add_argument("--mic-device", help="input device index or name for mimic jaw tracking (default: system input)")
    return p.parse_args(argv)


def apply_overrides(cfg: Config, args: argparse.Namespace) -> Config:
    if args.source is not None:
        source = int(args.source) if args.source.isdigit() else args.source
        cfg = replace(cfg, vision=replace(cfg.vision, camera=replace(cfg.vision.camera, source=source)))
    if args.backend is not None:
        cfg = replace(cfg, app=replace(cfg.app, backend=args.backend))
    if args.port is not None:
        cfg = replace(cfg, hardware=replace(cfg.hardware, serial=replace(cfg.hardware.serial, port=args.port)))
    return cfg


def run(cfg: Config, show_window: bool, sound: bool, mic_device: int | str | None = None,
        auto: bool = False) -> str | None:
    # ---- start the controller now; activate camera + vision only for guest interaction
    cam_cfg = cfg.vision.camera
    backend = make_backend(cfg)
    out = cfg.hardware.output
    rig = Rig(cfg.hardware.servos, backend, out.min_change_deg, max_step_deg=out.max_speed_dps / out.rate_hz,
              head=cfg.hardware.head)
    show = Show(cfg.character, rig, AudioPlayer(sound), time.monotonic(),
                microphone=MicrophoneInput(mic_device))
    presence = PresenceTracker(cfg.vision.presence)
    gestures = GestureEngine(cfg.vision.gestures)
    recent_events: deque[tuple[Event, float]] = deque(maxlen=20)  # for the debug window

    overlay = None
    if show_window:
        overlay = Overlay(cfg.vision, cfg.hardware.servos)
        cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_NORMAL)

    lo, hi = cfg.vision.presence.center_band
    worker: VisionWorker | None = None
    guest_id = None
    vision_t = 0.0

    def deactivate_webcam() -> None:
        nonlocal worker, guest_id, vision_t, presence, gestures
        if worker is not None:
            worker.stop()
            worker = None
        presence = PresenceTracker(cfg.vision.presence)
        gestures = GestureEngine(cfg.vision.gestures)
        guest_id = None
        vision_t = 0.0

    def activate_webcam() -> None:
        nonlocal worker
        if worker is not None:
            return
        camera = Camera(cam_cfg.source, cam_cfg.width, cam_cfg.height)
        detector = PoseDetector(cfg.vision.pose.model, cfg.vision.pose.num_poses,
                                cfg.vision.pose.min_visibility)
        worker = VisionWorker(camera, detector,
                              PrimaryTracker(cfg.vision.tracking, center_x=(lo + hi) / 2))
        worker.start()
        log.info("webcam interaction active, source=%r", cam_cfg.source)

    log.info("running %s with %s backend; webcam starts for sleep/wave/mimic mode and the automatic show",
             cfg.character.name, cfg.app.backend)
    if auto:
        show.start_auto(time.monotonic())  # the main loop turns the webcam on, since he's asleep

    # ---- main loop, out.rate_hz times a second
    period = 1.0 / out.rate_hz
    next_tick = time.monotonic()
    next_resend = next_tick + out.resend_s
    last_tick = None
    loop_fps = 0.0
    commands: deque[str] = deque()
    print("Controls: q rest | Enter full show | 1 greeting | 2 backstory | 3 Ride Safety | "
          "4 sleep/wave/mimic | 5 Puppeteer | 6 servo sliders | 7 automatic show | 8 presenting (still, silent)", flush=True)
    try:
        while True:
            now = time.monotonic()
            commands.extend(read_console_commands())
            while commands:
                command = commands.popleft()
                if command == "q":
                    deactivate_webcam()
                    show.reset(now)
                    log.info("returned to resting mode")
                elif command == "enter":
                    deactivate_webcam()
                    show.start_demo(now)
                elif command in ("1", "2", "3"):
                    deactivate_webcam()
                    scene = {
                        "1": "demo_greeting",
                        "2": "demo_backstory",
                        "3": "demo_ride_safety",
                    }[command]
                    show.start_demo_part(scene, now)
                elif command == "4":
                    deactivate_webcam()
                    show.start_interaction(now)
                elif command == "7":
                    deactivate_webcam()  # fresh presence tracking; it turns back on in his sleep
                    show.start_auto(now)
                elif command == "8":
                    deactivate_webcam()
                    show.start_present(now)
                elif command == "5":
                    return "puppeteer"
                elif command == "6":
                    return "servo_sliders"
            if last_tick is not None and now > last_tick:
                loop_fps = 0.9 * loop_fps + 0.1 / (now - last_tick)  # smoothed, for display
            last_tick = now
            if worker is not None and worker.error is not None:
                raise RuntimeError("vision worker failed") from worker.error

            # 1. Every new camera frame: presence and gestures turn the pose into events for the show.
            if worker is not None:
                for result in worker.drain():
                    vision_t = result.timestamp
                    if result.guest_id is not None and result.guest_id != guest_id:
                        if guest_id is not None:
                            log.info("primary guest switched to #%d", result.guest_id)
                            gestures.reset()  # don't carry one person's motion history over to another
                        guest_id = result.guest_id
                    show.observe(result.primary, now)
                    events = presence.update(result.primary, result.timestamp)
                    events += gestures.update(
                        result.primary, result.timestamp, presence.state is PresenceState.PRESENT
                    )
                    for event in events:
                        log.info("EVENT %s @ %.2f", event.name, event.timestamp)
                        recent_events.append((event, now))
                        show.handle(event, now)

            # 2. The show sets where every servo should be; the rig sends what changed.
            show.tick(now)
            if worker is None and show.state is State.SLEEP:
                activate_webcam()
            if now >= next_resend and cfg.app.backend == "serial":
                rig.resend_all()  # repairs any line the Arduino discarded (the mock never drops any)
                next_resend = now + out.resend_s
            rig.tick()
            backend.tick(now)  # serial: heartbeat PING if nothing was sent recently
            backend.read_lines()  # backends log what they receive (READY / ERR ...)

            # 3. Debug window.
            if overlay is not None:
                data = OverlayData(
                    result=worker.latest if worker is not None else None,
                    presence_state=presence.state,
                    presence_time=presence.time_in_state(vision_t),
                    metrics=gestures.metrics,
                    events=recent_events,
                    rig=backend.state,
                    show_state=show.state.value,
                    show_line=show.line,
                    serial_lines=backend.recent_lines,
                    vision_fps=worker.fps if worker is not None else 0.0,
                    loop_fps=loop_fps,
                )
                keep_open = overlay.show(data)
                if overlay.last_key is not None:
                    commands.append(overlay.last_key)
                if not keep_open:
                    break

            # 4. Sleep until the next tick.
            next_tick += period
            delay = next_tick - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                next_tick = time.monotonic()  # fell behind; don't try to catch up
    except KeyboardInterrupt:
        pass
    finally:
        log.info("shutting down")
        if worker is not None:
            worker.stop()
        show.stop()
        try:  # leave the puppet at rest with the lights off
            rig.park()
        except Exception:  # e.g. the USB cable was pulled; still close everything
            log.exception("could not send servos to rest")
        backend.close()
        if overlay is not None:
            cv2.destroyAllWindows()
    return None


def launch_tool(mode: str, cfg: Config, port: str | None, sound: bool) -> None:
    root = Path(__file__).resolve().parents[2]
    script = "puppeteer.py" if mode == "puppeteer" else "servo_sliders.py"
    command = [sys.executable, str(root / "tools" / script)]
    if mode == "puppeteer":
        command.extend(("--backend", cfg.app.backend))
        if not sound:
            command.append("--no-audio")
    if port is not None:
        command.extend(("--port", port))
    try:
        result = subprocess.run(command, cwd=cfg.root, check=False)
    except OSError as exc:
        log.error("could not start %s mode: %s", mode, exc)
        return
    if result.returncode:
        log.error("%s mode exited with status %d", mode, result.returncode)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    args = parse_args(argv)
    try:
        cfg = apply_overrides(load_config(), args)
        mic_device = int(args.mic_device) if args.mic_device and args.mic_device.isdigit() else args.mic_device
        while True:
            mode = run(cfg, show_window=not args.no_window, sound=not args.no_audio, mic_device=mic_device,
                       auto=args.auto)
            if mode is None:
                break
            launch_tool(mode, cfg, args.port, sound=not args.no_audio)
    except (ConfigError, FileNotFoundError) as e:
        log.error("%s", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

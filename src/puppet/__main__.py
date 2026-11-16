"""python -m puppet [--source 0|clip.mp4] [--backend mock|serial] [--port PORT] [--no-window] [--no-audio]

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
import sys
import time
from collections import deque
from dataclasses import replace

import cv2

from puppet.config import Config, ConfigError, load_config
from puppet.events import Event
from puppet.output.backends import Backend, MockBackend, SerialBackend
from puppet.output.rig import Rig
from puppet.show.audio import AudioPlayer
from puppet.show.show import Show
from puppet.vision.camera import Camera
from puppet.vision.gestures import GestureEngine
from puppet.vision.overlay import WINDOW_NAME, Overlay, OverlayData
from puppet.vision.pose import PoseDetector, PrimaryTracker, VisionWorker
from puppet.vision.presence import PresenceState, PresenceTracker

log = logging.getLogger("puppet")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="puppet", description=__doc__.splitlines()[0])
    p.add_argument("--source", help="webcam index or video file (default: config/vision.yaml)")
    p.add_argument("--backend", choices=("mock", "serial"), help="default: config/app.yaml")
    p.add_argument("--port", help="serial port, e.g. COM3 (default: config/hardware.yaml)")
    p.add_argument("--no-window", action="store_true", help="run headless; Ctrl+C to quit")
    p.add_argument("--no-audio", action="store_true", help="don't play voice lines (timing and jaw still run)")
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


def make_backend(cfg: Config) -> Backend:
    if cfg.app.backend == "serial":
        s = cfg.hardware.serial
        return SerialBackend(s.port, s.baud, s.ready_timeout_s, cfg.app.log_dir, cfg.app.recent_lines)
    return MockBackend(cfg.app.log_dir, cfg.app.recent_lines)


def run(cfg: Config, show_window: bool, sound: bool) -> None:
    # ---- build every part of the pipeline (see the module docstring)
    cam_cfg = cfg.vision.camera
    camera = Camera(cam_cfg.source, cam_cfg.width, cam_cfg.height)
    detector = PoseDetector(cfg.vision.pose.model, cfg.vision.pose.num_poses, cfg.vision.pose.min_visibility)
    backend = make_backend(cfg)
    out = cfg.hardware.output
    rig = Rig(cfg.hardware.servos, backend, out.min_change_deg, max_step_deg=out.max_speed_dps / out.rate_hz,
              head=cfg.hardware.head)
    show = Show(cfg.character, rig, AudioPlayer(sound), time.monotonic())
    presence = PresenceTracker(cfg.vision.presence)
    gestures = GestureEngine(cfg.vision.gestures)
    recent_events: deque[tuple[Event, float]] = deque(maxlen=20)  # for the debug window

    overlay = None
    if show_window:
        overlay = Overlay(cfg.vision, cfg.hardware.servos)
        cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_NORMAL)

    lo, hi = cfg.vision.presence.center_band
    worker = VisionWorker(camera, detector, PrimaryTracker(cfg.vision.tracking, center_x=(lo + hi) / 2))
    worker.start()
    log.info("running %s with %s backend, source=%r", cfg.character.name, cfg.app.backend, cam_cfg.source)

    # ---- main loop, out.rate_hz times a second
    period = 1.0 / out.rate_hz
    next_tick = time.monotonic()
    next_resend = next_tick + out.resend_s
    last_tick = None
    loop_fps = 0.0
    vision_t = 0.0  # timestamp of the newest vision result, for presence time-in-state
    guest_id = None
    try:
        while True:
            now = time.monotonic()
            if last_tick is not None and now > last_tick:
                loop_fps = 0.9 * loop_fps + 0.1 / (now - last_tick)  # smoothed, for display
            last_tick = now
            if worker.error is not None:
                raise RuntimeError("vision worker failed") from worker.error

            # 1. Every new camera frame: presence and gestures turn the pose into events for the show.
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
            if now >= next_resend and cfg.app.backend == "serial":
                rig.resend_all()  # repairs any line the Arduino discarded (the mock never drops any)
                next_resend = now + out.resend_s
            rig.tick()
            backend.tick(now)  # serial: heartbeat PING if nothing was sent recently
            backend.read_lines()  # backends log what they receive (READY / ERR ...)

            # 3. Debug window.
            if overlay is not None:
                data = OverlayData(
                    result=worker.latest,
                    presence_state=presence.state,
                    presence_time=presence.time_in_state(vision_t),
                    metrics=gestures.metrics,
                    events=recent_events,
                    rig=backend.state,
                    show_state=show.state.value,
                    show_line=show.line,
                    serial_lines=backend.recent_lines,
                    vision_fps=worker.fps,
                    loop_fps=loop_fps,
                )
                if not overlay.show(data):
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
        worker.stop()
        show.stop()
        try:  # leave the puppet at rest with the lights off
            rig.rest_all()
            rig.fx("OFF")
            rig.set_led("000000")
            rig.tick()
        except Exception:  # e.g. the USB cable was pulled; still close everything
            log.exception("could not send servos to rest")
        backend.close()
        if overlay is not None:
            cv2.destroyAllWindows()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    args = parse_args(argv)
    try:
        cfg = apply_overrides(load_config(), args)
        run(cfg, show_window=not args.no_window, sound=not args.no_audio)
    except (ConfigError, FileNotFoundError) as e:
        log.error("%s", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

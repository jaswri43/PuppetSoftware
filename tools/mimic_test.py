"""Mimic only: Ulric copies your arms through the camera for as long as you like.

    python tools/mimic_test.py                                # mock: no Arduino needed
    python tools/mimic_test.py --backend serial               # on the real rig
    python tools/mimic_test.py --backend serial --port COM3

The same camera, pose detection and arm tracking as mimic mode in the show
(show.mimic in content/ulric/character.yaml: mirror, wrist_range_sw,
smoothing_s), but nothing else: no lines, no gestures, and it doesn't stop
when you hold still or after duration_s. Ulric holds his watching pose (head
up) with his arms following the guest. If nobody is seen for a moment, the
arms go back down.

The debug window shows the camera and where each servo is; q in the window,
or Ctrl+C, quits. Servos go to rest and the lights go off on exit.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import replace

import cv2

from puppet.config import Config, ConfigError, load_config
from puppet.output.backends import make_backend
from puppet.output.rig import Rig
from puppet.show.mimic import MimicTracker
from puppet.show.show import cycle_color, scale_color
from puppet.vision.camera import Camera
from puppet.vision.gestures import GestureMetrics
from puppet.vision.overlay import WINDOW_NAME, Overlay, OverlayData
from puppet.vision.pose import PoseDetector, PrimaryTracker, VisionWorker
from puppet.vision.presence import PresenceTracker

log = logging.getLogger("mimic_test")

LOST_S = 1.0  # nobody seen for this long: arms back down
NO_METRICS = GestureMetrics(0, None, 0.0, None, 0.0)  # the window's gesture panel; gestures are off here


def run(cfg: Config, show_window: bool) -> None:
    mimic_cfg = cfg.character.show.mimic
    if mimic_cfg is None:
        raise ConfigError("there's no show.mimic block in character.yaml, so there's nothing to tune")
    cam_cfg = cfg.vision.camera
    camera = Camera(cam_cfg.source, cam_cfg.width, cam_cfg.height)
    detector = PoseDetector(cfg.vision.pose.model, cfg.vision.pose.num_poses, cfg.vision.pose.min_visibility)
    backend = make_backend(cfg)
    out = cfg.hardware.output
    rig = Rig(cfg.hardware.servos, backend, out.min_change_deg, max_step_deg=out.max_speed_dps / out.rate_hz,
              head=cfg.hardware.head)
    mimic = MimicTracker(mimic_cfg)
    presence = PresenceTracker(cfg.vision.presence)  # only for the window's status panel

    # Everything but the arms holds the watching pose; the jaw stays shut.
    watching = cfg.character.show.watching
    pose = dict.fromkeys(rig.channels, 0.0)
    pose.update(watching.pose)

    overlay = None
    if show_window:
        overlay = Overlay(cfg.vision, cfg.hardware.servos)
        cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_NORMAL)

    lo, hi = cfg.vision.presence.center_band
    worker = VisionWorker(camera, detector, PrimaryTracker(cfg.vision.tracking, center_x=(lo + hi) / 2))
    worker.start()
    log.info("mimic only, %s backend, source=%r; q in the window or Ctrl+C to quit", cfg.app.backend, cam_cfg.source)

    period = 1.0 / out.rate_hz
    next_tick = time.monotonic()
    next_resend = next_tick + out.resend_s
    last_seen = None  # time.monotonic() when the guest was last in view
    vision_t = 0.0
    try:
        while True:
            now = time.monotonic()
            if worker.error is not None:
                raise RuntimeError("vision worker failed") from worker.error

            # 1. Every new camera frame moves the arm targets.
            for result in worker.drain():
                vision_t = result.timestamp
                presence.update(result.primary, result.timestamp)
                if result.primary is not None:
                    if last_seen is None:
                        log.info("guest in view: copying")
                    last_seen = now
                    mimic.observe(result.primary, now)
            if last_seen is not None and now - last_seen >= LOST_S:
                log.info("nobody in view: arms down")
                last_seen = None
                mimic.reset(now)

            # 2. Drive the rig: watching pose plus the arms, and the watching light.
            for ch, pos in {**pose, **mimic.targets}.items():
                rig.set(ch, pos)
            color = cycle_color(watching.led_cycle, watching.led_cycle_s, now) if watching.led_cycle else watching.led
            rig.set_led(scale_color(color, cfg.character.show.led_quiet))  # quiet: he doesn't talk here
            if now >= next_resend and cfg.app.backend == "serial":
                rig.resend_all()
                next_resend = now + out.resend_s
            rig.tick()
            backend.tick(now)
            backend.read_lines()

            # 3. Debug window.
            if overlay is not None:
                arms = "   ".join(f"{ch} {mimic.targets[ch]:.2f}" for ch in (mimic_cfg.left_arm, mimic_cfg.right_arm))
                data = OverlayData(
                    result=worker.latest,
                    presence_state=presence.state,
                    presence_time=presence.time_in_state(vision_t),
                    metrics=NO_METRICS,
                    events=(),
                    rig=backend.state,
                    show_state="mimic" if last_seen is not None else "mimic (nobody in view)",
                    show_line=arms,
                    serial_lines=backend.recent_lines,
                    vision_fps=worker.fps,
                    loop_fps=out.rate_hz,
                )
                if not overlay.show(data):
                    break

            next_tick += period
            delay = next_tick - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                next_tick = time.monotonic()
    except KeyboardInterrupt:
        pass
    finally:
        worker.stop()
        try:
            rig.park()
        except Exception:  # e.g. the USB cable was pulled; still close everything
            log.exception("could not send servos to rest")
        backend.close()
        if overlay is not None:
            cv2.destroyAllWindows()


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--backend", choices=("mock", "serial"), help="default: config/app.yaml")
    p.add_argument("--port", help="serial port, e.g. COM3 (default: config/hardware.yaml, usually auto)")
    p.add_argument("--source", help="webcam index or video file (default: config/vision.yaml)")
    p.add_argument("--no-window", action="store_true", help="no debug window; Ctrl+C to quit")
    args = p.parse_args()

    # Like puppeteer: what's happening, but not every servo command (those still go to logs/).
    console = logging.StreamHandler(sys.stdout)
    console.addFilter(lambda r: r.name != "puppet.serial" or r.levelno >= logging.WARNING)
    logging.basicConfig(level=logging.INFO, format="%(message)s", handlers=[console])

    try:
        cfg = load_config()
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.backend is not None:
        cfg = replace(cfg, app=replace(cfg.app, backend=args.backend))
    if args.port is not None:
        cfg = replace(cfg, hardware=replace(cfg.hardware, serial=replace(cfg.hardware.serial, port=args.port)))
    if args.source is not None:
        source = int(args.source) if args.source.isdigit() else args.source
        cfg = replace(cfg, vision=replace(cfg.vision, camera=replace(cfg.vision.camera, source=source)))

    try:
        run(cfg, show_window=not args.no_window)
    except (ConfigError, FileNotFoundError, RuntimeError, OSError) as e:  # e.g. no camera, no Arduino, port busy
        print(f"error: {e}", file=sys.stderr)
        return 1
    print("servos at rest, lights off")
    return 0


if __name__ == "__main__":
    sys.exit(main())

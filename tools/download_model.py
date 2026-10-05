"""Download a MediaPipe pose landmarker model into models/.

    python tools/download_model.py            # full (default)
    python tools/download_model.py --variant lite
"""

from __future__ import annotations

import argparse
import sys
import urllib.request
from pathlib import Path

URL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_{v}/float16/latest/pose_landmarker_{v}.task"
MODELS_DIR = Path(__file__).resolve().parents[1] / "models"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--variant", choices=("lite", "full", "heavy"), default="full")
    p.add_argument("--force", action="store_true", help="re-download even if present")
    args = p.parse_args()

    dest = MODELS_DIR / f"pose_landmarker_{args.variant}.task"
    if dest.exists() and not args.force:
        print(f"already have {dest}")
        return 0

    MODELS_DIR.mkdir(exist_ok=True)
    url = URL.format(v=args.variant)
    tmp = dest.with_suffix(".part")
    print(f"downloading {url}")
    try:
        with urllib.request.urlopen(url, timeout=30) as resp, open(tmp, "wb") as f:
            total = int(resp.headers.get("Content-Length", 0))
            done = shown = 0
            while chunk := resp.read(1 << 16):
                f.write(chunk)
                done += len(chunk)
                if total and done * 10 // total > shown:
                    shown = done * 10 // total
                    print(f"  {shown * 10}% of {total / 1e6:.1f} MB", flush=True)
        print()
    except OSError as e:
        tmp.unlink(missing_ok=True)
        print(f"download failed: {e}", file=sys.stderr)
        return 1
    tmp.replace(dest)
    print(f"saved {dest}")
    if args.variant != "full":
        print(f"set pose.model: models/{dest.name} in config/vision.yaml to use it")
    return 0


if __name__ == "__main__":
    sys.exit(main())

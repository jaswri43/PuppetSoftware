#!/usr/bin/env bash
# One-time setup on a macOS or Linux laptop. Safe to run again; it skips what's done.
#
#     ./setup.sh              Python environment, packages, pose model, self-test
#     ./setup.sh --firmware   ...plus the Arduino toolchain, and compiles the firmware
#
# Needs Python 3.11 or 3.12 (mediapipe doesn't support newer yet). On a Mac,
# Homebrew installs anything missing. On Linux, also: sudo apt install libportaudio2
set -euo pipefail
cd "$(dirname "$0")"

step() { printf '\n\033[36m== %s\033[0m\n' "$1"; }
fail() { printf '\n\033[31mSETUP FAILED: %s\033[0m\n' "$1"; exit 1; }

find_python() {
    for cmd in python3.11 python3.12 python3; do
        if command -v "$cmd" >/dev/null 2>&1; then
            ver=$("$cmd" -c 'import sys; print("%d.%d" % sys.version_info[:2])')
            if [ "$ver" = "3.11" ] || [ "$ver" = "3.12" ]; then command -v "$cmd"; return; fi
        fi
    done
}

step "Python 3.11 or 3.12"
PY=$(find_python || true)
if [ -z "$PY" ]; then
    if command -v brew >/dev/null 2>&1; then
        brew install python@3.11
        PY=$(find_python || true)
    fi
    [ -n "$PY" ] || fail "Python 3.11 not found. Install it (macOS: brew install python@3.11), then run setup again."
fi
echo "using $PY"

step "Virtual environment (.venv)"
if [ ! -x .venv/bin/python ]; then "$PY" -m venv .venv; else echo "already exists"; fi

step "Python packages"
.venv/bin/python -m pip install --upgrade pip --quiet
.venv/bin/python -m pip install -e ".[dev]" --quiet

step "Pose model"
.venv/bin/python tools/download_model.py

step "Self-test"
.venv/bin/python -m pytest -q

if [ "${1:-}" = "--firmware" ]; then
    step "Arduino toolchain"
    if ! command -v arduino-cli >/dev/null 2>&1; then
        command -v brew >/dev/null 2>&1 || fail "install arduino-cli: https://arduino.github.io/arduino-cli/latest/installation/"
        brew install arduino-cli
    fi
    arduino-cli core update-index
    arduino-cli core install arduino:avr
    arduino-cli lib install Servo FastLED@3.9.20  # FastLED 3.10+ clashes with Servo

    step "Compile firmware"
    arduino-cli compile --fqbn arduino:avr:uno firmware/puppet_muscle
fi

printf '\n\033[32mSetup complete.\033[0m\n'
echo "  ./run.sh                     start the show (webcam, mock backend)"
echo "  ./run.sh --backend serial    start it on the real rig"
if [ "${1:-}" = "--firmware" ]; then
    echo "  ./upload_firmware.sh         flash the Arduino (stop run.sh first)"
else
    echo "  ./setup.sh --firmware        also set up the Arduino toolchain"
fi

#!/usr/bin/env bash
# Compile the firmware and flash it to the Arduino Uno. Run ./setup.sh --firmware once first.
#
#     ./upload_firmware.sh                       finds the Arduino's port
#     ./upload_firmware.sh /dev/cu.usbmodem1101  or name it
#
# Stop anything using the port first (run.sh, the bench tools, a serial monitor).
set -euo pipefail
cd "$(dirname "$0")"

command -v arduino-cli >/dev/null 2>&1 || { echo "arduino-cli not found. Run: ./setup.sh --firmware"; exit 1; }
PORT="${1:-$(.venv/bin/python -c 'from puppet.output.backends import find_arduino_port; print(find_arduino_port() or "")')}"
[ -n "$PORT" ] || { echo "No Arduino found. Plug it in, or pass the port."; exit 1; }

echo "Flashing the Arduino on $PORT"
arduino-cli compile --fqbn arduino:avr:uno firmware/puppet_muscle
arduino-cli upload -p "$PORT" --fqbn arduino:avr:uno firmware/puppet_muscle
echo "Done."

#!/usr/bin/env bash
# Start the show. Arguments pass through, e.g. ./run.sh --backend serial
set -euo pipefail
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || { echo "Not set up yet. Run ./setup.sh first."; exit 1; }
exec .venv/bin/python -m puppet "$@"

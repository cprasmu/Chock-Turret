#!/usr/bin/env bash
# ChocTurret: install the web UI server's Python packages into the repo's .venv (run once).
# Needs the Kinect + vision setup done first (software/kinect/setup_mac.sh, software/vision/setup_vision.sh).
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
PY="$REPO/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "No .venv found: run software/kinect/setup_mac.sh first." >&2
  exit 1
fi
"$PY" -m pip install --upgrade "fastapi>=0.110" "uvicorn[standard]>=0.29"
"$PY" -c "import fastapi, uvicorn; print('OK: fastapi', fastapi.__version__, '/ uvicorn', uvicorn.__version__)"
echo
echo "Start it with:  .venv/bin/python software/server/server.py          (Kinect)"
echo "           or:  .venv/bin/python software/server/server.py --sim    (no hardware)"

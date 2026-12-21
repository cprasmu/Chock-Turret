#!/usr/bin/env bash
# ChocTurret: add pose detection (MediaPipe) to the repo's .venv.
# Run after software/kinect/setup_mac.sh:   bash software/vision/setup_vision.sh

set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
PY="$REPO/.venv/bin/python"

if [ ! -x "$PY" ]; then
  echo "No .venv yet: run  bash software/kinect/setup_mac.sh  first."
  exit 1
fi

echo "==> Installing MediaPipe into .venv"
"$PY" -m pip install --upgrade mediapipe

if [ "$(uname)" = "Darwin" ]; then
  echo "==> Installing pyobjc-framework-AVFoundation (lets scripts find cameras by name)"
  "$PY" -m pip install --upgrade pyobjc-framework-AVFoundation
fi

# MediaPipe may pull in opencv-contrib-python alongside our opencv-python.
# Two OpenCV packages in one environment overwrite each other's files, so keep only one.
if "$PY" -m pip show opencv-contrib-python >/dev/null 2>&1; then
  echo "==> Keeping opencv-contrib-python only (removing the duplicate opencv-python)"
  "$PY" -m pip uninstall -y opencv-python
  "$PY" -m pip install --force-reinstall --no-deps opencv-contrib-python
fi

echo "==> Downloading the pose model"
mkdir -p "$HERE/models"
MODEL="$HERE/models/pose_landmarker_full.task"
if [ ! -s "$MODEL" ]; then
  curl -L --fail -o "$MODEL" \
    "https://huggingface.co/litert-community/MediaPipe-PoseLandmarker-Full/resolve/main/pose_landmarker_full.task"
fi
ls -lh "$MODEL"

echo "==> Checking everything imports together"
if ! "$PY" -c 'import freenect, mediapipe, cv2, numpy; print("OK: mediapipe", mediapipe.__version__, "| OpenCV", cv2.__version__, "| NumPy", numpy.__version__)'; then
  echo
  echo "Import failed. If the error mentions NumPy, MediaPipe changed the NumPy version:"
  echo "re-run  bash software/kinect/setup_mac.sh  to rebuild the Kinect module, then try again."
  exit 1
fi

printf '\nDone. Run:  %s %s/pose_test.py\n' "$PY" "$HERE"

#!/usr/bin/env bash
# ChocTurret: set up Kinect V1 + Python on macOS (Apple silicon or Intel).
#
# What it does:
#   1. Installs libfreenect (Kinect V1 driver) and build tools with Homebrew
#   2. Creates a Python virtual environment at <repo>/.venv
#   3. Downloads the libfreenect source (for its Python wrapper)
#   4. Builds the Python 3 wrapper against that venv
#   5. Installs the wrapper into the venv and checks it imports
#
# Run from anywhere:  bash software/kinect/setup_mac.sh
# Safe to re-run: finished steps are skipped or repeated harmlessly.

set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
VENV="$REPO/.venv"
TP="$HERE/third_party"
PY="$VENV/bin/python"

step() { printf '\n==> %s\n' "$*"; }

if ! command -v brew >/dev/null 2>&1; then
  echo "Homebrew not found. Install it from https://brew.sh and re-run this script."
  exit 1
fi

step "1/5 Homebrew packages (libfreenect, libusb, cmake, pkg-config)"
brew install libfreenect libusb cmake pkg-config

step "2/5 Python virtual environment at $VENV"
if [ ! -x "$PY" ]; then
  python3 -m venv "$VENV"
fi
"$PY" -m pip install --upgrade pip
"$PY" -m pip install numpy cython opencv-python setuptools

step "3/5 libfreenect source (for the Python wrapper)"
mkdir -p "$TP"
if [ ! -d "$TP/libfreenect" ]; then
  git clone --depth 1 https://github.com/OpenKinect/libfreenect.git "$TP/libfreenect"
fi

step "4/5 Build the Python 3 wrapper"
BUILD="$TP/libfreenect/build"
mkdir -p "$BUILD"
cd "$BUILD"
# Put the venv first on PATH so CMake finds the venv's python and cython.
export PATH="$VENV/bin:$PATH"
cmake .. \
  -DBUILD_PYTHON3=ON \
  -DBUILD_C_SYNC=ON \
  -DBUILD_EXAMPLES=OFF \
  -DBUILD_FAKENECT=OFF \
  -DPython3_EXECUTABLE="$PY" \
  -DPYTHON_EXECUTABLE="$PY" \
  -DCMAKE_PREFIX_PATH="$(brew --prefix)"
make -j"$(sysctl -n hw.ncpu)"

step "5/5 Install the wrapper into the venv"
SO="$(find "$BUILD" -name 'freenect*.so' | head -n 1)"
if [ -z "$SO" ]; then
  echo "Build finished but no freenect*.so was found. Copy the output above into the chat."
  exit 1
fi
SITE="$("$PY" -c 'import sysconfig; print(sysconfig.get_paths()["platlib"])')"
cp "$SO" "$SITE/"
echo "Installed $(basename "$SO") into $SITE"
echo "(It links to libraries in $BUILD/lib, so keep the third_party folder.)"

"$PY" -c 'import freenect, numpy, cv2; print("OK: freenect", freenect.__file__, "| numpy", numpy.__version__, "| OpenCV", cv2.__version__)'

printf '\nDone. Next:\n'
printf '  1. Hardware check (no Python):   freenect-glview\n'
printf '  2. Python test:                  %s %s/kinect_test.py\n' "$PY" "$HERE"

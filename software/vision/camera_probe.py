#!/usr/bin/env python3
"""ChocTurret: list the cameras macOS sees and test each OpenCV camera index.

Run:  .venv/bin/python software/vision/camera_probe.py
Paste the output into the chat if a camera won't show a picture.
"""

import os

# OpenCV on macOS tries to request camera permission itself, which can hang when run
# from a script. VS Code / Terminal already hold the permission, so skip that request.
os.environ.setdefault("OPENCV_AVFOUNDATION_SKIP_AUTH", "1")

import subprocess
import sys
import time

import cv2

MAX_INDEX = 5


def macos_cameras():
    try:
        out = subprocess.run(["system_profiler", "SPCameraDataType"],
                             capture_output=True, text=True, timeout=20).stdout
    except Exception as e:  # noqa: BLE001 - diagnostic script
        return f"(couldn't run system_profiler: {e})"
    names = [l.strip().rstrip(":") for l in out.splitlines()
             if l.startswith("    ") and not l.startswith("      ") and l.strip().endswith(":")]
    return names or out.strip() or "(none listed)"


def probe(index):
    backend = cv2.CAP_AVFOUNDATION if sys.platform == "darwin" else cv2.CAP_ANY
    t0 = time.time()
    cap = cv2.VideoCapture(index, backend)
    opened = cap.isOpened()
    result = {"index": index, "opened": opened, "open_s": round(time.time() - t0, 1)}
    if not opened:
        return result
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    good, shapes, means = 0, set(), []
    t1 = time.time()
    for _ in range(30):  # ~1 s: cameras often send a few empty/black frames first
        ok, frame = cap.read()
        if ok and frame is not None and frame.size:
            good += 1
            shapes.add(frame.shape)
            means.append(float(frame.mean()))
    cap.release()
    result.update(frames_ok=f"{good}/30", read_s=round(time.time() - t1, 1),
                  shapes=sorted(shapes),
                  brightness_last=round(means[-1], 1) if means else None,
                  brightness_max=round(max(means), 1) if means else None)
    return result


def main():
    print("Python:", sys.version.split()[0], "| OpenCV:", cv2.__version__, "| platform:", sys.platform)
    print("\nCameras macOS reports:")
    cams = macos_cameras()
    if isinstance(cams, list):
        for c in cams:
            print("  -", c)
    else:
        print(cams)
    print("\nOpenCV index test (brightness 0 = black picture, ~100+ = normal):")
    for i in range(MAX_INDEX):
        print(f"  trying index {i} ...", flush=True)
        r = probe(i)
        print("  ", r)
    print("\nDone. If a camera's light came on during the test, note which index it was.")


if __name__ == "__main__":
    main()

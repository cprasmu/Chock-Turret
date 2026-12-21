#!/usr/bin/env python3
"""ChocTurret: Kinect + Logitech C930 side-by-side test.

Left: Kinect colour image. Right: the webcam (Logi C920e), scaled to the same height.
Shows each camera's frame rate and resolution, so you can compare the views
(the C930 is wider) and line the two cameras up.

Keys (video window focused):
    c         try the next webcam (if the wrong camera shows, e.g. an iPhone)
    g         toggle a centre crosshair + grid on both views (for aligning the cameras)
    s         save a snapshot of both views to <repo>/captures/
    q / Esc   quit

Run:  .venv/bin/python software/vision/dual_camera_test.py [--name PATTERN] [--cam N]

By default it looks for a camera whose name contains "logi", "c920" or "c930" (case-insensitive),
using macOS's camera list (needs pyobjc-framework-AVFoundation, installed by
setup_vision.sh), and skips any camera that only delivers black frames.

macOS asks for camera permission the first time (for Terminal or VS Code).
If the webcam view stays black, allow it in System Settings > Privacy & Security > Camera
and run again.
"""

import os

# OpenCV on macOS tries to request camera permission itself, which can hang when run
# from a script. VS Code / Terminal already hold the permission, so skip that request.
os.environ.setdefault("OPENCV_AVFOUNDATION_SKIP_AUTH", "1")

import argparse
import re
import signal
import sys
import time
from pathlib import Path

import cv2
import numpy as np

try:
    import freenect
except ImportError:
    sys.exit("Can't import freenect: run software/kinect/setup_mac.sh first (and use the repo's .venv python).")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kinect"))
from kinect_reset import release_kinect, start_kinect  # noqa: E402
REPO = Path(__file__).resolve().parents[2]
CAPTURES = REPO / "captures"
WINDOW = "ChocTurret cameras (Kinect | webcam)"
WEBCAM_W, WEBCAM_H = 1280, 720   # fallback size; see SIZE_ATTEMPTS
MAX_CAM_INDEX = 5
DEFAULT_NAME = r"logi|c9[23]0"  # matches "Logitech ...", "Logi ...", "C920e", "C930e" (case-insensitive)


def _stop_cleanly(signum, frame):
    """VS Code's stop button sends SIGTERM: exit normally so the Kinect is released."""
    raise KeyboardInterrupt


signal.signal(signal.SIGTERM, _stop_cleanly)


def avf_cameras():
    """Camera names from macOS (AVFoundation), or None if unavailable."""
    if sys.platform != "darwin":
        return None
    try:
        import AVFoundation  # from pyobjc-framework-AVFoundation
    except ImportError:
        return None
    devs = AVFoundation.AVCaptureDevice.devicesWithMediaType_(AVFoundation.AVMediaTypeVideo) or []
    return [(str(d.localizedName()), str(d.uniqueID())) for d in devs]


# Resolution attempts, in order (None = the camera's own default).
# On Peter's Mac the Logi C920e only delivers frames through OpenCV at 640x480 (its default
# and 1280x720 give "light on, no frames", probably formats OpenCV's macOS backend can't
# decode), so 640x480 goes first. It also matches the Kinect's 640x480 colour image.
SIZE_ATTEMPTS = [(640, 480), None, (WEBCAM_W, WEBCAM_H)]


def _try_open(index, size, wait_s):
    backend = cv2.CAP_AVFOUNDATION if sys.platform == "darwin" else cv2.CAP_ANY
    cap = cv2.VideoCapture(index, backend)
    if not cap.isOpened():
        return None, 0, 0.0
    if size is not None:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, size[0])
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, size[1])
    t0, got, best = time.time(), 0, 0.0
    while time.time() - t0 < wait_s:
        ok, frame = cap.read()
        if ok and frame is not None and frame.size:
            got += 1
            best = max(best, float(frame.mean()))
            if best > 10 and got >= 3:   # clearly a live picture: stop waiting
                break
    if got == 0:
        cap.release()
        return None, 0, 0.0
    return cap, got, best


def open_webcam(index, wait_s=4.0):
    """Open a camera index; return (cap, brightness, how) if it delivers frames.

    Tries the camera's default resolution first, then 1280x720, then 640x480.
    Webcams often send dark frames while auto-exposure settles, so any camera that
    is delivering frames is accepted.
    """
    for size in SIZE_ATTEMPTS:
        how = "camera default" if size is None else f"requested {size[0]}x{size[1]}"
        cap, got, best = _try_open(index, size, wait_s)
        if cap is not None:
            return cap, best, how
        print(f"      no frames with {how}", flush=True)
    return None, None, None


def candidate_indices(pattern):
    """Index order to try: cameras whose name matches first, then the rest."""
    cams = avf_cameras()
    order = []
    if cams:
        rx = re.compile(pattern, re.IGNORECASE)
        print("Cameras macOS reports:", ", ".join(n for n, _ in cams), flush=True)
        # OpenCV numbers cameras in macOS's list order (some builds sort by ID), so try both.
        for listing in (cams, sorted(cams, key=lambda c: c[1])):
            for i, (name, _) in enumerate(listing):
                if rx.search(name) and i not in order:
                    order.append(i)
        if not order:
            print(f"No camera name matches '{pattern}'; trying every camera.")
    else:
        print("(Camera names unavailable: run software/vision/setup_vision.sh to install "
              "pyobjc-framework-AVFoundation. Trying every camera.)")
    return order + [i for i in range(MAX_CAM_INDEX) if i not in order], cams


def find_webcam(pattern, first=None, skip=()):
    order, cams = candidate_indices(pattern)
    if first is not None:
        order = [first] + [i for i in order if i != first]
    for i in order:
        if i in skip:
            continue
        print(f"  trying camera index {i} ...", flush=True)
        t0 = time.time()
        cap, brightness, how = open_webcam(i)
        if cap is None:
            print(f"    index {i}: no frames ({time.time() - t0:.1f} s)", flush=True)
            continue
        note = "" if brightness > 10 else "  (very dark: lens covered or still adjusting?)"
        print(f"    index {i}: frames OK with {how}, brightness {brightness:.0f}{note} ({time.time() - t0:.1f} s)", flush=True)
        name = cams[i][0] if cams and i < len(cams) else "camera"
        if cams and not re.search(pattern, name, re.IGNORECASE):
            print(f"  NOTE: the camera matching '{pattern}' gave no frames, so this is a fallback "
                  f"({name}). Press c to try others.", flush=True)
        return i, cap, name
    return None, None, None


def text(img, msg, org, scale=0.6, colour=(255, 255, 255)):
    cv2.putText(img, msg, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 4)
    cv2.putText(img, msg, org, cv2.FONT_HERSHEY_SIMPLEX, scale, colour, 2)


def grid(img):
    h, w = img.shape[:2]
    for k in (1, 2, 3):
        cv2.line(img, (w * k // 4, 0), (w * k // 4, h), (80, 80, 80), 1)
        cv2.line(img, (0, h * k // 4), (w, h * k // 4), (80, 80, 80), 1)
    cv2.drawMarker(img, (w // 2, h // 2), (0, 255, 255), cv2.MARKER_CROSS, 30, 2)


class Rate:
    def __init__(self):
        self.n, self.t0, self.fps = 0, time.time(), 0.0

    def tick(self):
        self.n += 1
        if time.time() - self.t0 >= 1.0:
            self.fps, self.n, self.t0 = self.n / (time.time() - self.t0), 0, time.time()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default=DEFAULT_NAME,
                    help="regex for the webcam name (default: logi|c920|c930, case-insensitive)")
    ap.add_argument("--cam", type=int, default=None, help="webcam index to try first")
    args = ap.parse_args()

    if not start_kinect(freenect):
        print("No frames from the Kinect, even after a USB reset: check power/USB "
              "(see software/kinect/README.md).")
        return 1

    cam_index, cap, cam_name = find_webcam(args.name, args.cam)
    if cap is None:
        print("No webcam delivered a picture. Check the C930 is plugged in, that no other app "
              "(FaceTime, Photo Booth) is using it, and that VS Code / Terminal has camera "
              "permission. Then run software/vision/camera_probe.py and paste its output.")
    else:
        print(f"Using webcam index {cam_index} ({cam_name}): "
              f"{int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))}x{int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))}. "
              "Press c if this is the wrong camera.")

    show_grid = False
    k_rate, w_rate = Rate(), Rate()
    try:
        while True:
            kv = freenect.sync_get_video()
            if kv is None:
                print("Lost the Kinect feed.")
                return 1
            kin = cv2.cvtColor(kv[0], cv2.COLOR_RGB2BGR)
            k_rate.tick()
            kh = kin.shape[0]

            if cap is not None:
                ok, web = cap.read()
                if ok and web is not None:
                    w_rate.tick()
                    wh, ww = web.shape[:2]
                    web_small = cv2.resize(web, (int(ww * kh / wh), kh))
                    web_label = f"{cam_name} (cam {cam_index}) {ww}x{wh}  {w_rate.fps:.0f} fps"
                else:
                    web_small = np.zeros((kh, int(kh * 16 / 9), 3), np.uint8)
                    web_label = f"cam {cam_index}: no frame"
            else:
                web_small = np.zeros((kh, int(kh * 16 / 9), 3), np.uint8)
                web_label = "no webcam"

            if show_grid:
                grid(kin)
                grid(web_small)
            text(kin, f"Kinect 640x480  {k_rate.fps:.0f} fps", (10, 25))
            text(web_small, web_label, (10, 25))
            both = np.hstack([kin, web_small])
            cv2.imshow(WINDOW, both)

            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if key == ord("g"):
                show_grid = not show_grid
            if key == ord("c"):
                if cap is not None:
                    cap.release()
                tried = {cam_index} if cam_index is not None else set()
                cam_index, cap, cam_name = find_webcam(args.name, skip=tried)
                if cap is None:  # nothing else works: go back to the previous one
                    cam_index, cap, cam_name = find_webcam(args.name)
                print("Using webcam index", cam_index, cam_name)
            if key == ord("s"):
                CAPTURES.mkdir(exist_ok=True)
                stamp = time.strftime("%Y%m%d_%H%M%S")
                cv2.imwrite(str(CAPTURES / f"cameras_{stamp}.png"), both)
                print("Saved", stamp)
    finally:
        if cap is not None:
            cap.release()
        cv2.destroyAllWindows()
        release_kinect(freenect)      # stop, release, then USB-reset so the next start is clean
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nStopped; cameras released.")
        sys.exit(0)

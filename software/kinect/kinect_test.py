#!/usr/bin/env python3
"""ChocTurret: Kinect V1 smoke test.

Shows the Kinect's colour image and a colourised depth image side by side,
with the distance to whatever is at the centre of the view.

Keys (with the video window focused):
    q / Esc   quit
    s         save a snapshot (colour PNG + raw depth .npy) to <repo>/captures/

Run:  .venv/bin/python software/kinect/kinect_test.py
"""

import sys
import time
from pathlib import Path

import cv2
import numpy as np

try:
    import freenect
except ImportError:
    sys.exit("Can't import freenect. Run software/kinect/setup_mac.sh first, "
             "and run this with the repo's .venv python.")

REPO = Path(__file__).resolve().parents[2]
CAPTURES = REPO / "captures"

# Prefer depth in millimetres if this build of the wrapper offers it;
# otherwise use raw 11-bit values and convert.
DEPTH_MM = getattr(freenect, "DEPTH_MM", None)
DEPTH_FMT = DEPTH_MM if DEPTH_MM is not None else freenect.DEPTH_11BIT

NEAR_MM, FAR_MM = 500, 4000  # colour scale range for the depth view


def raw11_to_mm(raw):
    """Approximate conversion of Kinect V1 raw 11-bit depth to millimetres."""
    raw = raw.astype(np.float32)
    with np.errstate(divide="ignore", invalid="ignore"):
        mm = 1000.0 / (raw * -0.0030711016 + 3.3309495161)
    mm[(raw >= 2047) | (mm <= 0)] = 0
    return mm


def depth_in_mm(depth):
    if DEPTH_FMT == DEPTH_MM:
        return depth.astype(np.float32)  # 0 means "no reading"
    return raw11_to_mm(depth)


def colourise(mm):
    valid = mm > 0
    scaled = np.clip((mm - NEAR_MM) / (FAR_MM - NEAR_MM), 0, 1)
    img8 = (255 * (1 - scaled)).astype(np.uint8)  # near = warm, far = cool
    out = cv2.applyColorMap(img8, cv2.COLORMAP_TURBO)
    out[~valid] = 0
    return out


def centre_distance(mm, half=4):
    h, w = mm.shape
    patch = mm[h // 2 - half:h // 2 + half + 1, w // 2 - half:w // 2 + half + 1]
    good = patch[patch > 0]
    return float(np.median(good)) if good.size else None


def grab():
    d = freenect.sync_get_depth(format=DEPTH_FMT)
    v = freenect.sync_get_video()
    if d is None or v is None:
        return None, None
    return d[0], v[0]


def troubleshoot():
    print(
        "\nNo frames from the Kinect. Check:\n"
        "  - The Kinect's 12 V power adapter is plugged in (USB alone isn't enough)\n"
        "  - It's plugged straight into the Mac, not through a hub\n"
        "  - No other app is using it (quit freenect-glview etc.)\n"
        "  - Unplug the 12 V power for 5 s and plug it back in\n"
        "  - Try:  freenect-glview   (if that fails too, it's a driver/USB issue, not Python)\n"
    )


def main():
    print("Depth format:", "millimetres" if DEPTH_FMT == DEPTH_MM else "raw 11-bit (converted)")
    depth, video = grab()
    if depth is None:
        troubleshoot()
        return 1
    print(f"Colour frame {video.shape}, depth frame {depth.shape}. Press q to quit, s to snapshot.")

    frames, t0, fps = 0, time.time(), 0.0
    try:
        while True:
            depth, video = grab()
            if depth is None:
                troubleshoot()
                return 1
            mm = depth_in_mm(depth)
            rgb = cv2.cvtColor(video, cv2.COLOR_RGB2BGR)
            dep = colourise(mm)

            h, w = mm.shape
            for img in (rgb, dep):
                cv2.drawMarker(img, (w // 2, h // 2), (255, 255, 255), cv2.MARKER_CROSS, 24, 2)
            dist = centre_distance(mm)
            label = f"centre: {dist / 1000:.2f} m" if dist else "centre: no reading"
            cv2.putText(dep, label, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
            cv2.putText(rgb, f"{fps:.1f} fps", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)

            cv2.imshow("ChocTurret Kinect test (colour | depth)", np.hstack([rgb, dep]))

            frames += 1
            if time.time() - t0 >= 1.0:
                fps, frames, t0 = frames / (time.time() - t0), 0, time.time()

            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if key == ord("s"):
                CAPTURES.mkdir(exist_ok=True)
                stamp = time.strftime("%Y%m%d_%H%M%S")
                cv2.imwrite(str(CAPTURES / f"kinect_{stamp}_rgb.png"), rgb)
                np.save(CAPTURES / f"kinect_{stamp}_depth.npy", depth)
                print("Saved snapshot", stamp, "to", CAPTURES)
    finally:
        freenect.sync_stop()
        cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    sys.exit(main())

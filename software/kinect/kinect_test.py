#!/usr/bin/env python3
"""ChocTurret: Kinect V1 smoke test.

Shows the Kinect's colour image and a colourised depth image side by side,
with the distance to whatever is at the centre of the view, plus controls for
the Kinect's built-in tilt motor.

Controls (with the video window focused):
    Tilt slider   drag to set the tilt angle (-27 .. +27 degrees)
    Up / Down     tilt up / down 2 degrees (also: w = up, z = down)
    0             level (0 degrees)
    l             cycle the Kinect's LED colour
    s             save a snapshot (colour PNG + raw depth .npy) to <repo>/captures/
    q / Esc       quit (returns the Kinect to level)

Run:  .venv/bin/python software/kinect/kinect_test.py
"""

import ctypes
import glob
import signal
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kinect"))
from kinect_reset import release_kinect, start_kinect  # noqa: E402
REPO = Path(__file__).resolve().parents[2]
CAPTURES = REPO / "captures"
WINDOW = "ChocTurret Kinect test (colour | depth)"

# Prefer depth in millimetres if this build of the wrapper offers it;
# otherwise use raw 11-bit values and convert.
DEPTH_MM = getattr(freenect, "DEPTH_MM", None)
DEPTH_FMT = DEPTH_MM if DEPTH_MM is not None else freenect.DEPTH_11BIT

NEAR_MM, FAR_MM = 500, 4000  # colour scale range for the depth view

TILT_LIMIT = 27       # degrees; the motor's physical range is about +/-27
TILT_STEP = 2         # degrees per key press
TILT_MIN_GAP_S = 0.3  # don't send motor commands faster than this

# Arrow-key codes from cv2.waitKeyEx on macOS, Linux and Windows.
KEYS_UP = {63232, 65362, 2490368, 0x260000}
KEYS_DOWN = {63233, 65364, 2621440, 0x280000}

LEDS = [("off", 0), ("green", 1), ("red", 2), ("yellow", 3),
        ("blink green", 4), ("blink red/yellow", 6)]


def _stop_cleanly(signum, frame):
    """VS Code's stop button and `kill` send SIGTERM; turn it into a normal exit so
    the finally-block releases the Kinect (otherwise it can get stuck until power-cycled)."""
    raise KeyboardInterrupt


signal.signal(signal.SIGTERM, _stop_cleanly)


# ---------------------------------------------------------------- tilt motor
class RawTiltState(ctypes.Structure):
    """Mirror of libfreenect's freenect_raw_tilt_state."""
    _fields_ = [("accelerometer_x", ctypes.c_int16),
                ("accelerometer_y", ctypes.c_int16),
                ("accelerometer_z", ctypes.c_int16),
                ("tilt_angle", ctypes.c_int8),
                ("tilt_status", ctypes.c_int)]


TILT_STATUS = {0: "stopped", 1: "at limit", 4: "moving"}


class Tilt:
    """Kinect tilt motor + LED via libfreenect's C sync API.

    The Python wrapper only exposes tilt through its async API, so we call
    the same libfreenect_sync library the wrapper already has loaded; it
    shares the open device with sync_get_depth / sync_get_video.
    """

    def __init__(self):
        self.lib = None
        self.target = 0
        self.sent = None
        self.last_send = 0.0
        self.led_index = 1
        path = self._find_lib()
        if path is None:
            print("Tilt control unavailable: couldn't find libfreenect_sync.")
            return
        lib = ctypes.CDLL(path)
        lib.freenect_sync_set_tilt_degs.argtypes = [ctypes.c_int, ctypes.c_int]
        lib.freenect_sync_set_tilt_degs.restype = ctypes.c_int
        lib.freenect_sync_get_tilt_state.argtypes = [
            ctypes.POINTER(ctypes.POINTER(RawTiltState)), ctypes.c_int]
        lib.freenect_sync_get_tilt_state.restype = ctypes.c_int
        lib.freenect_sync_set_led.argtypes = [ctypes.c_int, ctypes.c_int]
        lib.freenect_sync_set_led.restype = ctypes.c_int
        self.lib = lib

    @staticmethod
    def _find_lib():
        here = Path(__file__).resolve().parent
        patterns = [
            str(here / "third_party/libfreenect/build/lib/libfreenect_sync.0.dylib"),
            str(here / "third_party/libfreenect/build/lib/libfreenect_sync.so.0"),
            str(here / "third_party/libfreenect/build/lib/libfreenect_sync*.dylib"),
            str(here / "third_party/libfreenect/build/lib/libfreenect_sync*.so*"),
        ]
        for pat in patterns:
            hits = sorted(glob.glob(pat))
            if hits:
                return hits[0]
        return None

    @property
    def available(self):
        return self.lib is not None

    def set_target(self, degrees):
        self.target = int(max(-TILT_LIMIT, min(TILT_LIMIT, round(degrees))))

    def service(self):
        """Send the target to the motor if it changed (rate-limited)."""
        if not self.available or self.target == self.sent:
            return
        now = time.time()
        if now - self.last_send < TILT_MIN_GAP_S:
            return
        if self.lib.freenect_sync_set_tilt_degs(self.target, 0) == 0:
            self.sent = self.target
        self.last_send = now

    def state(self):
        """Return (reported angle in degrees or None, status text)."""
        if not self.available:
            return None, "n/a"
        ptr = ctypes.POINTER(RawTiltState)()
        if self.lib.freenect_sync_get_tilt_state(ctypes.byref(ptr), 0) != 0 or not ptr:
            return None, "no data"
        s = ptr.contents
        angle = None if s.tilt_angle == -128 else s.tilt_angle / 2.0
        return angle, TILT_STATUS.get(s.tilt_status, str(s.tilt_status))

    def next_led(self):
        if not self.available:
            return None
        self.led_index = (self.led_index + 1) % len(LEDS)
        name, code = LEDS[self.led_index]
        self.lib.freenect_sync_set_led(code, 0)
        return name


# ---------------------------------------------------------------- depth view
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
        "  - 'send_cmd: ... control transfer failed' means the Kinect is stuck. This script already\n"
        "    tried a USB reset; if that didn't help, unplug its 12 V power and USB for ~30 s.\n"
    )


def text(img, msg, y, scale=0.7):
    cv2.putText(img, msg, (10, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 4)
    cv2.putText(img, msg, (10, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), 2)


# ---------------------------------------------------------------- main loop
def main():
    print("Depth format:", "millimetres" if DEPTH_FMT == DEPTH_MM else "raw 11-bit (converted)")
    if not start_kinect(freenect):
        troubleshoot()
        return 1
    depth, video = grab()
    if depth is None:
        troubleshoot()
        return 1
    print(f"Colour frame {video.shape}, depth frame {depth.shape}.")

    tilt = Tilt()
    cv2.namedWindow(WINDOW)
    if tilt.available:
        # Slider position 0..2*LIMIT maps to -LIMIT..+LIMIT degrees.
        def on_slider(pos):
            tilt.set_target(pos - TILT_LIMIT)
        cv2.createTrackbar("Tilt", WINDOW, TILT_LIMIT, 2 * TILT_LIMIT, on_slider)
        tilt.set_target(0)
        print("Tilt: slider, Up/Down arrows (or w/z), 0 = level. "
              "l = LED, s = snapshot, q = quit.")
    else:
        print("Keys: s = snapshot, q = quit.")

    frames, t0, fps = 0, time.time(), 0.0
    led_msg, led_msg_until = "", 0.0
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
            text(dep, f"centre: {dist / 1000:.2f} m" if dist else "centre: no reading", 30)
            text(rgb, f"{fps:.1f} fps", 30)
            if tilt.available:
                tilt.service()
                angle, status = tilt.state()
                shown = f"{angle:+.1f}" if angle is not None else "?"
                text(rgb, f"tilt: target {tilt.target:+d}  reported {shown} deg ({status})", 60)
            if time.time() < led_msg_until:
                text(rgb, led_msg, 90)

            cv2.imshow(WINDOW, np.hstack([rgb, dep]))

            frames += 1
            if time.time() - t0 >= 1.0:
                fps, frames, t0 = frames / (time.time() - t0), 0, time.time()

            key = cv2.waitKeyEx(1)
            if key == -1:
                continue
            ch = key & 0xFF
            if ch in (ord("q"), 27):
                break
            if ch == ord("s"):
                CAPTURES.mkdir(exist_ok=True)
                stamp = time.strftime("%Y%m%d_%H%M%S")
                cv2.imwrite(str(CAPTURES / f"kinect_{stamp}_rgb.png"), rgb)
                np.save(CAPTURES / f"kinect_{stamp}_depth.npy", depth)
                print("Saved snapshot", stamp, "to", CAPTURES)
            if tilt.available:
                new = None
                if key in KEYS_UP or ch == ord("w"):
                    new = tilt.target + TILT_STEP
                elif key in KEYS_DOWN or ch == ord("z"):
                    new = tilt.target - TILT_STEP
                elif ch == ord("0"):
                    new = 0
                elif ch == ord("l"):
                    led_msg, led_msg_until = f"LED: {tilt.next_led()}", time.time() + 2
                if new is not None:
                    tilt.set_target(new)
                    cv2.setTrackbarPos("Tilt", WINDOW, tilt.target + TILT_LIMIT)
    finally:
        if tilt.available:
            tilt.lib.freenect_sync_set_tilt_degs(0, 0)
            time.sleep(0.2)
        cv2.destroyAllWindows()
        release_kinect(freenect)      # stop, release, then USB-reset so the next start is clean
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nStopped; Kinect released.")
        sys.exit(0)

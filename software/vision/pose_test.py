#!/usr/bin/env python3
"""ChocTurret: pose detection prototype (Kinect V1 + MediaPipe).

For everyone in view it shows:
  - a skeleton (shoulders, arms, hips) and a person ID
  - the mouth position, with its distance and 3D position from the Kinect depth
  - WAVE when that person waves their LEFT hand (wrist above shoulder, swinging side to side)
  - CANCEL when they hold both hands above their head

Keys (video window focused):
    d         toggle the small depth view
    s         save a snapshot to <repo>/captures/
    q / Esc   quit

Run:  .venv/bin/python software/vision/pose_test.py
"""

import math
import signal
import sys
import time
import urllib.request
from collections import deque
from pathlib import Path

import cv2
import numpy as np

try:
    import freenect
except ImportError:
    sys.exit("Can't import freenect: run software/kinect/setup_mac.sh first (and use the repo's .venv python).")
try:
    import mediapipe as mp
except ImportError:
    sys.exit("Can't import mediapipe: run software/vision/setup_vision.sh first.")

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CAPTURES = REPO / "captures"
MODELS = HERE / "models"
MODEL_NAME = "full"  # lite = fastest, full = balanced, heavy = most accurate
MODEL_URLS = {
    "lite": "https://huggingface.co/litert-community/MediaPipe-PoseLandmarker-Lite/resolve/main/pose_landmarker_lite.task",
    "full": "https://huggingface.co/litert-community/MediaPipe-PoseLandmarker-Full/resolve/main/pose_landmarker_full.task",
    "heavy": "https://huggingface.co/litert-community/MediaPipe-PoseLandmarker-Heavy/resolve/main/pose_landmarker_heavy.task",
}
WINDOW = "ChocTurret pose test"

# Approximate Kinect V1 colour-camera intrinsics (640x480). Calibrate later.
FX = FY = 525.0
CX, CY = 319.5, 239.5

# MediaPipe pose landmark indices ("left" = the person's own left).
NOSE, MOUTH_L, MOUTH_R = 0, 9, 10
SH_L, SH_R, EL_L, EL_R, WR_L, WR_R, HIP_L, HIP_R = 11, 12, 13, 14, 15, 16, 23, 24
BONES = [(SH_L, SH_R), (SH_L, EL_L), (EL_L, WR_L), (SH_R, EL_R), (EL_R, WR_R),
         (SH_L, HIP_L), (SH_R, HIP_R), (HIP_L, HIP_R)]

VIS_MIN = 0.5            # ignore landmarks the model isn't confident about
MAX_PEOPLE = 4
TRACK_MAX_JUMP = 0.2     # max frame-to-frame move of a person's shoulders (fraction of image width)
TRACK_FORGET_S = 1.0     # drop a person not seen for this long

WAVE_WINDOW_S = 1.5      # look at the last 1.5 s of wrist movement
WAVE_AMPLITUDE = 0.35    # each swing must be >= 0.35 shoulder-widths
WAVE_REVERSALS = 2       # left-right-left = 2 direction changes
CANCEL_HOLD_S = 0.3      # both hands up for this long = cancel
BANNER_S = 1.5           # how long WAVE / CANCEL stay on screen

COLOURS = [(0, 200, 255), (255, 160, 0), (180, 0, 255), (0, 220, 120)]


def _stop_cleanly(signum, frame):
    """VS Code's stop button and `kill` send SIGTERM; turn it into a normal exit so
    the finally-block releases the Kinect (otherwise it can get stuck until power-cycled)."""
    raise KeyboardInterrupt


signal.signal(signal.SIGTERM, _stop_cleanly)


# ---------------------------------------------------------------- helpers
def ensure_model():
    MODELS.mkdir(exist_ok=True)
    path = MODELS / f"pose_landmarker_{MODEL_NAME}.task"
    if not path.exists():
        print(f"Downloading the {MODEL_NAME} pose model to {path} ...")
        urllib.request.urlretrieve(MODEL_URLS[MODEL_NAME], path)
    return path


def visible(lm, *idx):
    return all((lm[i].visibility or 0) >= VIS_MIN for i in idx)


def px(lm, i, w, h):
    return int(lm[i].x * w), int(lm[i].y * h)


def depth_at(depth_mm, u, v, half=3):
    h, w = depth_mm.shape
    if not (0 <= u < w and 0 <= v < h):
        return None
    patch = depth_mm[max(0, v - half):v + half + 1, max(0, u - half):u + half + 1]
    good = patch[patch > 0]
    return float(np.median(good)) if good.size else None


def to_3d(u, v, z_mm):
    """Pixel + depth -> camera coordinates in metres (x right, y down, z forward)."""
    z = z_mm / 1000.0
    return (u - CX) * z / FX, (v - CY) * z / FY, z


def count_reversals(xs, amp):
    """Count direction changes in xs, ignoring wiggles smaller than amp."""
    direction, ext, rev = 0, xs[0], 0
    for x in xs[1:]:
        if direction == 0:
            if x - ext >= amp:
                direction, ext = 1, x
            elif ext - x >= amp:
                direction, ext = -1, x
        elif direction == 1:
            if x > ext:
                ext = x
            elif ext - x >= amp:
                direction, ext, rev = -1, x, rev + 1
        else:
            if x < ext:
                ext = x
            elif x - ext >= amp:
                direction, ext, rev = 1, x, rev + 1
    return rev


# ---------------------------------------------------------------- tracking
class Person:
    def __init__(self, pid, centre, now):
        self.id = pid
        self.centre = centre
        self.last_seen = now
        self.lm = None
        self.wrist = deque()          # (time, left-wrist x in shoulder widths)
        self.hands_up_since = None
        self.wave_until = 0.0
        self.cancel_until = 0.0
        self.mouth = None             # (u, v, z_mm or None)

    def update_gestures(self, now):
        lm = self.lm
        # Left-hand wave: wrist above shoulder and swinging side to side.
        if visible(lm, WR_L, SH_L, SH_R) and lm[WR_L].y < lm[SH_L].y:
            sw = max(abs(lm[SH_L].x - lm[SH_R].x), 0.02)
            self.wrist.append((now, (lm[WR_L].x - lm[SH_L].x) / sw))
            while self.wrist and now - self.wrist[0][0] > WAVE_WINDOW_S:
                self.wrist.popleft()
            if len(self.wrist) >= 4 and count_reversals([x for _, x in self.wrist], WAVE_AMPLITUDE) >= WAVE_REVERSALS:
                self.wave_until = now + BANNER_S
                self.wrist.clear()
        else:
            self.wrist.clear()
        # Cancel: both wrists above the nose, held briefly.
        if visible(lm, WR_L, WR_R, NOSE) and lm[WR_L].y < lm[NOSE].y and lm[WR_R].y < lm[NOSE].y:
            if self.hands_up_since is None:
                self.hands_up_since = now
            elif now - self.hands_up_since >= CANCEL_HOLD_S:
                self.cancel_until = now + BANNER_S
        else:
            self.hands_up_since = None


class Tracker:
    """Keeps a stable ID per person by matching shoulder centres frame to frame."""

    def __init__(self):
        self.people = {}
        self.next_id = 1

    def update(self, poses, now):
        dets = []
        for lm in poses:
            c = ((lm[SH_L].x + lm[SH_R].x) / 2, (lm[SH_L].y + lm[SH_R].y) / 2)
            dets.append((c, lm))
        unmatched = set(self.people)
        for c, lm in dets:
            best, best_d = None, TRACK_MAX_JUMP
            for pid in unmatched:
                p = self.people[pid]
                d = math.dist(c, p.centre)
                if d < best_d:
                    best, best_d = pid, d
            if best is None:
                best = self.next_id
                self.next_id += 1
                self.people[best] = Person(best, c, now)
            else:
                unmatched.discard(best)
            p = self.people[best]
            p.centre, p.lm, p.last_seen = c, lm, now
            p.update_gestures(now)
        for pid in list(self.people):
            if now - self.people[pid].last_seen > TRACK_FORGET_S:
                del self.people[pid]
        return [p for p in self.people.values() if p.last_seen == now]


# ---------------------------------------------------------------- drawing
def text(img, msg, org, scale=0.6, colour=(255, 255, 255), thick=2):
    cv2.putText(img, msg, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), thick + 2)
    cv2.putText(img, msg, org, cv2.FONT_HERSHEY_SIMPLEX, scale, colour, thick)


def draw_person(img, p, now):
    h, w = img.shape[:2]
    lm = p.lm
    col = COLOURS[(p.id - 1) % len(COLOURS)]
    for a, b in BONES:
        if visible(lm, a, b):
            cv2.line(img, px(lm, a, w, h), px(lm, b, w, h), col, 3)
    for i in (SH_L, SH_R, EL_L, EL_R, WR_L, WR_R):
        if visible(lm, i):
            cv2.circle(img, px(lm, i, w, h), 5, col, -1)
    if visible(lm, WR_L):  # mark the waving hand
        text(img, "L", (px(lm, WR_L, w, h)[0] + 8, px(lm, WR_L, w, h)[1]), 0.6, col)
    if visible(lm, SH_L, SH_R):
        sx = (px(lm, SH_L, w, h)[0] + px(lm, SH_R, w, h)[0]) // 2
        sy = min(px(lm, SH_L, w, h)[1], px(lm, SH_R, w, h)[1])
        text(img, f"P{p.id}", (sx - 15, sy + 30), 0.7, col)
    if p.mouth:
        u, v, z = p.mouth
        cv2.drawMarker(img, (u, v), (0, 0, 255), cv2.MARKER_TILTED_CROSS, 18, 2)
        label = f"mouth {z / 1000:.2f} m" if z else "mouth: no depth"
        text(img, label, (u + 12, v - 8), 0.55)
    if now < p.cancel_until:
        text(img, f"P{p.id} CANCEL", (w // 2 - 110, 60), 1.2, (0, 0, 255), 3)
    elif now < p.wave_until:
        text(img, f"P{p.id} WAVE!", (w // 2 - 90, 60), 1.2, (0, 255, 0), 3)


def colourise(depth_mm):
    valid = depth_mm > 0
    scaled = np.clip((depth_mm.astype(np.float32) - 500) / 3500, 0, 1)
    out = cv2.applyColorMap((255 * (1 - scaled)).astype(np.uint8), cv2.COLORMAP_TURBO)
    out[~valid] = 0
    return out


# ---------------------------------------------------------------- main
def main():
    model = ensure_model()
    opts = mp.tasks.vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(model)),
        running_mode=mp.tasks.vision.RunningMode.VIDEO,
        num_poses=MAX_PEOPLE,
        min_pose_detection_confidence=0.5,
        min_pose_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    tracker = Tracker()
    show_depth = True
    last_ts = -1
    frames, t0, fps, infer_ms = 0, time.time(), 0.0, 0.0

    print("Starting. Stand 1.5-3.5 m from the Kinect. Wave your LEFT hand above your shoulder; "
          "both hands above your head = cancel. Keys: d depth view, s snapshot, q quit.")
    with mp.tasks.vision.PoseLandmarker.create_from_options(opts) as landmarker:
        try:
            while True:
                v = freenect.sync_get_video()
                d = freenect.sync_get_depth(format=freenect.DEPTH_REGISTERED)
                if v is None or d is None:
                    print("No frames from the Kinect: check its 12 V power and USB, then try again.")
                    return 1
                rgb, depth_mm = v[0], d[0]
                now = time.time()
                ts = max(int(time.monotonic() * 1000), last_ts + 1)
                last_ts = ts

                t_inf = time.perf_counter()
                result = landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)
                infer_ms = 0.9 * infer_ms + 0.1 * (time.perf_counter() - t_inf) * 1000

                people = tracker.update(result.pose_landmarks, now)
                img = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                h, w = img.shape[:2]
                lines = []
                for p in people:
                    lm = p.lm
                    p.mouth = None
                    if visible(lm, MOUTH_L, MOUTH_R):
                        u = int((lm[MOUTH_L].x + lm[MOUTH_R].x) / 2 * w)
                        vv = int((lm[MOUTH_L].y + lm[MOUTH_R].y) / 2 * h)
                        z = depth_at(depth_mm, u, vv)
                        p.mouth = (u, vv, z)
                        if z:
                            x3, y3, z3 = to_3d(u, vv, z)
                            lines.append(f"P{p.id} mouth: {z3:.2f} m away  (x {x3:+.2f}, y {y3:+.2f} m)")
                        else:
                            lines.append(f"P{p.id} mouth: no depth reading")
                    draw_person(img, p, now)

                if show_depth:
                    inset = cv2.resize(colourise(depth_mm), (w // 4, h // 4))
                    img[h - h // 4:h, w - w // 4:w] = inset
                text(img, f"{fps:.0f} fps  |  pose {infer_ms:.0f} ms  |  people {len(people)}", (10, 25))
                for i, line in enumerate(lines):
                    text(img, line, (10, h - 15 - 22 * (len(lines) - 1 - i)), 0.55)

                cv2.imshow(WINDOW, img)
                frames += 1
                if time.time() - t0 >= 1.0:
                    fps, frames, t0 = frames / (time.time() - t0), 0, time.time()

                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), 27):
                    break
                if key == ord("d"):
                    show_depth = not show_depth
                if key == ord("s"):
                    CAPTURES.mkdir(exist_ok=True)
                    stamp = time.strftime("%Y%m%d_%H%M%S")
                    cv2.imwrite(str(CAPTURES / f"pose_{stamp}.png"), img)
                    np.save(CAPTURES / f"pose_{stamp}_depth_registered.npy", depth_mm)
                    print("Saved", stamp)
        finally:
            freenect.sync_stop()
            cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nStopped; Kinect released.")
        sys.exit(0)

#!/usr/bin/env python3
"""ChocTurret: pose detection prototype (Kinect V1 + MediaPipe).

For everyone in view it shows:
  - a skeleton (shoulders, arms, hips) and a person ID
  - the mouth position, with its distance and 3D position from the Kinect depth
  - WAVE when that person waves their LEFT hand (wrist above shoulder, swinging side to side)
  - CANCEL when they hold both hands above their head
  - touching your NOSE with a fingertip (held ~0.5 s) saves a screenshot of the whole window
    to <repo>/captures/
  - a top-down "radar" panel: where each person stands relative to the Kinect,
    with their angle from the centre line and distance
  - AIMING: picks a target (whoever waved in the last few seconds, else the nearest person),
    solves the shot (software/ballistics) and shows the turret's aim line on the radar plus a
    side view of the predicted arc into the mouth, with pan, tilt and launch speed

Keys (video window focused):
    r         toggle the radar panel
    t         toggle the trajectory side view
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
sys.path.insert(0, str(HERE.parent / "ballistics"))
sys.path.insert(0, str(HERE.parent / "kinect"))
from kinect_reset import release_kinect, start_kinect  # noqa: E402
import ballistics  # noqa: E402  (software/ballistics/ballistics.py)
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
INDEX_L, INDEX_R = 19, 20   # index fingertips
BONES = [(SH_L, SH_R), (SH_L, EL_L), (EL_L, WR_L), (SH_R, EL_R), (EL_R, WR_R),
         (SH_L, HIP_L), (SH_R, HIP_R), (HIP_L, HIP_R)]

VIS_MIN = 0.5            # ignore landmarks the model isn't confident about
MAX_PEOPLE = 4
TRACK_MAX_JUMP = 0.2     # max frame-to-frame move of a person's shoulders (fraction of image width)
TRACK_FORGET_S = 1.0     # a person not seen for this long is "lost" (no longer shown)...
REID_WINDOW_S = 5.0      # ...but remembered this long, so they get their old ID back if they reappear
REID_MAX_M = 0.5         # ...within this distance (top-down, metres) of where they were lost

WAVE_WINDOW_S = 1.5      # look at the last 1.5 s of wrist movement
WAVE_AMPLITUDE = 0.35    # each swing must be >= 0.35 shoulder-widths
WAVE_REVERSALS = 2       # left-right-left = 2 direction changes
CANCEL_HOLD_S = 0.3      # both hands up for this long = cancel
BANNER_S = 1.5           # how long WAVE / CANCEL stay on screen
NOSE_TOUCH_DIST = 0.35   # fingertip within this many shoulder-widths of the nose = touching
NOSE_HOLD_S = 0.5        # ...held this long = take a screenshot
SNAP_COOLDOWN_S = 3.0    # minimum gap between nose-touch screenshots

COLOURS = [(0, 200, 255), (255, 160, 0), (180, 0, 255), (0, 220, 120)]

# Radar (top-down) view
KINECT_HFOV_DEG = 57.0   # Kinect depth camera's horizontal field of view (approx.)
RADAR_SIZE = 480         # panel is RADAR_SIZE x RADAR_SIZE pixels (same height as the camera image)
RADAR_RANGE_M = 4.5      # distance shown from the Kinect to the top of the panel
SMOOTH = 0.35            # position smoothing: 0 = raw (jittery), closer to 1 = smoother but laggier
TRAIL_S = 2.0            # seconds of movement trail on the radar

# Aiming
TURRET = ballistics.Turret()  # turret position relative to the Kinect + limits (edit in ballistics.py)
AIM_INTERVAL_S = 0.15         # re-solve the shot at most this often (~7 times a second)
TARGET_LOCK_S = 5.0           # after a wave, keep aiming at that person this long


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


def bearing_deg(x, z):
    """Angle left/right of the Kinect's centre line (+ = right, as seen from the Kinect)."""
    return math.degrees(math.atan2(x, z))


def elevation_deg(y, z):
    """Angle above (+) / below (-) the Kinect's centre line (camera y points down)."""
    return math.degrees(math.atan2(-y, z))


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
        self.waved_at = -1e9
        self.cancel_until = 0.0
        self.nose_since = None
        self.last_snap = -1e9
        self.snap_request = False
        self.mouth = None             # (u, v, z_mm or None)
        self.pos = None               # smoothed 3D position in metres (x right, y down, z forward)
        self.pos_src = None           # "mouth" or "chest" (fallback when the mouth has no depth)
        self.trail = deque()          # (time, x, z) for the radar trail

    def update_position(self, xyz, src, now):
        if self.pos is None:
            self.pos = xyz
        else:
            self.pos = tuple(SMOOTH * a + (1 - SMOOTH) * b for a, b in zip(self.pos, xyz))
        self.pos_src = src
        self.trail.append((now, self.pos[0], self.pos[2]))
        while self.trail and now - self.trail[0][0] > TRAIL_S:
            self.trail.popleft()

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
                self.waved_at = now
                self.wrist.clear()
        else:
            self.wrist.clear()
        # Nose touch: either index fingertip on the nose, held briefly -> screenshot request.
        touching = False
        if visible(lm, NOSE, SH_L, SH_R):
            sw = max(abs(lm[SH_L].x - lm[SH_R].x), 0.02)
            for f in (INDEX_L, INDEX_R):
                if (lm[f].visibility or 0) >= 0.3 and \
                        math.hypot(lm[f].x - lm[NOSE].x, lm[f].y - lm[NOSE].y) < NOSE_TOUCH_DIST * sw:
                    touching = True
        if touching:
            if self.nose_since is None:
                self.nose_since = now
            elif now - self.nose_since >= NOSE_HOLD_S and now - self.last_snap >= SNAP_COOLDOWN_S:
                self.snap_request = True
                self.last_snap = now
        else:
            self.nose_since = None
        # Cancel: both wrists above the nose, held briefly.
        if visible(lm, WR_L, WR_R, NOSE) and lm[WR_L].y < lm[NOSE].y and lm[WR_R].y < lm[NOSE].y:
            if self.hands_up_since is None:
                self.hands_up_since = now
            elif now - self.hands_up_since >= CANCEL_HOLD_S:
                self.cancel_until = now + BANNER_S
        else:
            self.hands_up_since = None


class Tracker:
    """Keeps a stable ID per person.

    Frame to frame, people are matched by where their shoulders are in the image. If someone
    drops out (hand over face, walking behind something) and reappears within REID_WINDOW_S
    near where they were lost (by 3D position from the depth image), they get their old ID
    back, including any wave lock, instead of a new number.
    """

    def __init__(self):
        self.people = {}      # currently tracked
        self.lost = {}        # recently lost: id -> Person
        self.next_id = 1

    @staticmethod
    def _floor_pos(lm, depth_mm):
        """Top-down (x, z) in metres of the chest, or None without a depth reading."""
        if depth_mm is None or not visible(lm, SH_L, SH_R):
            return None
        h, w = depth_mm.shape
        u = int((lm[SH_L].x + lm[SH_R].x) / 2 * w)
        v = int((lm[SH_L].y + lm[SH_R].y) / 2 * h)
        z = depth_at(depth_mm, u, v, half=5)
        if not z:
            return None
        x, _, zz = to_3d(u, v, z)
        return (x, zz)

    @staticmethod
    def _last_floor_pos(p):
        return (p.pos[0], p.pos[2]) if p.pos is not None else None

    def update(self, poses, now, depth_mm=None):
        dets = []
        for lm in poses:
            c = ((lm[SH_L].x + lm[SH_R].x) / 2, (lm[SH_L].y + lm[SH_R].y) / 2)
            dets.append((c, lm, self._floor_pos(lm, depth_mm)))

        unmatched = set(self.people)
        leftovers = []
        # 1. match to currently tracked people by image position
        for c, lm, fp in dets:
            best, best_d = None, TRACK_MAX_JUMP
            for pid in unmatched:
                d = math.dist(c, self.people[pid].centre)
                if d < best_d:
                    best, best_d = pid, d
            if best is None:
                leftovers.append((c, lm, fp))
                continue
            unmatched.discard(best)
            self._assign(self.people[best], c, lm, now)

        # 2. leftovers: try tracked-but-unmatched people, then recently lost ones, by 3D position
        for c, lm, fp in leftovers:
            p = None
            if fp is not None:
                pool = [(pid, self.people[pid]) for pid in unmatched] + list(self.lost.items())
                best, best_d = None, REID_MAX_M
                for pid, cand in pool:
                    lp = self._last_floor_pos(cand)
                    if lp is not None:
                        d = math.dist(fp, lp)
                        if d < best_d:
                            best, best_d = (pid, cand), d
                if best is not None:
                    pid, p = best
                    if pid in self.lost:
                        del self.lost[pid]
                        self.people[pid] = p
                        p.wrist.clear()
                        p.trail.clear()
                    unmatched.discard(pid)
            if p is None:
                p = Person(self.next_id, c, now)
                self.people[self.next_id] = p
                self.next_id += 1
            self._assign(p, c, lm, now)

        # 3. move people not seen for a while to "lost"; forget lost ones after the window
        for pid in list(self.people):
            if now - self.people[pid].last_seen > TRACK_FORGET_S:
                self.lost[pid] = self.people.pop(pid)
        for pid in list(self.lost):
            if now - self.lost[pid].last_seen > REID_WINDOW_S:
                del self.lost[pid]
        return [p for p in self.people.values() if p.last_seen == now]

    @staticmethod
    def _assign(p, c, lm, now):
        p.centre, p.lm, p.last_seen = c, lm, now
        p.update_gestures(now)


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


def choose_target(people, now):
    """Whoever waved most recently (within TARGET_LOCK_S), else the nearest person."""
    located = [p for p in people if p.pos is not None]
    if not located:
        return None, ""
    waved = [p for p in located if now - p.waved_at <= TARGET_LOCK_S]
    if waved:
        return max(waved, key=lambda p: p.waved_at), "waved"
    return min(located, key=lambda p: math.hypot(p.pos[0], p.pos[2])), "nearest"


class Aim:
    """Current target + firing solution, re-solved at most every AIM_INTERVAL_S."""

    def __init__(self):
        self.pid, self.why, self.sol, self.t = None, "", None, 0.0

    def update(self, people, now):
        p, why = choose_target(people, now)
        if p is None:
            self.pid, self.sol = None, None
            return
        if p.id != self.pid or now - self.t >= AIM_INTERVAL_S:
            world = ballistics.camera_to_world(p.pos, TURRET.kinect_tilt_deg)
            self.sol = ballistics.solve(world, TURRET)
            self.pid, self.why, self.t = p.id, why, now


def label_box(img, msg, org, scale, colour, anchor_left=True):
    """Text on a dark box; org is the left (or right, if anchor_left=False) end of the baseline."""
    (tw, th), base = cv2.getTextSize(msg, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)
    x, y = org if anchor_left else (org[0] - tw, org[1])
    cv2.rectangle(img, (x - 3, y - th - 3), (x + tw + 3, y + base + 1), (15, 15, 15), -1)
    cv2.putText(img, msg, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, colour, 1, cv2.LINE_AA)
    return tw


def draw_radar(people, now, aim=None):
    """Top-down view: the Kinect at the bottom centre, looking up the panel."""
    S = RADAR_SIZE
    img = np.full((S, S, 3), 28, np.uint8)
    scale = (S - 60) / RADAR_RANGE_M                      # pixels per metre
    ox, oy = S // 2, S - 30                                # Kinect position on the panel

    def to_px(x, z):
        return int(round(ox + x * scale)), int(round(oy - z * scale))

    # field of view wedge
    half = math.radians(KINECT_HFOV_DEG / 2)
    far = RADAR_RANGE_M / math.cos(half)
    wedge = np.array([(ox, oy), to_px(-far * math.sin(half), far * math.cos(half)),
                      to_px(far * math.sin(half), far * math.cos(half))], np.int32)
    overlay = img.copy()
    cv2.fillPoly(overlay, [wedge], (60, 55, 35))
    cv2.addWeighted(overlay, 0.6, img, 0.4, 0, img)
    for sgn in (-1, 1):
        cv2.line(img, (ox, oy), to_px(sgn * far * math.sin(half), far * math.cos(half)), (0, 170, 220), 1, cv2.LINE_AA)

    # angle spokes every 15 degrees, centre line brighter
    for a in range(-45, 46, 15):
        ar = math.radians(a)
        end = to_px(RADAR_RANGE_M * math.sin(ar), RADAR_RANGE_M * math.cos(ar))
        cv2.line(img, (ox, oy), end, (110, 110, 110) if a == 0 else (60, 60, 60), 1, cv2.LINE_AA)
        if a:
            lab = to_px((RADAR_RANGE_M - 0.55) * math.sin(ar), (RADAR_RANGE_M - 0.55) * math.cos(ar))
            cv2.putText(img, f"{a:+d}", (lab[0] - 12, lab[1]), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (150, 150, 150), 1, cv2.LINE_AA)
    # range rings
    for r in range(1, int(RADAR_RANGE_M) + 1):
        rp = int(r * scale)
        cv2.ellipse(img, (ox, oy), (rp, rp), 0, 180, 360, (75, 75, 75), 1, cv2.LINE_AA)
        cv2.putText(img, f"{r} m", (ox + 4, oy - rp - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (150, 150, 150), 1, cv2.LINE_AA)

    # the Kinect
    cv2.rectangle(img, (ox - 18, oy), (ox + 18, oy + 8), (200, 200, 200), -1)
    cv2.putText(img, "Kinect", (ox - 22, oy + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (200, 200, 200), 1, cv2.LINE_AA)

    # the turret and its aim line (drawn under the people)
    tx, _, tz = TURRET.pivot
    tp = to_px(tx, tz)
    cv2.drawMarker(img, tp, (255, 255, 255), cv2.MARKER_TRIANGLE_UP, 14, 2, cv2.LINE_AA)
    target = next((p for p in people if aim and p.id == aim.pid and p.pos is not None), None)
    if target is not None and aim.sol is not None:
        col = (0, 255, 0) if aim.sol.ok else (0, 165, 255)
        cv2.line(img, tp, to_px(target.pos[0], target.pos[2]), col, 2, cv2.LINE_AA)
        label_box(img, f"turret pan {aim.sol.pan_deg:+.1f} deg", (tp[0] + 12, tp[1] - 8), 0.45, col)

    # people
    for p in people:
        if p.pos is None:
            continue
        col = COLOURS[(p.id - 1) % len(COLOURS)]
        pts = [to_px(x, z) for _, x, z in p.trail]
        if len(pts) > 1:
            cv2.polylines(img, [np.array(pts, np.int32)], False, tuple(c // 2 for c in col), 2, cv2.LINE_AA)
        x, _, z = p.pos
        pt = to_px(x, z)
        cv2.line(img, (ox, oy), pt, tuple(c // 2 for c in col), 1, cv2.LINE_AA)
        cv2.circle(img, pt, 9, col, -1, cv2.LINE_AA)
        if now < p.wave_until:
            cv2.circle(img, pt, 16, (0, 255, 0), 2, cv2.LINE_AA)
        elif now < p.cancel_until:
            cv2.circle(img, pt, 16, (0, 0, 255), 2, cv2.LINE_AA)
        label = f"P{p.id}  {bearing_deg(x, z):+.1f} deg  {math.hypot(x, z):.2f} m"
        (tw, _), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        if pt[0] + 16 + tw < S - 4:
            label_box(img, label, (pt[0] + 16, pt[1] + 5), 0.5, col)
        else:
            label_box(img, label, (pt[0] - 16, pt[1] + 5), 0.5, col, anchor_left=False)

    cv2.rectangle(img, (0, 0), (S, 48), (15, 15, 15), -1)
    cv2.putText(img, "Top-down view (from above)", (10, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.putText(img, "angle: + = right of centre line, as seen from the Kinect", (10, 40),
                cv2.FONT_HERSHEY_SIMPLEX, 0.42, (190, 190, 190), 1, cv2.LINE_AA)
    return img


def draw_side_view(aim, people):
    """Side view in the vertical plane from the turret towards the target: the predicted arc."""
    S = RADAR_SIZE
    img = np.full((S, S, 3), 28, np.uint8)
    left, bottom = 45, S - 35
    scale = (S - left - 20) / 4.5                     # pixels per metre (4.5 m across)
    h_min = -0.6                                       # lowest height shown (m, relative to the Kinect)

    def to_px(r, h):
        return int(round(left + r * scale)), int(round(bottom - (h - h_min) * scale))

    # grid
    for r in range(0, 5):
        x, _ = to_px(r, 0)
        cv2.line(img, (x, 50), (x, bottom), (55, 55, 55), 1)
        cv2.putText(img, f"{r} m", (x - 10, bottom + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (150, 150, 150), 1, cv2.LINE_AA)
    for hh in np.arange(-0.5, 3.6, 0.5):
        _, y = to_px(0, hh)
        if 50 < y <= bottom:
            cv2.line(img, (left, y), (S - 15, y), (75, 75, 75) if hh == 0 else (45, 45, 45), 1)
            cv2.putText(img, f"{hh:+.1f}", (4, y + 4), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (150, 150, 150), 1, cv2.LINE_AA)
    _, yk = to_px(0, 0)
    cv2.putText(img, "Kinect height", (S - 110, yk - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (150, 150, 150), 1, cv2.LINE_AA)

    # turret pivot + barrel
    piv = to_px(0, TURRET.pivot[1])
    cv2.circle(img, piv, 6, (255, 255, 255), -1, cv2.LINE_AA)

    sol = aim.sol if aim else None
    target = next((p for p in people if aim and p.id == aim.pid), None)
    cv2.rectangle(img, (0, 0), (S, 48), (15, 15, 15), -1)
    cv2.putText(img, "Side view: predicted shot", (10, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
    if sol is None or target is None:
        cv2.putText(img, "no target", (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (190, 190, 190), 1, cv2.LINE_AA)
        return img
    col = COLOURS[(target.id - 1) % len(COLOURS)]
    cv2.putText(img, f"aiming at P{target.id} ({aim.why})", (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.42, col, 1, cv2.LINE_AA)

    th = math.radians(sol.tilt_deg) if sol.path else math.radians(45)
    L = max(TURRET.muzzle_length_m, 0.15)             # draw the barrel a bit longer so it's visible
    cv2.line(img, piv, to_px(L * math.cos(th), TURRET.pivot[1] + L * math.sin(th)), (200, 200, 200), 4, cv2.LINE_AA)

    # target: head + mouth
    tp = to_px(sol.horiz_m, sol.target_height_m)
    cv2.circle(img, (tp[0], tp[1] - int(0.06 * scale)), int(0.11 * scale), col, 2, cv2.LINE_AA)
    cv2.drawMarker(img, tp, (0, 0, 255), cv2.MARKER_TILTED_CROSS, 12, 2, cv2.LINE_AA)

    if sol.path:
        pts = np.array([to_px(r, h) for r, h in sol.path], np.int32)
        arc_col = (0, 255, 0) if sol.ok else (0, 165, 255)
        cv2.polylines(img, [pts], False, arc_col, 2, cv2.LINE_AA)
        info = [f"pan   {sol.pan_deg:+6.1f} deg", f"tilt  {sol.tilt_deg:6.1f} deg",
                f"speed {sol.speed_ms:6.2f} m/s", f"flight {sol.flight_s:5.2f} s",
                f"arrives {sol.descent_deg:4.0f} deg down, {sol.arrival_speed_ms:.1f} m/s",
                f"distance {sol.horiz_m:.2f} m, mouth {sol.target_height_m:+.2f} m"]
        if sol.reason:
            info.append(sol.reason)
    else:
        info = [f"NO SHOT: {sol.reason}", f"distance {sol.horiz_m:.2f} m"]
    for i, line in enumerate(info):
        cv2.putText(img, line, (S - 235, 72 + 19 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                    (0, 165, 255) if line.startswith("NO SHOT") else (230, 230, 230), 1, cv2.LINE_AA)
    return img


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
    show_radar = True
    show_side = True
    aim = Aim()
    snap_msg, snap_until = "", 0.0
    last_ts = -1
    frames, t0, fps, infer_ms = 0, time.time(), 0.0, 0.0

    if not start_kinect(freenect):
        print("No frames from the Kinect, even after a USB reset: unplug its 12 V power and USB "
              "for ~30 s (see software/kinect/README.md).")
        return 1
    print("Starting. Stand 1.5-3.5 m from the Kinect. Wave your LEFT hand above your shoulder; "
          "both hands above your head = cancel; touch your nose = screenshot. Keys: r radar, t trajectory view, d depth view, s snapshot, q quit.")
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

                people = tracker.update(result.pose_landmarks, now, depth_mm)
                img = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                h, w = img.shape[:2]
                lines = []
                for p in people:
                    lm = p.lm
                    p.mouth = None
                    target = None
                    if visible(lm, MOUTH_L, MOUTH_R):
                        u = int((lm[MOUTH_L].x + lm[MOUTH_R].x) / 2 * w)
                        vv = int((lm[MOUTH_L].y + lm[MOUTH_R].y) / 2 * h)
                        z = depth_at(depth_mm, u, vv)
                        p.mouth = (u, vv, z)
                        if z:
                            target = (u, vv, z, "mouth")
                    if target is None and visible(lm, SH_L, SH_R):
                        # fallback: chest (shoulder centre), e.g. when facing away
                        u = int((lm[SH_L].x + lm[SH_R].x) / 2 * w)
                        vv = int((lm[SH_L].y + lm[SH_R].y) / 2 * h)
                        z = depth_at(depth_mm, u, vv, half=5)
                        if z:
                            target = (u, vv, z, "chest")
                    if target:
                        p.update_position(to_3d(*target[:3]), target[3], now)
                        x3, y3, z3 = p.pos
                        lines.append(f"P{p.id} {p.pos_src}: {math.hypot(x3, z3):.2f} m, "
                                     f"bearing {bearing_deg(x3, z3):+.1f} deg, elevation {elevation_deg(y3, z3):+.1f} deg")
                    else:
                        lines.append(f"P{p.id}: no depth reading")
                    draw_person(img, p, now)

                aim.update(people, now)
                if aim.sol is not None and aim.pid is not None:
                    s_ = aim.sol
                    msg = (f"AIM P{aim.pid}: pan {s_.pan_deg:+.1f}  tilt {s_.tilt_deg:.1f}  speed {s_.speed_ms:.2f} m/s"
                           if s_.path else f"AIM P{aim.pid}: no shot ({s_.reason})")
                    text(img, msg, (10, 50), 0.55, (0, 255, 0) if s_.ok else (0, 165, 255))

                if show_depth:
                    inset = cv2.resize(colourise(depth_mm), (w // 4, h // 4))
                    img[h - h // 4:h, w - w // 4:w] = inset
                text(img, f"{fps:.0f} fps  |  pose {infer_ms:.0f} ms  |  people {len(people)}", (10, 25))
                for i, line in enumerate(lines):
                    text(img, line, (10, h - 15 - 22 * (len(lines) - 1 - i)), 0.55)

                panels = [img]
                if show_radar:
                    panels.append(draw_radar(people, now, aim))
                if show_side:
                    panels.append(draw_side_view(aim, people))
                img = np.hstack(panels)
                requesters = [p for p in people if p.snap_request]
                if requesters:
                    CAPTURES.mkdir(exist_ok=True)
                    stamp = time.strftime("%Y%m%d_%H%M%S")
                    path = CAPTURES / f"ui_{stamp}_P{requesters[0].id}_nose.png"
                    cv2.imwrite(str(path), img)          # saved without the "saved" message
                    print("Nose touch: saved", path)
                    snap_msg, snap_until = f"SNAPSHOT SAVED ({path.name})", now + 1.5
                    for p in requesters:
                        p.snap_request = False
                if now < snap_until:
                    text(img, snap_msg, (10, h - 140 if h > 200 else 80), 0.7, (255, 255, 0), 2)
                cv2.imshow(WINDOW, img)
                frames += 1
                if time.time() - t0 >= 1.0:
                    fps, frames, t0 = frames / (time.time() - t0), 0, time.time()

                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), 27):
                    break
                if key == ord("d"):
                    show_depth = not show_depth
                if key == ord("r"):
                    show_radar = not show_radar
                if key == ord("t"):
                    show_side = not show_side
                if key == ord("s"):
                    CAPTURES.mkdir(exist_ok=True)
                    stamp = time.strftime("%Y%m%d_%H%M%S")
                    cv2.imwrite(str(CAPTURES / f"pose_{stamp}.png"), img)
                    np.save(CAPTURES / f"pose_{stamp}_depth_registered.npy", depth_mm)
                    print("Saved", stamp)
        finally:
            cv2.destroyAllWindows()
            release_kinect(freenect)      # stop, release, then USB-reset so the next start is clean
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nStopped; Kinect released.")
        sys.exit(0)

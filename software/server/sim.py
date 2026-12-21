"""ChocTurret: simulated Kinect + people, so the web UI can be tried without hardware.

Produces the same things the real pipeline gets from the Kinect and MediaPipe:
an RGB image, a registered depth image (mm) and a list of pose landmark lists (33 points,
normalised x/y + visibility), for two made-up people following a 24-second script:

    P1 (2.5 m, a little left) waves at t=3 s  -> a full countdown and (simulated) shot
    P1 waves again at t=13 s and puts both hands up at t=14.5 s -> the shot is cancelled
    P2 (3.2 m, right) strolls slowly side to side the whole time and never waves
"""

import math

import cv2
import numpy as np

W, H = 640, 480
FX = FY = 525.0
CX, CY = 319.5, 239.5
KINECT_HEIGHT_M = 0.80          # Kinect lens above the floor (desk height)
SCRIPT_S = 24.0


class LM:
    __slots__ = ("x", "y", "z", "visibility")

    def __init__(self, x=0.0, y=0.0, vis=0.0):
        self.x, self.y, self.z, self.visibility = x, y, 0.0, vis


def _project(x, height, z):
    """World point (x right, height above floor, z forward; metres) -> pixel (u, v)."""
    y_cam = -(height - KINECT_HEIGHT_M)
    return CX + FX * x / z, CY + FY * y_cam / z


class SimPerson:
    def __init__(self, x, z, name):
        self.x, self.z, self.name = x, z, name

    def body(self, t, waving, hands_up, sway):
        """Return {landmark index: (x, height)} in metres, facing the Kinect.

        The person's left side is on the camera's right (+x).
        """
        x = self.x + sway
        p = {
            0: (x, 1.66),                          # nose
            9: (x + 0.025, 1.60), 10: (x - 0.025, 1.60),   # mouth L / R
            11: (x + 0.19, 1.45), 12: (x - 0.19, 1.45),    # shoulders
            13: (x + 0.23, 1.17), 14: (x - 0.23, 1.17),    # elbows
            15: (x + 0.24, 0.90), 16: (x - 0.24, 0.90),    # wrists
            19: (x + 0.24, 0.83), 20: (x - 0.24, 0.83),    # index fingertips
            23: (x + 0.12, 0.95), 24: (x - 0.12, 0.95),    # hips
        }
        if waving:
            swing = 0.16 * math.sin(2 * math.pi * 2.0 * t)
            p[13] = (x + 0.33, 1.50)
            p[15] = (x + 0.33 + swing, 1.80)
            p[19] = (x + 0.33 + swing, 1.87)
        if hands_up:
            p[13], p[14] = (x + 0.25, 1.72), (x - 0.25, 1.72)
            p[15], p[16] = (x + 0.20, 1.98), (x - 0.20, 1.98)
            p[19], p[20] = (x + 0.20, 2.05), (x - 0.20, 2.05)
        return p


class Simulator:
    """Call frame(t) to get (rgb, depth_mm, poses) like the Kinect + MediaPipe would give."""

    def __init__(self):
        self.p1 = SimPerson(-0.35, 2.5, "P1")
        self.p2 = SimPerson(0.9, 3.2, "P2")
        self.bg = self._background()

    @staticmethod
    def _background():
        img = np.zeros((H, W, 3), np.uint8)
        for v in range(H):                               # wall gradient + floor
            c = 205 - v // 6 if v < 300 else 150 - (v - 300) // 4
            img[v, :] = (c, c - 4, c - 10)
        cv2.line(img, (0, 300), (W, 300), (120, 116, 110), 2)
        cv2.putText(img, "SIMULATION (no Kinect)", (W - 300, H - 14),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (60, 60, 60), 2, cv2.LINE_AA)
        return img

    def frame(self, t):
        ts = t % SCRIPT_S
        people = [
            (self.p1, self.p1.body(t, 3.0 <= ts < 5.2 or 13.0 <= ts < 14.6, 14.5 <= ts < 16.0,
                                   0.03 * math.sin(t * 0.7))),
            (self.p2, self.p2.body(t, False, False, 0.6 * math.sin(t * 0.25))),
        ]
        rgb = self.bg.copy()
        depth = np.zeros((H, W), np.uint16)
        depth[:300, :] = 4300                             # back wall
        rows = np.arange(300, H)                          # floor: nearer towards the bottom of the image
        depth[300:, :] = (KINECT_HEIGHT_M * FY / np.maximum(rows - CY, 1) * 1000).clip(800, 4300)[:, None]
        poses = []
        # draw the far person first so the near one is in front
        for person, pts in sorted(people, key=lambda pp: -pp[0].z):
            z = person.z
            lm = [LM() for _ in range(33)]
            px = {}
            for i, (x, hgt) in pts.items():
                u, v = _project(x, hgt, z)
                px[i] = (int(u), int(v))
                lm[i] = LM(u / W, v / H, 0.99)
            poses.append(lm)
            # silhouette: head, torso, legs, arms -> depth + a simple coloured figure
            col = (150, 120, 90) if person is self.p1 else (90, 130, 160)
            sh_l, sh_r, hip_l, hip_r = px[11], px[12], px[23], px[24]
            torso = np.array([sh_r, sh_l, hip_l, hip_r], np.int32)
            head_c = (px[0][0], px[0][1] + 4)
            head_r = int(0.11 * FX / z)
            fl, fr = _project(pts[23][0], 0.0, z), _project(pts[24][0], 0.0, z)
            legs = np.array([hip_r, hip_l, (int(fl[0]), int(fl[1])), (int(fr[0]), int(fr[1]))], np.int32)
            thick = max(3, int(0.09 * FX / z))
            for img, val in ((rgb, col), (depth, int(z * 1000))):
                cv2.fillPoly(img, [torso], val)
                cv2.fillPoly(img, [legs], val)
                cv2.circle(img, head_c, head_r, val, -1)
                cv2.line(img, sh_l, px[13], val, thick)
                cv2.line(img, px[13], px[15], val, thick)
                cv2.line(img, sh_r, px[14], val, thick)
                cv2.line(img, px[14], px[16], val, thick)
            cv2.circle(rgb, head_c, head_r, (200, 175, 150), -1)
        poses.reverse()   # MediaPipe order doesn't matter, but keep P1 first
        return rgb, depth, poses

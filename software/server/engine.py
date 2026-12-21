"""ChocTurret: vision engine for the web UI.

Runs in a background thread: grabs Kinect frames (or simulated ones), runs MediaPipe pose,
tracks people and their gestures, chooses a target, solves the shot and drives the fire
controller. It reuses the pose prototype (software/vision/pose_test.py) for tracking, gestures
and drawing, so both behave the same.

The web server reads `snapshot()` (JSON-able dict) and the latest JPEG frames, and sends
commands with `command(dict)`; commands are applied on the engine thread between frames.
"""

import math
import queue
import sys
import threading
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
SOFTWARE = HERE.parent
REPO = SOFTWARE.parent
for sub in ("vision", "kinect", "ballistics"):
    sys.path.insert(0, str(SOFTWARE / sub))

import ballistics          # noqa: E402
import pose_test as pt     # noqa: E402  (imports freenect + mediapipe)
from controller import ACQUIRED, COUNTDOWN, FIRING, Controller   # noqa: E402

# These two register signal handlers when imported, which Python only allows on the main
# thread, so import them here (the engine and webcam run on background threads).
try:
    import kinect_test     # noqa: E402  (Kinect tilt motor control)
except Exception as _e:   # noqa: BLE001
    kinect_test, _KT_ERR = None, _e
try:
    import dual_camera_test as dc   # noqa: E402  (webcam finder)
except Exception as _e:   # noqa: BLE001
    dc, _DC_ERR = None, _e

CAPTURES = REPO / "captures"
LOGS = REPO / "logs"
JPEG_QUALITY = 80
KEEP_LM = (0, 9, 10, 11, 12, 13, 14, 15, 16, 19, 20, 23, 24)    # landmarks the UI draws
START_TIMEOUT_S = 50          # start_kinect retries, then may USB-reset and wait for macOS: up to ~40 s
FRAME_TIMEOUT_S = 4           # no frame for this long while running = the Kinect has stopped
STUCK_MSG = ("The Kinect isn't responding (it's stuck). Click SHUT DOWN, unplug the Kinect's 12 V power "
             "AND its USB for ~30 s, plug them back in, then start the server again.")


class KinectStuck(RuntimeError):
    pass


def _round(v, n=3):
    return None if v is None else round(float(v), n)


class Webcam:
    """Optional C920e/C930 view, opened in its own thread (it can take ~15 s on macOS)."""

    def __init__(self):
        self.status = "off"
        self.name = ""
        self.jpeg = None
        self.frame_id = 0
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="webcam", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        self.status, self.jpeg = "off", None

    def _run(self):
        if dc is None:
            self.status = f"unavailable ({_DC_ERR})"
            return
        self.status = "starting (can take ~15 s)"
        idx, cap, name = dc.find_webcam(dc.DEFAULT_NAME)
        if cap is None:
            self.status = "no webcam found"
            return
        self.name, self.status = name, f"on ({name})"
        try:
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.05)
                    continue
                ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
                if ok:
                    self.jpeg, self.frame_id = buf.tobytes(), self.frame_id + 1
        finally:
            cap.release()


class KinectSource:
    name = "kinect"

    def __init__(self):
        import freenect
        import mediapipe as mp
        self.freenect, self.mp = freenect, mp
        self.landmarker = None
        self.last_ts = -1
        self.infer_ms = 0.0
        self.tilt = None
        self.stuck = False

    def open(self, status=print):
        from kinect_reset import start_kinect
        status("opening the Kinect: waiting for its first frame")
        # libfreenect can wait forever for a frame from a stuck Kinect, so start it on a helper
        # thread and give up after START_TIMEOUT_S instead of hanging the whole server.
        result = {}
        t = threading.Thread(target=lambda: result.setdefault("ok", start_kinect(self.freenect)),
                             name="kinect-start", daemon=True)
        t.start()
        t.join(START_TIMEOUT_S)
        if t.is_alive():
            self.stuck = True
            raise KinectStuck(STUCK_MSG)
        if not result.get("ok"):
            return False
        status("Kinect OK: loading the pose model")
        model = pt.ensure_model()
        opts = self.mp.tasks.vision.PoseLandmarkerOptions(
            base_options=self.mp.tasks.BaseOptions(model_asset_path=str(model)),
            running_mode=self.mp.tasks.vision.RunningMode.VIDEO,
            num_poses=pt.MAX_PEOPLE, min_pose_detection_confidence=0.5,
            min_pose_presence_confidence=0.5, min_tracking_confidence=0.5)
        self.landmarker = self.mp.tasks.vision.PoseLandmarker.create_from_options(opts)
        status("pose model loaded: starting")
        if kinect_test is not None:
            self.tilt = kinect_test.Tilt()
        else:
            print("Kinect tilt control unavailable:", _KT_ERR)
        return True

    def read(self):
        v = self.freenect.sync_get_video()
        d = self.freenect.sync_get_depth(format=self.freenect.DEPTH_REGISTERED)
        if v is None or d is None:
            return None
        rgb, depth = v[0], d[0]
        ts = max(int(time.monotonic() * 1000), self.last_ts + 1)
        self.last_ts = ts
        t0 = time.perf_counter()
        res = self.landmarker.detect_for_video(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb), ts)
        self.infer_ms = 0.9 * self.infer_ms + 0.1 * (time.perf_counter() - t0) * 1000
        return rgb, depth, res.pose_landmarks

    def close(self):
        from kinect_reset import release_kinect
        if self.landmarker is not None:
            self.landmarker.close()
        if self.stuck:
            print("Kinect is stuck: not waiting for it to stop. Unplug its 12 V power and USB for ~30 s.")
            return

        def release():
            if self.tilt is not None and self.tilt.available:
                self.tilt.lib.freenect_sync_set_tilt_degs(0, 0)
                time.sleep(0.2)
            release_kinect(self.freenect)
        t = threading.Thread(target=release, name="kinect-release", daemon=True)
        t.start()
        t.join(8.0)                      # a dead Kinect can block here too: don't hang the shutdown
        if t.is_alive():
            print("The Kinect didn't release (it's stuck). Unplug its 12 V power and USB for ~30 s.")


class SimSource:
    name = "sim"

    def __init__(self):
        from sim import Simulator
        self.sim = Simulator()
        self.t0 = time.time()
        self.infer_ms = 0.0
        self.tilt = None

    def open(self, status=print):
        return True

    def read(self):
        time.sleep(1 / 30)
        return self.sim.frame(time.time() - self.t0)

    def close(self):
        pass


class Engine:
    def __init__(self, simulate=False):
        self.source = SimSource() if simulate else KinectSource()
        self.ctrl = Controller(LOGS)
        self.webcam = Webcam()
        self.tracker = pt.Tracker()
        self.cmds = queue.Queue()
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self.state = {"source": self.source.name, "status": "starting"}
        self.jpeg = {"colour": None, "depth": None}
        self.frame_id = 0
        self.want_depth = 0                 # number of clients watching the depth stream
        self.manual = None                  # {"pid": n} or {"cam": (x, y, z), "u": u, "v": v}
        self.aim = SimpleNamespace(pid=None, why="", sol=None, t=0.0, key=None)
        self.kinect_tilt = {"target": 0, "angle": None, "status": "n/a", "t": 0.0}
        self.fps, self._frames, self._t_fps = 0.0, 0, time.time()
        self._last_bgr = self._last_depth = None
        self._people = []
        self.last_frame_t = None

    # ------------------------------------------------------------ lifecycle
    def start(self):
        self._thread = threading.Thread(target=self._run, name="engine", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self.webcam.stop()
        if self._thread:
            self._thread.join(timeout=12)
            if self._thread.is_alive():
                print("Engine thread didn't stop (the Kinect is probably stuck); exiting anyway.")
                if self.source.name == "kinect":
                    self.source.stuck = True

    def command(self, cmd):
        self.cmds.put(cmd)

    def snapshot(self):
        with self.lock:
            st = dict(self.state)
        # The engine thread can block inside libfreenect if the Kinect dies, so it can't report
        # that itself: notice it here instead.
        if (self.source.name == "kinect" and self.last_frame_t is not None
                and time.time() - self.last_frame_t > FRAME_TIMEOUT_S and not self._stop.is_set()):
            st["status"] = "The Kinect stopped sending frames. " + STUCK_MSG.split(". ", 1)[1]
        return st

    def _step(self, status):
        print("Engine:", status, flush=True)
        self._set_status(status)

    def _set_status(self, status):
        with self.lock:
            self.state = {**self.state, "status": status, "source": self.source.name}

    def _run(self):
        try:
            self._set_status("starting simulation" if self.source.name == "sim" else "starting")
            while not self._stop.is_set():
                try:
                    if self.source.open(self._step):
                        break
                    self._step("no Kinect: check its 12 V power and USB (retrying every 3 s)")
                except KinectStuck as e:
                    self._step(str(e))
                    self._stop.wait()          # nothing more we can do until it's unplugged
                    return
                except Exception as e:      # show start-up errors on the page, not just in the terminal
                    traceback.print_exc()
                    self._step(f"start-up error: {type(e).__name__}: {e} (retrying every 3 s; details in the terminal)")
                self._stop.wait(3.0)
            fails = 0
            while not self._stop.is_set():
                frame = self.source.read()
                if frame is None:
                    fails += 1
                    self._set_status("Kinect stopped sending frames (retrying)")
                    if fails % 30 == 0:
                        from kinect_reset import start_kinect
                        start_kinect(self.source.freenect)
                    time.sleep(0.1)
                    continue
                fails = 0
                try:
                    self._process(*frame)
                except Exception:          # keep running; show the error in the UI log
                    traceback.print_exc()
                    self.ctrl.event("error", "Engine error: " + traceback.format_exc().splitlines()[-1])
                    time.sleep(0.2)
        finally:
            try:
                self.source.close()
            finally:
                released = self.source.name == "kinect" and not getattr(self.source, "stuck", False)
                print("Engine stopped; Kinect released." if released else "Engine stopped.")

    # ------------------------------------------------------------ commands
    def _apply_commands(self, depth_mm):
        while True:
            try:
                c = self.cmds.get_nowait()
            except queue.Empty:
                return
            kind = c.get("cmd")
            try:
                if kind == "arm":
                    self.ctrl.set_armed(c.get("on"))
                elif kind == "mode":
                    self.ctrl.set_mode(c.get("mode"))
                    if c.get("mode") == "auto":
                        self.manual = None
                elif kind == "target_person":
                    self.manual = {"pid": int(c["pid"])}
                    self.ctrl.event("manual", f"Manual target: P{int(c['pid'])}")
                elif kind == "target_point":
                    u, v = int(c["u"]), int(c["v"])
                    z = pt.depth_at(depth_mm, u, v, half=4)
                    if not z:
                        self.ctrl.event("manual", "No depth reading at that point: pick somewhere else")
                    else:
                        self.manual = {"cam": pt.to_3d(u, v, z), "u": u, "v": v}
                        self.ctrl.event("manual", f"Manual target point at {z / 1000:.2f} m")
                elif kind == "clear_target":
                    self.manual = None
                elif kind == "fire":
                    err = self.ctrl.manual_fire(self.aim.sol, self._aim_label(), self._aim_distance())
                    if err:
                        self.ctrl.event("refused", f"Fire refused: {err}", "error")
                elif kind == "cancel":
                    self.ctrl.ui_cancel()
                elif kind == "settings":
                    self.ctrl.settings.update(c.get("values", {}))
                    pt.TURRET.speed_max_ms = self.ctrl.settings.speed_cap_ms
                    self.aim.key = None
                elif kind == "kinect_tilt":
                    deg = max(-27, min(27, int(round(float(c["deg"])))))
                    self.kinect_tilt["target"] = deg
                    if self.source.tilt is not None and self.source.tilt.available:
                        self.source.tilt.set_target(deg)
                    else:
                        self.ctrl.event("info", "Kinect tilt isn't available" +
                                        (" in simulation" if self.source.name == "sim" else ""))
                elif kind == "snapshot":
                    self._save_snapshot("ui")
                elif kind == "outcome":
                    self.ctrl.set_outcome(int(c["id"]), c.get("outcome", ""))
                elif kind == "webcam":
                    (self.webcam.start if c.get("on") else self.webcam.stop)()
            except (KeyError, TypeError, ValueError) as e:
                self.ctrl.event("error", f"Bad command {kind}: {e}")

    # ------------------------------------------------------------ aiming
    def _pick_target(self, people, now):
        by_id = {p.id: p for p in people}
        if self.ctrl.state in (ACQUIRED, COUNTDOWN, FIRING) and self.ctrl.target_pid is not None:
            p = by_id.get(self.ctrl.target_pid)
            return (("pid", p.id), p.pos, "locked") if p is not None and p.pos is not None else (None, None, "")
        if self.ctrl.mode == "manual":
            if self.manual and "pid" in self.manual:
                p = by_id.get(self.manual["pid"])
                return (("pid", p.id), p.pos, "manual") if p is not None and p.pos is not None else (None, None, "")
            if self.manual and "cam" in self.manual:
                return (("point",), self.manual["cam"], "manual point")
            return None, None, ""
        p, why = pt.choose_target(people, now)
        return (("pid", p.id), p.pos, why) if p is not None else (None, None, "")

    def _update_aim(self, people, now):
        key, cam_xyz, why = self._pick_target(people, now)
        a = self.aim
        if key is None:
            a.pid, a.sol, a.why, a.key = None, None, "", None
            return
        if key != a.key or now - a.t >= pt.AIM_INTERVAL_S:
            world = ballistics.camera_to_world(cam_xyz, pt.TURRET.kinect_tilt_deg)
            a.sol = ballistics.solve(world, pt.TURRET)
            a.t, a.key = now, key
        a.pid = key[1] if key[0] == "pid" else None
        a.why = why
        a.cam = cam_xyz

    def _aim_label(self):
        return f"P{self.aim.pid}" if self.aim.pid is not None else "point"

    def _aim_distance(self):
        c = getattr(self.aim, "cam", None)
        return math.hypot(c[0], c[2]) if c is not None else 0.0

    def _project_path(self, sol):
        """Solution path (horizontal r, height) -> pixels on the Kinect colour image."""
        px_, py_, pz_ = pt.TURRET.pivot
        pan = math.radians(sol.pan_deg)
        t = math.radians(pt.TURRET.kinect_tilt_deg)
        out = []
        step = max(1, len(sol.path) // 60)
        for r, h in sol.path[::step] + sol.path[-1:]:
            X, Y, Z = px_ + r * math.sin(pan), h, pz_ + r * math.cos(pan)
            yu = Y * math.cos(t) - Z * math.sin(t)
            z = Y * math.sin(t) + Z * math.cos(t)
            if z < 0.25:
                continue
            out.append([round(pt.CX + pt.FX * X / z, 1), round(pt.CY - pt.FY * yu / z, 1)])
        return out

    # ------------------------------------------------------------ per frame
    def _process(self, rgb, depth_mm, poses):
        now = time.time()
        self.last_frame_t = now
        self._apply_commands(depth_mm)
        people = self.tracker.update(poses, now, depth_mm)
        h, w = rgb.shape[:2]
        for p in people:
            lm = p.lm
            p.mouth = None
            target = None
            if pt.visible(lm, pt.MOUTH_L, pt.MOUTH_R):
                u = int((lm[pt.MOUTH_L].x + lm[pt.MOUTH_R].x) / 2 * w)
                v = int((lm[pt.MOUTH_L].y + lm[pt.MOUTH_R].y) / 2 * h)
                z = pt.depth_at(depth_mm, u, v)
                p.mouth = (u, v, z)
                if z:
                    target = (u, v, z, "mouth")
            if target is None and pt.visible(lm, pt.SH_L, pt.SH_R):
                u = int((lm[pt.SH_L].x + lm[pt.SH_R].x) / 2 * w)
                v = int((lm[pt.SH_L].y + lm[pt.SH_R].y) / 2 * h)
                z = pt.depth_at(depth_mm, u, v, half=5)
                if z:
                    target = (u, v, z, "chest")
            if target:
                p.update_position(pt.to_3d(*target[:3]), target[3], now)

        # Kinect tilt motor: send changes, read the angle back (used to level the aiming maths)
        kt = self.kinect_tilt
        if self.source.tilt is not None and self.source.tilt.available:
            self.source.tilt.service()
            if now - kt["t"] > 0.5:
                kt["angle"], kt["status"] = self.source.tilt.state()
                kt["t"] = now
                if kt["angle"] is not None:
                    pt.TURRET.kinect_tilt_deg = round(kt["angle"] * 2) / 2

        self._update_aim(people, now)
        self.ctrl.tick(people, self.aim.pid, self.aim.sol, now,
                       lambda p: math.hypot(p.pos[0], p.pos[2]) if p.pos is not None else 0.0)

        if any(p.snap_request for p in people):
            who = next(p for p in people if p.snap_request)
            for p in people:
                p.snap_request = False
            self._last_bgr, self._last_depth, self._people = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), depth_mm, people
            self._save_snapshot(f"P{who.id}_nose")

        # images
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        self._last_bgr, self._last_depth, self._people = bgr, depth_mm, people
        ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        depth_jpg = None
        if self.want_depth > 0:
            ok2, dbuf = cv2.imencode(".jpg", pt.colourise(depth_mm), [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
            depth_jpg = dbuf.tobytes() if ok2 else None

        self._frames += 1
        if now - self._t_fps >= 1.0:
            self.fps, self._frames, self._t_fps = self._frames / (now - self._t_fps), 0, now

        state = self._build_state(people, now, w, h)
        with self.lock:
            if ok:
                self.jpeg["colour"] = buf.tobytes()
            if depth_jpg is not None:
                self.jpeg["depth"] = depth_jpg
            self.frame_id += 1
            self.state = state

    def _build_state(self, people, now, w, h):
        ppl = []
        for p in people:
            lm = p.lm
            entry = {
                "id": p.id,
                "lm": {i: [_round(lm[i].x), _round(lm[i].y), _round(lm[i].visibility, 2)] for i in KEEP_LM},
                "mouth": list(p.mouth[:2]) + [_round(p.mouth[2], 0)] if p.mouth else None,
                "waving": now < p.wave_until,
                "cancelling": now < p.cancel_until,
                "waved_ago": _round(now - p.waved_at, 1) if p.waved_at > 0 else None,
                "pos": None,
            }
            if p.pos is not None:
                x, y, z = p.pos
                entry.update(pos=[_round(x), _round(y), _round(z)], src=p.pos_src,
                             dist=_round(math.hypot(x, z), 2), bearing=_round(pt.bearing_deg(x, z), 1),
                             elev=_round(pt.elevation_deg(y, z), 1),
                             trail=[[_round(tx, 2), _round(tz, 2)] for _, tx, tz in list(p.trail)[::3]])
            ppl.append(entry)

        aim = None
        a = self.aim
        if a.sol is not None:
            s = a.sol
            aim = {"pid": a.pid, "why": a.why, "ok": s.ok, "reason": s.reason,
                   "pan": _round(s.pan_deg, 1), "tilt": _round(s.tilt_deg, 1), "speed": _round(s.speed_ms, 2),
                   "flight": _round(s.flight_s, 2), "descent": _round(s.descent_deg, 1),
                   "apex": _round(s.apex_m, 2), "horiz": _round(s.horiz_m, 2), "height": _round(s.target_height_m, 2),
                   "path": [[_round(r, 3), _round(hh, 3)] for r, hh in s.path[::max(1, len(s.path) // 60)]],
                   "path_px": self._project_path(s) if s.path else [],
                   "target_cam": [_round(v) for v in a.cam] if getattr(a, "cam", None) is not None else None}
        manual = None
        if self.manual:
            manual = {"pid": self.manual.get("pid"), "u": self.manual.get("u"), "v": self.manual.get("v")}

        kt = self.kinect_tilt
        return {
            "t": now, "source": self.source.name, "status": "running", "img_w": w, "img_h": h,
            "fps": round(self.fps, 1), "infer_ms": round(self.source.infer_ms, 1),
            "people": ppl, "aim": aim, "manual": manual,
            "ctrl": self.ctrl.as_dict(now), "turret": self.ctrl.turret.as_dict(),
            "turret_geom": {"pivot": list(pt.TURRET.pivot), "tilt_min": pt.TURRET.tilt_min_deg,
                            "tilt_max": pt.TURRET.tilt_max_deg, "hfov": pt.KINECT_HFOV_DEG},
            "kinect": {"tilt_target": kt["target"], "tilt": kt["angle"], "tilt_status": kt["status"],
                       "tilt_available": bool(self.source.tilt is not None and self.source.tilt.available)},
            "webcam": {"status": self.webcam.status},
            "seq": self.ctrl.seq, "shots_version": self.ctrl.shots_version,
        }

    # ------------------------------------------------------------ snapshots
    def _save_snapshot(self, tag):
        if self._last_bgr is None:
            return
        now = time.time()
        img = self._last_bgr.copy()
        for p in self._people:
            pt.draw_person(img, p, now)
        a = self.aim
        if a.sol is not None and a.sol.path:
            pts = np.array(self._project_path(a.sol), np.int32)
            if len(pts) > 1:
                cv2.polylines(img, [pts], False, (0, 165, 255), 2, cv2.LINE_AA)
        aim_ns = SimpleNamespace(pid=a.pid, why=a.why, sol=a.sol, t=a.t)
        panels = [img, pt.draw_radar(self._people, now, aim_ns), pt.draw_side_view(aim_ns, self._people)]
        comp = np.hstack(panels)
        CAPTURES.mkdir(exist_ok=True)
        path = CAPTURES / f"web_{time.strftime('%Y%m%d_%H%M%S')}_{tag}.png"
        cv2.imwrite(str(path), comp)
        self.ctrl.event("snapshot", f"Snapshot saved: captures/{path.name}", "snap")

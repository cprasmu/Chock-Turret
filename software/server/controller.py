"""ChocTurret: fire controller (state machine), simulated turret hardware and shot log.

States
    IDLE       waiting. In AUTO mode a new left-hand wave from someone starts a sequence
    ACQUIRED   double beep, turret turns to the target, flywheels spin up      (~0.8 s)
    COUNTDOWN  audible countdown (settings.countdown_s); target should stand still
    FIRING     the Malteser is launched                                       (~0.5 s)
    COOLDOWN   short pause before another shot is allowed                     (settings.cooldown_s)
    CANCELLED  the sequence was aborted (both hands up, target lost, no shot, disarmed, UI)

Every sequence needs ARMED on. There is no real hardware yet, so the turret is simulated: pan and
tilt slew towards the commanded angles and the flywheels spin up, and a "shot" is only logged.
When the real turret exists, ARMED becomes the physical arm switch (SR-7) and the UI can only show it.
"""

import csv
import math
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

IDLE, ACQUIRED, COUNTDOWN, FIRING, COOLDOWN, CANCELLED = (
    "IDLE", "ACQUIRED", "COUNTDOWN", "FIRING", "COOLDOWN", "CANCELLED")
ACQUIRE_S = 0.8
FIRING_S = 0.5
CANCELLED_S = 1.2
LOST_GRACE_S = 0.6        # target out of view this long during a sequence = abort
SEARCH_AFTER_S = 20.0     # armed + idle + nobody in view this long -> a "searching" sound...
SEARCH_EVERY_S = 45.0     # ...repeated at most this often
ABSENT_S = 2.0            # out of view at least this long, then seen again = "back" (plays the acquired sound)
SPOT_PER_PERSON_S = 20.0  # the acquired sound at most this often for the same person...
SPOT_GAP_S = 3.0          # ...and at least this far apart overall (shared with the lost sound)
LOST_MIN_SEEN_S = 1.0     # someone must have been in view this long before leaving counts as "lost"


@dataclass
class Settings:
    countdown_s: int = 3
    cooldown_s: float = 2.0
    speed_cap_ms: float = 9.0
    sounds: bool = True

    def update(self, d):
        if "countdown_s" in d:
            self.countdown_s = int(max(1, min(10, float(d["countdown_s"]))))
        if "cooldown_s" in d:
            self.cooldown_s = max(0.5, min(30.0, float(d["cooldown_s"])))
        if "speed_cap_ms" in d:
            self.speed_cap_ms = max(2.0, min(9.0, float(d["speed_cap_ms"])))
        if "sounds" in d:
            self.sounds = bool(d["sounds"])


class SimTurret:
    """Stand-in for the real pan/tilt + flywheels: moves towards commands at plausible rates."""
    PAN_RATE, TILT_RATE = 120.0, 90.0      # deg/s
    RPM_RATE = 9000.0                      # rpm/s spin-up
    RPM_PER_MS = 1100.0                    # rough: 50 mm wheel, ~3.5 m/s exit per 3800 rpm (placeholder)

    def __init__(self):
        self.pan = self.pan_cmd = 0.0
        self.tilt = self.tilt_cmd = 45.0
        self.rpm = self.rpm_cmd = 0.0
        self.t = time.time()

    def command(self, pan=None, tilt=None, speed_ms=None):
        if pan is not None:
            self.pan_cmd = max(-90.0, min(90.0, pan))
        if tilt is not None:
            self.tilt_cmd = tilt
        if speed_ms is not None:
            self.rpm_cmd = max(0.0, speed_ms * self.RPM_PER_MS)

    def step(self, now):
        dt = min(0.2, now - self.t)
        self.t = now

        def towards(cur, tgt, rate):
            d = tgt - cur
            return tgt if abs(d) <= rate * dt else cur + math.copysign(rate * dt, d)
        self.pan = towards(self.pan, self.pan_cmd, self.PAN_RATE * 1.0)
        self.tilt = towards(self.tilt, self.tilt_cmd, self.TILT_RATE)
        self.rpm = towards(self.rpm, self.rpm_cmd, self.RPM_RATE)

    def on_target(self):
        return abs(self.pan - self.pan_cmd) < 1.0 and abs(self.tilt - self.tilt_cmd) < 1.0

    def as_dict(self):
        return {"simulated": True, "pan": round(self.pan, 1), "pan_cmd": round(self.pan_cmd, 1),
                "tilt": round(self.tilt, 1), "tilt_cmd": round(self.tilt_cmd, 1),
                "rpm": round(self.rpm), "rpm_cmd": round(self.rpm_cmd), "on_target": self.on_target()}


@dataclass
class Shot:
    id: int
    time: str
    mode: str
    target: str
    distance_m: float
    pan_deg: float
    tilt_deg: float
    speed_ms: float
    flight_s: float
    descent_deg: float
    simulated: bool = True
    outcome: str = ""          # "catch" / "miss" / "" (set from the UI)


class Controller:
    def __init__(self, log_dir: Path):
        self.state = IDLE
        self.mode = "auto"
        self.armed = False
        self.settings = Settings()
        self.turret = SimTurret()
        self.target_pid = None
        self.state_since = time.time()
        self.message = "Waiting for a wave"
        self.last_tick = None
        self.lost_since = None
        self.empty_since = None
        self.last_search = 0.0
        self.seen = {}                  # pid -> last time seen (to notice new / returning people)
        self.spot_said = {}             # pid -> last time the acquired sound played for them
        self.pending_spot = {}          # pid -> coming back? (waiting for the overall gap)
        self.arrived = {}               # pid -> when they (re)appeared
        self.gone_done = set()          # pids whose current absence has been dealt with
        self.lost_said = {}             # pid -> last time the lost sound played for them
        self.last_spot = 0.0
        self.handled_wave = {}          # pid -> waved_at already acted on
        self.events = []                # (seq, t, kind, text, sound)
        self.seq = 0
        self.shots = []
        self.shots_version = 0
        self.log_dir = log_dir
        self.csv_path = log_dir / "shots.csv"

    # ------------------------------------------------------------ helpers
    def event(self, kind, text, sound=None):
        self.seq += 1
        self.events.append((self.seq, time.time(), kind, text, sound))
        self.events = self.events[-200:]

    def _go(self, state, now, message=""):
        self.state, self.state_since, self.message = state, now, message

    def _cancel(self, now, why, sound="cancel"):
        self.event("cancel", f"Cancelled: {why}", sound)
        self.turret.command(speed_ms=0)
        self._go(CANCELLED, now, why)

    # ------------------------------------------------------------ commands from the UI
    def set_armed(self, on):
        self.armed = bool(on)
        self.event("arm", "ARMED" if self.armed else "Disarmed", "arm" if self.armed else "disarm")
        if not self.armed and self.state in (ACQUIRED, COUNTDOWN):
            self._cancel(time.time(), "disarmed", sound=None)    # the disarm sound already plays

    def set_mode(self, mode):
        if mode not in ("auto", "manual") or mode == self.mode:
            return
        if self.state in (ACQUIRED, COUNTDOWN):
            self._cancel(time.time(), "mode changed")
        self.mode = mode
        self.event("mode", f"Mode: {mode.upper()}")

    def ui_cancel(self):
        if self.state in (ACQUIRED, COUNTDOWN):
            self._cancel(time.time(), "cancelled from the UI")

    def manual_fire(self, sol, target_label, distance):
        """Fire button (manual mode). Returns an error string or ''."""
        if self.mode != "manual":
            return "switch to MANUAL to fire from the UI"
        if not self.armed:
            return "not armed"
        if self.state not in (IDLE, CANCELLED):
            return f"busy ({self.state})"
        if sol is None or not sol.ok:
            return "no valid shot to that target" + (f" ({sol.reason})" if sol is not None and sol.reason else "")
        self._fire(time.time(), sol, target_label, distance)
        return ""

    def set_outcome(self, shot_id, outcome):
        for s in self.shots:
            if s.id == shot_id and outcome in ("catch", "miss", ""):
                s.outcome = outcome
                self.shots_version += 1
                self._rewrite_csv()

    # ------------------------------------------------------------ shots
    def _fire(self, now, sol, target_label, distance):
        shot = Shot(id=len(self.shots) + 1, time=time.strftime("%Y-%m-%d %H:%M:%S"), mode=self.mode,
                    target=target_label, distance_m=round(distance, 2), pan_deg=round(sol.pan_deg, 1),
                    tilt_deg=round(sol.tilt_deg, 1), speed_ms=round(sol.speed_ms, 2),
                    flight_s=round(sol.flight_s, 2), descent_deg=round(sol.descent_deg, 1))
        self.shots.append(shot)
        self.shots_version += 1
        self._rewrite_csv()
        self.event("fire", f"FIRE at {target_label}: {shot.distance_m:.2f} m, pan {shot.pan_deg:+.1f}, "
                           f"tilt {shot.tilt_deg:.1f}, {shot.speed_ms:.2f} m/s (simulated)", "fire")
        self._go(FIRING, now, f"Firing at {target_label}")

    def _rewrite_csv(self):
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            with open(self.csv_path, "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(asdict(self.shots[0]).keys()) if self.shots else ["id"])
                w.writeheader()
                for s in self.shots:
                    w.writerow(asdict(s))
        except OSError as e:
            print("Couldn't write the shot log:", e)

    # ------------------------------------------------------------ the state machine
    def tick(self, people, aim_pid, sol, now, distance_of):
        """Run once per frame. people: tracked Person objects; sol: current Solution for aim_pid."""
        self.turret.step(now)
        by_id = {p.id: p for p in people}
        in_state = now - self.state_since

        # new or returning people: "target acquired" (only when armed and not busy, rate-limited).
        # Anyone who arrives during the overall gap is queued until it has passed.
        here = {p.id for p in people}
        for p in people:
            last = self.seen.get(p.id)
            self.seen[p.id] = now
            if last is None or now - last >= ABSENT_S:
                self.pending_spot[p.id] = last is not None          # True = coming back
                self.arrived[p.id] = now
            self.gone_done.discard(p.id)
        for pid in list(self.pending_spot):
            if pid not in here or now - self.spot_said.get(pid, -1e9) < SPOT_PER_PERSON_S:
                del self.pending_spot[pid]                          # gone again, or announced recently
            elif self.armed and self.state in (IDLE, COOLDOWN) and now - self.last_spot >= SPOT_GAP_S:
                back = self.pending_spot.pop(pid)
                self.last_spot = self.spot_said[pid] = now
                self.event("spotted", f"Target acquired: P{pid}" + (" (back)" if back else ""), "acquired")
                break                                               # one per tick; the gap spaces the rest
            elif not self.armed:
                del self.pending_spot[pid]
        # people who were in view and have now left: "target lost" (same limits as above)
        for pid, last in self.seen.items():
            if pid in here or pid in self.gone_done or now - last < ABSENT_S:
                continue
            self.gone_done.add(pid)
            if (last - self.arrived.get(pid, last) >= LOST_MIN_SEEN_S and self.armed
                    and self.state in (IDLE, COOLDOWN) and now - self.last_spot >= SPOT_GAP_S
                    and now - self.lost_said.get(pid, -1e9) >= SPOT_PER_PERSON_S):
                self.last_spot = self.lost_said[pid] = now
                self.event("gone", f"Target lost: P{pid}", "lost")
        for pid in [k for k, t in self.seen.items() if now - t > 600]:
            del self.seen[pid]          # forget people not seen for 10 minutes
            self.arrived.pop(pid, None)
            self.gone_done.discard(pid)

        # remember waves so an old wave never triggers later; announce new ones
        for p in people:
            if p.waved_at > self.handled_wave.get(p.id, -1e9):
                self.handled_wave[p.id] = p.waved_at
                fresh = True
            else:
                fresh = False
            if fresh:
                if self.mode != "auto":
                    self.event("wave", f"P{p.id} waved (ignored in MANUAL mode)")
                elif not self.armed:
                    self.event("wave", f"P{p.id} waved, but the turret is DISARMED")
                elif self.state == IDLE:
                    self.target_pid = p.id
                    self.event("acquired", f"P{p.id} waved: countdown starting", "wave")
                    self._go(ACQUIRED, now, f"Target P{p.id}")
                    in_state = 0.0
                    self.lost_since = None
                elif p.id != self.target_pid:
                    self.event("wave", f"P{p.id} waved while {self.state}: ignored")

        # aim the (simulated) turret at whatever the solver is tracking
        if sol is not None and sol.path:
            self.turret.command(pan=sol.pan_deg, tilt=sol.tilt_deg)

        if self.state in (ACQUIRED, COUNTDOWN):
            p = by_id.get(self.target_pid)
            if p is None:
                self.lost_since = self.lost_since or now
                if now - self.lost_since > LOST_GRACE_S:
                    self._cancel(now, f"lost track of P{self.target_pid}", sound="lost")
                    return
            else:
                self.lost_since = None
                if now < p.cancel_until:
                    self._cancel(now, f"P{p.id} put both hands up")
                    return
            target_sol = sol if aim_pid == self.target_pid else None
            if target_sol is not None and target_sol.path:
                self.turret.command(speed_ms=target_sol.speed_ms)

            if self.state == ACQUIRED and in_state >= ACQUIRE_S:
                self._go(COUNTDOWN, now, f"Target P{self.target_pid}: stand still")
                self.last_tick = None
            if self.state == COUNTDOWN:
                left = self.settings.countdown_s - in_state
                n = math.ceil(left)
                if left > 0 and n != self.last_tick:
                    self.last_tick = n
                    self.event("tick", f"{n}", "tick")
                if left <= 0:
                    if p is None:
                        self._cancel(now, f"lost track of P{self.target_pid}", sound="lost")
                    elif target_sol is None or not target_sol.ok:
                        why = target_sol.reason if target_sol is not None else "no firing solution"
                        self._cancel(now, f"no shot: {why}")
                    else:
                        self._fire(now, target_sol, f"P{p.id}", distance_of(p))
            return

        if people:
            self.empty_since = None
        elif self.empty_since is None:
            self.empty_since = now
        if (self.state == IDLE and self.armed and self.mode == "auto" and self.empty_since is not None
                and now - self.empty_since >= SEARCH_AFTER_S and now - self.last_search >= SEARCH_EVERY_S):
            self.last_search = now
            self.event("search", "Searching (nobody in view)", "searching")

        if self.state == FIRING and in_state >= FIRING_S:
            self.turret.command(speed_ms=0)
            self._go(COOLDOWN, now, "Reloading")
        elif self.state == COOLDOWN and in_state >= self.settings.cooldown_s:
            self.target_pid = None
            self._go(IDLE, now, "Waiting for a wave" if self.mode == "auto" else "Manual: click a target")
        elif self.state == CANCELLED and in_state >= CANCELLED_S:
            self.target_pid = None
            self._go(IDLE, now, "Waiting for a wave" if self.mode == "auto" else "Manual: click a target")

    def as_dict(self, now):
        left = None
        if self.state == COUNTDOWN:
            left = max(0.0, self.settings.countdown_s - (now - self.state_since))
        return {"state": self.state, "mode": self.mode, "armed": self.armed, "target_pid": self.target_pid,
                "message": self.message, "countdown_left": None if left is None else round(left, 2),
                "settings": asdict(self.settings)}

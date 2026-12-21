#!/usr/bin/env python3
"""ChocTurret: trajectory solver.

Given a target point (the mouth), work out how the turret should aim and fire:
pan angle, tilt (elevation) angle and launch speed, so a Malteser arrives at the
mouth on the way DOWN (a catchable lob), allowing for air drag.

Coordinate frames
-----------------
Kinect camera frame (what the vision code produces), metres:
    x = right, y = DOWN, z = forward (out of the lens)
World frame used here, metres, origin at the Kinect lens:
    X = right, Y = UP, Z = forward (horizontal), corrected for the Kinect's own tilt

Run this file directly for a self-test:   .venv/bin/python software/ballistics/ballistics.py
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

G = 9.81  # m/s^2


# ---------------------------------------------------------------- parameters
@dataclass
class Ball:
    """Malteser properties. All TBC: weigh/measure ~20 and update."""
    mass_kg: float = 0.0020
    diameter_m: float = 0.020
    drag_coeff: float = 0.47      # smooth sphere; a lumpy Malteser may be a bit higher
    air_density: float = 1.20     # kg/m^3 at room temperature

    @property
    def k(self) -> float:
        """Drag constant: acceleration = -k |v| v."""
        area = math.pi * (self.diameter_m / 2) ** 2
        return 0.5 * self.air_density * self.drag_coeff * area / self.mass_kg


@dataclass
class Turret:
    """Turret geometry and limits. Positions are TBC until the turret is built and calibrated."""
    # Tilt-axis pivot, relative to the Kinect lens in the WORLD frame (right, up, forward), metres
    pivot: tuple = (0.15, 0.12, 0.0)
    muzzle_length_m: float = 0.10     # pivot to muzzle along the barrel
    tilt_min_deg: float = 35.0        # SR-1: lob only
    tilt_max_deg: float = 75.0
    speed_max_ms: float = 9.0         # SR-2 cap (TBC)
    speed_min_ms: float = 1.5
    min_descent_deg: float = 30.0     # ball must arrive descending at least this steeply
    kinect_tilt_deg: float = 0.0      # Kinect's own tilt (+ = pointing up). Keep it level for now.


@dataclass
class Solution:
    ok: bool
    reason: str = ""
    pan_deg: float = 0.0             # + = right, from the pivot
    tilt_deg: float = 0.0            # elevation of the barrel
    speed_ms: float = 0.0            # muzzle (exit) speed
    flight_s: float = 0.0
    arrival_speed_ms: float = 0.0
    descent_deg: float = 0.0         # angle below horizontal at arrival
    apex_m: float = 0.0              # highest point, height above the Kinect lens
    horiz_m: float = 0.0             # horizontal distance pivot -> target
    target_height_m: float = 0.0     # target height above the Kinect lens
    path: list = field(default_factory=list)   # [(horizontal_m from pivot, height_m), ...]


# ---------------------------------------------------------------- frames
def camera_to_world(xyz_cam, kinect_tilt_deg: float = 0.0):
    """Kinect camera coords (x right, y down, z fwd) -> world (X right, Y up, Z fwd)."""
    x, y, z = xyz_cam
    yu = -y
    t = math.radians(kinect_tilt_deg)
    return (x, yu * math.cos(t) + z * math.sin(t), -yu * math.sin(t) + z * math.cos(t))


# ---------------------------------------------------------------- simulation
def _simulate_grid(thetas, speeds, start_r, start_h, R, k, dt=0.004, t_max=3.0):
    """Vectorised flight of many (tilt, speed) pairs in the vertical plane.

    Returns, for each pair, the height / vertical velocity / speed / time at the moment the ball
    reaches horizontal distance R (NaN if it never gets there).
    """
    th = np.asarray(thetas, float)
    v0 = np.asarray(speeds, float)
    r = np.asarray(start_r, float).copy()
    h = np.asarray(start_h, float).copy()
    vr = v0 * np.cos(th)
    vh = v0 * np.sin(th)
    n = th.size
    out_h = np.full(n, np.nan)
    out_vh = np.full(n, np.nan)
    out_vr = np.full(n, np.nan)
    out_t = np.full(n, np.nan)
    active = r < R
    t = 0.0
    while active.any() and t < t_max:
        sp = np.hypot(vr, vh)
        ar = -k * sp * vr
        ah = -G - k * sp * vh
        r_new = r + vr * dt + 0.5 * ar * dt * dt
        h_new = h + vh * dt + 0.5 * ah * dt * dt
        vr_new = vr + ar * dt
        vh_new = vh + ah * dt
        cross = active & (r_new >= R)
        if cross.any():
            f = (R - r[cross]) / np.maximum(r_new[cross] - r[cross], 1e-9)
            out_h[cross] = h[cross] + f * (h_new[cross] - h[cross])
            out_vh[cross] = vh[cross] + f * (vh_new[cross] - vh[cross])
            out_vr[cross] = vr[cross] + f * (vr_new[cross] - vr[cross])
            out_t[cross] = t + f * dt
            active &= ~cross
        active &= h_new > -3.0      # fell far below: give up on it
        r, h, vr, vh = r_new, h_new, vr_new, vh_new
        t += dt
    return out_h, out_vh, out_vr, out_t


def _trace(theta, v0, start_r, start_h, R, k, dt=0.002, t_max=3.0):
    """One trajectory at fine resolution, until a little past R. Returns path + arrival data."""
    r, h = start_r, start_h
    vr, vh = v0 * math.cos(theta), v0 * math.sin(theta)
    path = [(r, h)]
    t, apex = 0.0, h
    arrival = None
    while t < t_max and r < R + 0.25 and h > -3.0:
        sp = math.hypot(vr, vh)
        ar, ah = -k * sp * vr, -G - k * sp * vh
        r_new = r + vr * dt + 0.5 * ar * dt * dt
        h_new = h + vh * dt + 0.5 * ah * dt * dt
        vr_new, vh_new = vr + ar * dt, vh + ah * dt
        if arrival is None and r_new >= R:
            f = (R - r) / max(r_new - r, 1e-9)
            arrival = (t + f * dt, vr + f * (vr_new - vr), vh + f * (vh_new - vh))
        r, h, vr, vh = r_new, h_new, vr_new, vh_new
        apex = max(apex, h)
        t += dt
        path.append((r, h))
    return path, arrival, apex


# ---------------------------------------------------------------- solver
def solve(target_world, turret: Turret | None = None, ball: Ball | None = None,
          tilt_step_deg: float = 2.0, speed_step: float = 0.1) -> Solution:
    """Aim at target_world (X right, Y up, Z forward, metres from the Kinect lens).

    Picks, among all tilts in the allowed range, the gentlest shot (lowest launch speed) that
    hits the target while descending at least min_descent_deg, within the speed cap.
    """
    turret = turret or Turret()
    ball = ball or Ball()
    px, py, pz = turret.pivot
    tx, ty, tz = target_world
    dx, dz = tx - px, tz - pz
    R = math.hypot(dx, dz)                 # horizontal distance pivot -> target
    H = ty                                 # target height (above Kinect lens)
    pan = math.degrees(math.atan2(dx, dz))
    base = Solution(ok=False, pan_deg=pan, horiz_m=R, target_height_m=H)
    if R < 0.5:
        base.reason = "target too close (< 0.5 m)"
        return base

    thetas_deg = np.arange(turret.tilt_min_deg, turret.tilt_max_deg + 1e-9, tilt_step_deg)
    speeds = np.arange(turret.speed_min_ms, turret.speed_max_ms + 1e-9, speed_step)
    TH, V = np.meshgrid(np.radians(thetas_deg), speeds, indexing="ij")
    L = turret.muzzle_length_m
    start_r = L * np.cos(TH)
    start_h = py + L * np.sin(TH)
    h_at, vh_at, vr_at, t_at = _simulate_grid(TH.ravel(), V.ravel(), start_r.ravel(), start_h.ravel(), R, ball.k)
    h_at = h_at.reshape(TH.shape)
    vh_at = vh_at.reshape(TH.shape)
    vr_at = vr_at.reshape(TH.shape)

    best = None   # (speed, theta, descent)
    fallback = None
    for i, th in enumerate(TH[:, 0]):
        err = h_at[i] - H                       # >0: passes above the mouth
        for j in range(len(speeds) - 1):
            e0, e1 = err[j], err[j + 1]
            if np.isnan(e0) or np.isnan(e1) or e0 > 0 or e1 < 0:
                continue                        # need a low -> high crossing between v_j and v_j+1
            f = 0.0 if e1 == e0 else -e0 / (e1 - e0)
            v = speeds[j] + f * (speeds[j + 1] - speeds[j])
            vh = vh_at[i, j] + f * (vh_at[i, j + 1] - vh_at[i, j])
            vr = vr_at[i, j] + f * (vr_at[i, j + 1] - vr_at[i, j])
            if vh >= 0:
                break                           # would arrive still rising: not catchable
            descent = math.degrees(math.atan2(-vh, vr))
            cand = (v, th, descent)
            if descent >= turret.min_descent_deg:
                if best is None or v < best[0]:
                    best = cand
            elif fallback is None or descent > fallback[2]:
                fallback = cand
            break

    chosen = best
    if chosen is None:
        if fallback is None:
            base.reason = "out of reach within the speed / tilt limits"
            return base
        chosen = fallback
        base.reason = f"only a shallow arrival possible ({fallback[2]:.0f} deg)"

    v, th, descent = chosen
    path, arrival, apex = _trace(th, v, L * math.cos(th), py + L * math.sin(th), R, ball.k)
    sol = Solution(ok=best is not None, reason=base.reason, pan_deg=pan, tilt_deg=math.degrees(th),
                   speed_ms=v, horiz_m=R, target_height_m=H, apex_m=apex, path=path, descent_deg=descent)
    if arrival:
        sol.flight_s = arrival[0]
        sol.arrival_speed_ms = math.hypot(arrival[1], arrival[2])
        sol.descent_deg = math.degrees(math.atan2(-arrival[2], arrival[1]))
    return sol


# ---------------------------------------------------------------- self-test
def _self_test():
    import time
    print("Ball drag constant k = %.4f 1/m (terminal speed %.1f m/s)" % (Ball().k, math.sqrt(G / Ball().k)))

    # 1. With no drag, compare against the textbook formula.
    nodrag = Ball(drag_coeff=0.0)
    tur = Turret(pivot=(0, 0, 0), muzzle_length_m=0.0)
    R, H, th = 2.5, 0.6, math.radians(60)
    v_exact = math.sqrt(G * R * R / (2 * math.cos(th) ** 2 * (R * math.tan(th) - H)))
    h, vh, vr, t = _simulate_grid(np.array([th]), np.array([v_exact]), np.array([0.0]), np.array([0.0]), R, nodrag.k)
    print(f"No-drag check: v={v_exact:.3f} m/s at 60 deg lands at height {h[0]:.4f} m (expected {H})")
    assert abs(h[0] - H) < 0.003

    # 2. Typical shots: standing adult, desk-mounted turret.
    for label, cam in [("2.5 m, straight ahead", (0.0, -0.45, 2.5)),
                       ("1.5 m, to the right", (0.6, -0.55, 1.4)),
                       ("3.5 m, to the left", (-1.0, -0.40, 3.3)),
                       ("6 m (too far?)", (0.0, -0.4, 6.0))]:
        t0 = time.perf_counter()
        s = solve(camera_to_world(cam))
        ms = (time.perf_counter() - t0) * 1000
        if s.path:
            print(f"{label:22s} ok={s.ok!s:5s} pan {s.pan_deg:+6.1f}  tilt {s.tilt_deg:5.1f}  v {s.speed_ms:4.2f} m/s  "
                  f"flight {s.flight_s:4.2f} s  descent {s.descent_deg:4.1f} deg  apex {s.apex_m:+.2f} m  [{ms:.0f} ms] {s.reason}")
        else:
            print(f"{label:22s} ok=False  {s.reason}  [{ms:.0f} ms]")
        # check the traced path really passes through the target
        if s.path:
            pts = np.array(s.path)
            i = np.searchsorted(pts[:, 0], s.horiz_m)
            if 0 < i < len(pts):
                r0, h0 = pts[i - 1]
                r1, h1 = pts[i]
                hh = h0 + (s.horiz_m - r0) / (r1 - r0) * (h1 - h0)
                assert abs(hh - s.target_height_m) < 0.02, (hh, s.target_height_m)
    print("Self-test passed.")


if __name__ == "__main__":
    _self_test()

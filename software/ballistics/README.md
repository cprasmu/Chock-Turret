# Trajectory solver

`ballistics.py` works out how the turret should fire at a target (the mouth):

- **pan** (left/right) from the turret's pivot to the target
- **tilt** (barrel elevation), within 35–75°
- **launch speed**, within the speed cap

It simulates the Malteser's flight **with air drag** and picks the gentlest shot (lowest launch speed) that arrives **on the way down**, at least 30° below horizontal, so it can be caught. If only a flatter arrival is possible it says so; if the target is out of reach or too close, it returns "no shot" with the reason.

Self-test (checks against the no-drag textbook formula and some typical shots):

```bash
.venv/bin/python software/ballistics/ballistics.py
```

## Settings to update as the project firms up (top of `ballistics.py`)

| Setting | Now | Replace with |
|---|---|---|
| `Ball.mass_kg`, `Ball.diameter_m` | 2.0 g, 20 mm (estimates) | measured average of ~20 Maltesers |
| `Ball.drag_coeff` | 0.47 (smooth sphere) | tuned from test shots |
| `Turret.pivot` | 0.15 m right, 0.12 m above, level with the Kinect lens | measured once the turret is built |
| `Turret.muzzle_length_m` | 0.10 m | from the CAD |
| `Turret.speed_max_ms` | 9 m/s | safety cap, confirm |
| `Turret.min_descent_deg` | 30° | tune for catchability |
| `Turret.kinect_tilt_deg` | 0 (keep the Kinect level) | read from the Kinect's accelerometer later |

Coordinates: the vision code gives Kinect camera coordinates (x right, y down, z forward); `camera_to_world()` converts them to world coordinates (X right, Y up, Z forward, from the Kinect lens) allowing for the Kinect's tilt.

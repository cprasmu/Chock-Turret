# Pose detection prototype (Kinect V1 + MediaPipe)

## Setup (once, after the Kinect setup)

```bash
bash software/vision/setup_vision.sh
```

This installs MediaPipe into `.venv` and downloads the pose model (~9 MB) to `software/vision/models/` (ignored by git).

## Run

```bash
.venv/bin/python software/vision/pose_test.py
```

Stand ~1.5–3.5 m from the Kinect, facing it.

| You do | You see |
|---|---|
| Stand in view | Skeleton + ID (P1, P2…), mouth marker with distance, 3D mouth position at the bottom |
| Raise your **left** hand above your shoulder and wave side to side | **P1 WAVE!** |
| Hold **both** hands above your head | **P1 CANCEL** |
| Walk around | The **top-down radar** panel (right) shows each person's position, angle from the Kinect's centre line (+ = right, as seen from the Kinect) and distance, with a 2 s trail |

Keys: `r` toggle radar, `d` toggle depth inset, `s` snapshot to `captures/`, `q` quit.

The radar uses the mouth's 3D position, or the chest (shoulder centre) if the mouth has no depth reading, e.g. when facing away. The text at the bottom also shows each person's **bearing** (left/right angle) and **elevation** (up/down angle) from the Kinect. These are the angles the turret will aim with, once the turret's offset from the Kinect is calibrated.

## Notes

- Depth is `DEPTH_REGISTERED` (millimetres, aligned to the colour image), so the depth pixel under the mouth marker is the mouth's distance.
- 3D positions use approximate Kinect camera numbers (fx = fy = 525, centre 319.5, 239.5); proper calibration comes later.
- Tuning constants are at the top of `pose_test.py` (wave amplitude, window, cancel hold time, model size).

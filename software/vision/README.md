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

| Touch your **nose** with a fingertip and hold ~½ s | Screenshot of the whole window saved to `captures/ui_<time>_P1_nose.png` ("SNAPSHOT SAVED" flashes; 3 s cooldown) |
| Wave, or just stand there | **Aiming**: the target is whoever waved in the last 5 s, otherwise the nearest person. The radar shows the turret (white triangle) and its aim line with the **pan** angle; the **side view** (right) shows the predicted arc into the mouth with **tilt**, **launch speed**, flight time and arrival angle. Green = good shot, orange = marginal, "NO SHOT" = out of limits |

Keys: `r` toggle radar, `t` toggle side view, `d` toggle depth inset, `s` snapshot to `captures/`, `q` quit.

The shot maths lives in `software/ballistics/` (see its README for the settings to measure and update).

The radar uses the mouth's 3D position, or the chest (shoulder centre) if the mouth has no depth reading, e.g. when facing away. The text at the bottom also shows each person's **bearing** (left/right angle) and **elevation** (up/down angle) from the Kinect. These are the angles the turret will aim with, once the turret's offset from the Kinect is calibrated.

## Notes

- Depth is `DEPTH_REGISTERED` (millimetres, aligned to the colour image), so the depth pixel under the mouth marker is the mouth's distance.
- 3D positions use approximate Kinect camera numbers (fx = fy = 525, centre 319.5, 239.5); proper calibration comes later.
- IDs stay stable through short dropouts (e.g. a hand over the face): someone who reappears within 5 s, within 0.5 m of where they were lost, gets their old ID and wave lock back (`REID_WINDOW_S`, `REID_MAX_M`).
- Tuning constants are at the top of `pose_test.py` (wave amplitude, window, cancel hold time, model size).

# Kinect V1 on the Mac (Python)

## Setup (once)

1. Plug in the Kinect: its **12 V power adapter** plus USB, straight into the Mac (no hub).
2. From the repo folder in Terminal:

   ```bash
   bash software/kinect/setup_mac.sh
   ```

   This installs libfreenect with Homebrew, creates `.venv/` in the repo, and builds and installs the `freenect` Python module there. The libfreenect source lands in `software/kinect/third_party/` (ignored by git; keep it, because the Python module links to it).

## Test

1. Hardware check without Python: `freenect-glview` (shows depth + colour; press `q` in its window to quit).
2. Python test:

   ```bash
   .venv/bin/python software/kinect/kinect_test.py
   ```

   This shows colour and depth side by side, with the distance at the centre crosshair.

   | Control | Action |
   |---|---|
   | **Tilt** slider (top of window) | Set the tilt angle, −27° … +27° |
   | ↑ / ↓ (or `w` / `z`) | Tilt up / down 2° |
   | `0` | Level |
   | `l` | Cycle the Kinect's LED colour |
   | `s` | Save a snapshot to `captures/` |
   | `q` / Esc | Quit (the Kinect returns to level) |

   The colour view shows the target angle and the angle the Kinect reports from its own accelerometer.

## Known macOS quirks

- If a program crashes while the Kinect is open, it can get stuck: unplug the 12 V power for ~5 s and plug it back in.
- Tilt motor / LED may not work on some Kinect models (e.g. 1473); the cameras are what we need.
- Only one program can use the Kinect at a time.

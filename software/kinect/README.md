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

## Starting and stopping cleanly

All the Kinect scripts (and the web UI server) start the Kinect with `start_kinect()`, which **retries the open a few times**. On macOS the first open after another program has used the Kinect sometimes fails with `send_cmd: Bad cmd ...` and a second try works. If it still won't open, the script USB-resets the Kinect, waits for macOS to find it again and tries once more.

On quit they just release the Kinect. (A USB reset on every quit was tried, but it seemed to leave the Kinect in a worse state, so it's off.)

To reset it by hand, use **Kinect: USB reset (if it's stuck)** in VS Code, or `.venv/bin/python software/kinect/kinect_reset.py`.

## If the Kinect stops working ("send_cmd: ... control transfer failed")

This means the Kinect is stuck, usually after a program stopped without releasing it. Even `freenect-glview` fails. What fixed it here:

1. Quit VS Code and any Kinect programs (`pkill -f kinect_test.py; pkill -f pose_test.py; pkill freenect-glview`).
2. Unplug **both** the 12 V adapter and the USB for ~30 s (with USB still in, part of the Kinect stays powered).
3. Plug back in, wait ~10 s for the green LED, then test with `freenect-glview` before Python.
4. Still stuck: restart the Mac (clears a hidden process still holding the device).

To avoid it: quit with `q` in the video window. The scripts also release the Kinect if VS Code's stop button is used.

## Known macOS quirks

- If a program crashes while the Kinect is open, it can get stuck: unplug the 12 V power for ~5 s and plug it back in.
- Tilt motor / LED may not work on some Kinect models (e.g. 1473); the cameras are what we need.
- Only one program can use the Kinect at a time.

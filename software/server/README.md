# ChocTurret web UI

A Python server (FastAPI) that runs the vision pipeline (Kinect + MediaPipe pose, the same code as `software/vision/pose_test.py`) and serves a browser UI. You can open the UI on the Mac or on any phone or laptop on your home network.

## Setup (once)

After the Kinect and vision setup:

```
software/server/setup_server.sh
```

## Run

| How | Command / VS Code |
|---|---|
| With the Kinect | `.venv/bin/python software/server/server.py`, or **Web UI: server (Kinect)** in Run and Debug |
| Without hardware | `.venv/bin/python software/server/server.py --sim`, or **Web UI: server (simulation)** |
| Also start the webcam | add `--webcam` (or use the WEBCAM button in the UI) |

Then open **http://localhost:8000**. The terminal also prints an address such as `http://192.168.1.20:8000` for other devices on the network. The first time, macOS may ask whether Python can accept incoming network connections: allow it if you want phone access. Add `--host 127.0.0.1` to keep it to this Mac only.

**Stopping:** click **SHUT DOWN** in the Settings panel, or press Ctrl+C in the terminal. Both release the Kinect cleanly. VS Code's red stop button may kill the server without that cleanup. If the Kinect then won't open, the next start retries it a few times (and USB-resets it as a last resort). If the page says the Kinect is stuck, unplug its 12 V power and USB for ~30 s.

**Simulation** (`--sim`) replaces the Kinect with two made-up people on a 24-second loop. P1 waves at 3 s, which leads to a countdown and a shot. P1 waves again at 13 s and puts both hands up, which cancels it. P2 walks slowly left and right. It's handy for trying the UI without the Kinect plugged in.

## What's on the page

| Panel | What it does |
|---|---|
| Header | State (IDLE / TARGET ACQUIRED / COUNTDOWN / FIRE / RELOADING / CANCELLED), the turret "eye", **ARM** switch, **AUTO / MANUAL** mode, browser sound on/off |
| Live view | Kinect colour / depth / blend, with skeletons, IDs + distance, mouth markers, WAVE / CANCEL banners, the target reticle, and the **predicted path** drawn from the camera's point of view. Big countdown numbers. Snapshot button (saves the camera, radar and side view to `captures/`). Webcam view |
| Fire control | Target, distance, pan, tilt, launch speed and flight time; FIRE (manual mode, press twice to confirm); CANCEL during a countdown |
| Radar | Top-down view: the Kinect's field of view, people with movement trails, the turret and its aim line |
| Trajectory | Side view of the shot: barrel angle, arc, apex and head position, launch speed, flight time and arrival angle |
| Status | Vision fps and pose time, turret pan/tilt (actual → commanded), flywheel rpm, Kinect tilt (slider + LEVEL) |
| People | Everyone tracked, with distance, bearing, elevation and gesture badges. In manual mode each has an AIM button |
| Events | Log of waves, targets, countdown ticks, shots, cancels and refusals |
| Shot log | Every shot with its numbers. Mark each one **catch** or **miss**, and export to CSV (also saved to `logs/shots.csv`) |
| Settings | Countdown length, cooldown, speed cap, SHUT DOWN |

## How firing works

- **AUTO:** someone waves their LEFT hand → double beep, the turret turns to them → countdown (3 s by default) → fire. The countdown is aborted if they put both hands up, if they're lost from view for more than 0.6 s, if there's no valid shot, if you press CANCEL, or if you disarm.
- **MANUAL:** click a person (or any point that has a depth reading) on the live view, or use AIM in the People list. The arc shows where the shot would go. Then press FIRE twice. Waves are logged but ignored.
- Every shot needs **ARMED** on.

## Not real yet

- **The turret hardware is simulated.** Pan/tilt and the flywheels are modelled (they move at believable speeds), and a "shot" is only logged. When the ESP32/turret link exists, it will replace `SimTurret` in `controller.py`, and ARM will follow the **physical arm switch** (SR-7). The UI won't be able to override it.
- **Sounds play in the browser** (press SOUND OFF to enable them). Each event plays a random clip from `sounds/<event>/` if you've put any there (see `sounds/README.md`), otherwise a synthesised beep. Later the turret's own speaker will play them.
- Settings aren't saved between runs yet, and the calibration page (UI-7) and clip recording (UI-11) are still to do.

## Files

| File | Role |
|---|---|
| `server.py` | FastAPI app: page, MJPEG video streams, WebSocket (state out, commands in), CSV export, clean shutdown |
| `engine.py` | Background vision thread: Kinect or simulator → pose → tracking/gestures → target choice → ballistics solve → controller |
| `controller.py` | Fire state machine, settings, simulated turret, shot log |
| `sim.py` | Simulated Kinect + people |
| `static/` | The page (`index.html`, `style.css`, `app.js`). Plain HTML/JS with no build step |

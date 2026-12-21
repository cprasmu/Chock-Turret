#!/usr/bin/env python3
"""ChocTurret web UI server.

    .venv/bin/python software/server/server.py            # with the Kinect
    .venv/bin/python software/server/server.py --sim      # simulated people, no hardware needed

Then open http://localhost:8000 (or the network address it prints, e.g. from a phone).
Stop with Ctrl+C or the UI's "Shut down" button: both release the Kinect cleanly.
"""

import argparse
import asyncio
import csv
import io
import json
import math
import os
import socket
import sys
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from urllib.parse import quote

os.environ.setdefault("OPENCV_AVFOUNDATION_SKIP_AUTH", "1")   # see software/vision/dual_camera_test.py

try:
    import uvicorn
    from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
    from fastapi.responses import FileResponse, Response, StreamingResponse
    from fastapi.staticfiles import StaticFiles
except ImportError:
    sys.exit("FastAPI isn't installed: run software/server/setup_server.sh first (and use the repo's .venv python).")

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
STATIC = HERE / "static"
SOUNDS = HERE.parents[1] / "sounds"          # <repo>/sounds/<event>/*.wav: your own sound files (not in git)
SOUND_EVENTS = {
    "arm": "turret armed",
    "disarm": "turret disarmed",
    "acquired": "a person is first seen, or comes back into view (when armed)",
    "wave": "a wave started the countdown",
    "tick": "each countdown second",
    "fire": "firing",
    "cancel": "countdown cancelled (both hands up, UI cancel, no shot)",
    "lost": "someone leaves the view (when armed), or the target walks away mid-countdown",
    "searching": "armed, nobody in view for a while",
    "snap": "snapshot saved",
    "error": "something refused (e.g. fire while disarmed)",
}
AUDIO_EXT = {".wav", ".mp3", ".ogg", ".m4a", ".aac", ".flac"}
for _ev in SOUND_EVENTS:
    (SOUNDS / _ev).mkdir(parents=True, exist_ok=True)
STATE_HZ = 15

ENGINE = None
SERVER = None


def stopping():
    return SERVER is not None and SERVER.should_exit


@asynccontextmanager
async def lifespan(app):
    ENGINE.start()
    yield
    ENGINE.stop()


app = FastAPI(title="ChocTurret", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.mount("/sounds", StaticFiles(directory=SOUNDS), name="sounds")


@app.get("/api/sounds")
async def sounds():
    """Sound files per event, re-read on every call so new files show up after a page reload."""
    out = {}
    for ev, desc in SOUND_EVENTS.items():
        files = sorted(f.name for f in (SOUNDS / ev).iterdir() if f.suffix.lower() in AUDIO_EXT)
        out[ev] = {"description": desc, "files": [f"/sounds/{ev}/{quote(n)}" for n in files]}
    return out


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


async def _mjpeg(request: Request, get_frame):
    last = None
    while not stopping():
        if await request.is_disconnected():
            break
        frame = get_frame()
        if frame is not None and frame is not last:
            last = frame
            yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(frame)).encode() +
                   b"\r\n\r\n" + frame + b"\r\n")
        await asyncio.sleep(0.015)


def _stream(gen):
    return StreamingResponse(gen, media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-store"})


@app.get("/stream/colour.mjpg")
async def stream_colour(request: Request):
    return _stream(_mjpeg(request, lambda: ENGINE.jpeg["colour"]))


@app.get("/stream/depth.mjpg")
async def stream_depth(request: Request):
    async def gen():
        ENGINE.want_depth += 1
        try:
            async for chunk in _mjpeg(request, lambda: ENGINE.jpeg["depth"]):
                yield chunk
        finally:
            ENGINE.want_depth -= 1
    return _stream(gen())


@app.get("/stream/webcam.mjpg")
async def stream_webcam(request: Request):
    return _stream(_mjpeg(request, lambda: ENGINE.webcam.jpeg))


@app.get("/api/shots.csv")
async def shots_csv():
    shots = ENGINE.ctrl.shots
    buf = io.StringIO()
    if shots:
        w = csv.DictWriter(buf, fieldnames=list(asdict(shots[0]).keys()))
        w.writeheader()
        for s in shots:
            w.writerow(asdict(s))
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="chocturret_shots.csv"'})


@app.websocket("/ws")
async def ws(sock: WebSocket):
    await sock.accept()
    ctrl = ENGINE.ctrl
    sent_seq = max(0, ctrl.seq - 40)        # new clients get the last 40 events
    sent_shots = -1

    async def receiver():
        while True:
            msg = json.loads(await sock.receive_text())
            if msg.get("cmd") == "shutdown":
                print("Shut down requested from the web UI.")
                SERVER.should_exit = True
            else:
                ENGINE.command(msg)

    recv = asyncio.create_task(receiver())
    try:
        while not stopping() and not recv.done():
            st = ENGINE.snapshot()
            events = [{"seq": s, "t": t, "kind": k, "text": x, "sound": snd}
                      for s, t, k, x, snd in list(ctrl.events) if s > sent_seq]
            if events:
                sent_seq = events[-1]["seq"]
            msg = {"type": "state", "state": st, "events": events}
            if ctrl.shots_version != sent_shots:
                sent_shots = ctrl.shots_version
                msg["shots"] = [asdict(s) for s in ctrl.shots[-100:]]
            await sock.send_text(to_json(msg))
            await asyncio.sleep(1 / STATE_HZ)
        if stopping():
            await sock.send_text(json.dumps({"type": "bye"}))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        recv.cancel()


def _clean(o):
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def to_json(msg):
    try:
        return json.dumps(msg, allow_nan=False)
    except ValueError:              # a NaN/Infinity somewhere: browsers can't parse those
        return json.dumps(_clean(msg))


def lan_address():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return None


def main():
    global ENGINE, SERVER
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sim", action="store_true", help="simulated people instead of the Kinect")
    ap.add_argument("--host", default="0.0.0.0", help="0.0.0.0 = reachable from other devices on your network "
                                                      "(default); 127.0.0.1 = this computer only")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--webcam", action="store_true", help="also start the Logitech webcam view")
    args = ap.parse_args()

    from engine import Engine          # imports the vision code (Kinect + MediaPipe)
    ENGINE = Engine(simulate=args.sim)
    if args.webcam:
        ENGINE.webcam.start()

    print(f"\nChocTurret web UI ({'SIMULATION' if args.sim else 'Kinect'}):")
    print(f"  on this Mac:   http://localhost:{args.port}")
    ip = lan_address()
    if ip and args.host == "0.0.0.0":
        print(f"  other devices: http://{ip}:{args.port}")
    print("  stop with Ctrl+C or the Shut down button in the UI\n")

    config = uvicorn.Config(app, host=args.host, port=args.port, log_level="warning",
                            timeout_graceful_shutdown=2)
    SERVER = uvicorn.Server(config)
    try:
        SERVER.run()
    finally:
        ENGINE.stop()                  # make sure the Kinect is released whatever happened
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:      # uvicorn passes Ctrl+C / stop on after shutting down cleanly
        print("Stopped; Kinect released.")
        sys.exit(0)

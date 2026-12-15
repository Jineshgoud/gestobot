"""
main/api_server.py
===================
GestoBot V2 — FastAPI backend.
Serves the Three.js hacker dashboard and streams:
  - Webcam hand tracking data (via webcam_bridge)
  - Arduino hardware data (via hardware_bridge, falls back to DEMO)
"""

import asyncio
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

# Ensure GestoBot root is on sys.path
_root = Path(__file__).parent.parent   # GestoBot/
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from hardware.hardware_bridge import HardwareBridge
import hardware.webcam_bridge as webcam_bridge

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("GestoBot")

# ── App ───────────────────────────────────────────────────────────────────────
app = FastAPI(title="GestoBot V2")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

static_dir = Path(__file__).parent.parent / "static"
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

@app.get("/")
async def root():
    return HTMLResponse((static_dir / "index.html").read_text(encoding="utf-8"))

# ── Video feed endpoint ───────────────────────────────────────────────────────
_placeholder_jpg: bytes | None = None

def _no_camera_frame() -> bytes:
    """Cached 640x480 'NO CAMERA' JPEG so the <img> never hangs blank."""
    global _placeholder_jpg
    if _placeholder_jpg is not None:
        return _placeholder_jpg
    import cv2
    import numpy as np
    img = np.zeros((480, 640, 3), dtype=np.uint8)
    img[:] = (4, 10, 4)  # near-black green
    cv2.putText(img, "NO CAMERA FEED", (150, 220),
                cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 255, 119), 2, cv2.LINE_AA)
    cv2.putText(img, "Server has no webcam — use the tablet camera", (95, 260),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (120, 220, 150), 1, cv2.LINE_AA)
    cv2.putText(img, "(AI Debug tab > Enable Camera)", (170, 290),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (120, 220, 150), 1, cv2.LINE_AA)
    ok, buf = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    _placeholder_jpg = buf.tobytes() if ok else b""
    return _placeholder_jpg

@app.get("/video_feed")
async def video_feed():
    """Stream annotated video frames with hand tracking overlay"""
    import cv2

    def generate():
        while True:
            # Get the latest annotated frame from webcam_bridge
            frame = webcam_bridge.get_latest_frame()
            if frame is not None:
                # Encode frame as JPEG
                ret, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
                if ret:
                    frame_bytes = buffer.tobytes()
                    yield (b'--frame\r\n'
                           b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')
            else:
                # No camera on this host: show a placeholder instead of hanging
                ph = _no_camera_frame()
                if ph:
                    yield (b'--frame\r\n'
                           b'Content-Type: image/jpeg\r\n\r\n' + ph + b'\r\n')
                time.sleep(1.0)

    return StreamingResponse(generate(), media_type="multipart/x-mixed-replace; boundary=frame")

# ── Hardware bridge (Arduino/MPU6050) ─────────────────────────────────────────
arduino = HardwareBridge(port=None, baud=115200)

# ── WebSocket manager ─────────────────────────────────────────────────────────
class WsManager:
    def __init__(self): self._clients: list[WebSocket] = []
    async def connect(self, ws):
        await ws.accept(); self._clients.append(ws)
    def disconnect(self, ws):
        if ws in self._clients:
            self._clients.remove(ws)
    async def broadcast(self, msg):
        dead = []
        for c in list(self._clients):
            try: await c.send_text(msg)
            except: dead.append(c)
        for d in dead:
            if d in self._clients:
                self._clients.remove(d)

mgr = WsManager()

# ── Client-provided servo data (browser hand tracking on the tablet) ─────────
# The tablet runs MediaPipe in its own browser and pushes its servo solution
# up over the same WebSocket. Fresh client data (<1s old) wins over the
# server webcam / Arduino / demo sources in the telemetry loop below.
CLIENT_STATE: dict = {"servos": None, "hand": None, "updated_at": 0.0}

@app.websocket("/ws/telemetry")
async def ws_telemetry(ws: WebSocket):
    await mgr.connect(ws)
    try:
        while True:
            msg = await ws.receive_text()
            try:
                data = json.loads(msg)
            except Exception:
                continue
            # Browser hand tracking sends:
            # {"type": "client_servos", "servos": {...}, "hand": {...}}
            # Validate + clamp — a malformed client message must never
            # crash the telemetry loop.
            if isinstance(data, dict) and data.get("type") == "client_servos":
                raw = data.get("servos")
                if isinstance(raw, dict):
                    try:
                        clean = {}
                        for k in ("base", "shoulder", "elbow", "wrist", "gripper"):
                            v = float(raw[k])
                            if v != v or v in (float("inf"), float("-inf")):
                                raise ValueError(k)
                            clean[k] = int(max(0, min(180, v)))
                    except (KeyError, TypeError, ValueError):
                        continue
                    CLIENT_STATE["servos"] = clean
                    CLIENT_STATE["hand"] = data.get("hand") or {}
                    CLIENT_STATE["updated_at"] = time.time()
    except WebSocketDisconnect:
        mgr.disconnect(ws)

# ── Health check (deploy / tunnel checks) ─────────────────────────────────────
@app.get("/health")
async def health():
    return {"status": "ok", "uptime_s": round(time.time() - BOOT, 1)}

# ── Telemetry loop ────────────────────────────────────────────────────────────
BOOT  = time.time()
LOGS  = ["GestoBot V2 kernel init...", "Loading modules... OK",
         "WebcamBridge: starting MediaPipe hand tracking...",
         "HardwareBridge: scanning for Arduino..."]

# Real AI availability (env keys) — the dashboard used to hardcode READY.
import os
AI_STATUS = {
    "groq": bool(os.environ.get("GROQ_API_KEY")),
    "kimi": bool(os.environ.get("KIMI_API_KEY")),
    "tts": False,  # Kitten TTS model is not bundled with the demo
}

def _real_system_stats():
    """Best-effort real CPU/RAM from /proc (Linux); None when unavailable."""
    try:
        with open("/proc/loadavg") as f:
            load1 = float(f.read().split()[0])
        import os as _os
        cpu = round(min(100.0, load1 / max(1, _os.cpu_count() or 1) * 100), 1)
        mem_total = mem_avail = None
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    mem_total = int(line.split()[1]) / 1024 / 1024
                elif line.startswith("MemAvailable:"):
                    mem_avail = int(line.split()[1]) / 1024 / 1024
        ram = round(mem_total - mem_avail, 2) if mem_total and mem_avail else None
        return cpu, ram
    except Exception:
        return None, None

async def telemetry_loop():
    import random
    while True:
        uptime = time.time() - BOOT
        uh, rem = divmod(int(uptime), 3600); um, us = divmod(rem, 60)

        # ── Prefer tablet (browser) hand data if fresh (<0.75s old) ──────────
        client_fresh = (
            CLIENT_STATE.get("servos")
            and (time.time() - CLIENT_STATE.get("updated_at", 0)) < 0.75
        )
        wc = webcam_bridge.state
        arduino_glove = arduino.latest_glove_data

        use_webcam = wc.get("hand_detected", False)
        use_arduino = arduino_glove.get("connected", False)

        if client_fresh:
            ch = CLIENT_STATE.get("hand") or {}
            servos = CLIENT_STATE["servos"]
            pitch = ch.get("pitch", 0.0)
            roll = ch.get("roll", 0.0)
            yaw = 0.0
            source = "TABLET"
            hand_src = ch
            hand_detected = ch.get("detected", True)
        elif use_webcam and "servos" in wc:
            servos = wc["servos"]
            pitch = wc.get("target_y", 0) / 600 * 90
            roll  = wc.get("target_x", 400) / 800 * 180 - 90
            yaw   = 0.0
            source = "WEBCAM"
            hand_src = wc
            hand_detected = True
        elif use_arduino:
            g = arduino_glove
            pitch, roll, yaw = g["pitch"], g["roll"], g["yaw"]
            base     = max(0, min(180, int(90 + yaw)))
            shoulder = max(0, min(180, int(90 + pitch)))
            elbow    = max(0, min(180, int(90 - pitch * 0.5)))
            servos = {"base": base, "shoulder": shoulder, "elbow": elbow,
                      "wrist": 90, "gripper": 0 if g["touch1"] else 90}
            source = "HARDWARE"
            hand_src = wc
            hand_detected = False
        else:
            # Demo sine-wave
            import math
            t = uptime
            pitch = 25 * math.sin(t * 0.7)
            roll  = 40 * math.cos(t * 0.5)
            yaw   = 70 * math.sin(t * 0.3)
            base     = max(0, min(180, int(90 + yaw / 2)))
            shoulder = max(0, min(180, int(90 + pitch)))
            elbow    = max(0, min(180, int(90 - pitch * 0.5)))
            # Gripper slowly opens/closes in DEMO so the hand visibly works
            # even before a camera is attached (~14 s cycle). Floor at 15 —
            # a fully-flat 0° fist reads as a plain block.
            gripper  = max(15, min(90, int(52 + 38 * math.sin(t * 0.45))))
            servos = {"base": base, "shoulder": shoulder, "elbow": elbow,
                      "wrist": 90, "gripper": gripper}
            source = "DEMO"
            hand_src = wc
            hand_detected = False

        # Send servo angles back to Arduino
        arduino.send_servos([
            servos["base"], servos["shoulder"],
            servos["elbow"], servos["wrist"], servos["gripper"]
        ])

        # Append a log occasionally
        if random.random() < 0.03:
            gesture = hand_src.get("gesture", "NONE") if hand_detected else "N/A"
            LOGS.append(f"[{source}] G={gesture} P={pitch:.1f} R={roll:.1f}")
            if len(LOGS) > 60: LOGS.pop(0)

        cpu_real, ram_real = _real_system_stats()
        payload = {
            "timestamp": datetime.now().strftime("%H:%M:%S"),
            "uptime":    f"{uh:02d}:{um:02d}:{us:02d}",
            "source":    source,
            "mpu6050":   {"pitch": round(pitch,2), "roll": round(roll,2), "yaw": round(yaw,2)},
            "servos":    servos,
            "ai":        AI_STATUS,
            "system": {
                "cpu":      cpu_real if cpu_real is not None else round(random.uniform(20, 55), 1),
                "ram":      ram_real if ram_real is not None else round(random.uniform(3.5, 6.5), 2),
                "ping":     random.randint(8, 38),
                "ai_state": "TRACKING" if source == "TABLET" else ("LIVE" if source in ("WEBCAM", "HARDWARE") else "DEMO"),
            },
            "hand": {
                "detected":   hand_detected,
                "gesture":    hand_src.get("gesture", "NONE"),
                "target_x":   hand_src.get("target_x", 400.0),
                "target_y":   hand_src.get("target_y", 300.0),
                "velocity":   hand_src.get("velocity", [0, 0]),
                "mode":       hand_src.get("mode", "COARSE"),
                "latency_ms": hand_src.get("latency_ms", 0.0),
                "fps":        round(hand_src.get("fps", 0.0), 1),
                "shoulder_deg": round(hand_src.get("shoulder_deg", 90.0), 1),
                "elbow_deg":    round(hand_src.get("elbow_deg", 90.0), 1),
            },
            "logs": LOGS[-14:],
        }

        await mgr.broadcast(json.dumps(payload))
        await asyncio.sleep(0.05)  # 20 Hz

@app.on_event("startup")
async def on_startup():
    arduino.start()
    webcam_bridge.start(camera_index=0)
    asyncio.create_task(telemetry_loop())
    log.info("GestoBot V2 backend started — http://localhost:8000")

@app.on_event("shutdown")
async def on_shutdown():
    arduino.stop()
    webcam_bridge.stop()

if __name__ == "__main__":
    import uvicorn
    # NOTE: run from the GestoBot root as `python -m main.api_server`,
    # or `uvicorn main.api_server:app --host 0.0.0.0 --port 8000`.
    uvicorn.run("main.api_server:app", host="0.0.0.0", port=8000, reload=False)

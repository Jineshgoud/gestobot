# GestoBot — AI-Powered Gesture-Controlled Robotic Arm Training Simulator

Anurag University mini project, Team 15. Two apps in one repo:

| App | Entry point | What it is |
|---|---|---|
| **Web dashboard (V2)** | `start.sh` / `start.bat`, or `uvicorn main.api_server:app` | FastAPI server + Three.js hacker dashboard at http://localhost:8000 — live telemetry over WebSocket, 3D arm render, kinematics + AI debug tabs, browser hand tracking from any phone/tablet camera |
| **Pygame desktop app** | `python -m GestoBot.main.app` (from the PARENT folder) | Webcam + Arduino + Groq voice/vision + Kimi brain + virtual arm in a desktop window — needs pygame, a webcam, and API keys in `.env` |

## Quick start (web dashboard)

```bash
pip install -r requirements.txt
uvicorn main.api_server:app --host 0.0.0.0 --port 8000
# open http://localhost:8000
```

Or just run `start.sh` (Linux/macOS) / `start.bat` (Windows) — it creates a
virtualenv, installs deps and starts the server.

No webcam or Arduino needed: without them the dashboard runs in DEMO mode
(sine-wave servo motion) and the tablet/phone camera can drive the arm from
the browser instead (tap **Enable Camera** in the AI Debug tab).

## API keys (desktop app only)

Copy `.env.example` to `.env` and fill in `GROQ_API_KEY` (Whisper + Llama
Scout vision) and `KIMI_API_KEY` (Kimi K2 decisions via OpenRouter). The web
dashboard runs without them.

## Layout

- `main/` — app entry points, config, state, FastAPI server
- `hand_tracking/` — MediaPipe hand tracking, gestures, controllers
- `hardware/` — Arduino serial bridge, webcam bridge
- `robotic_arm/`, `simulation/`, `record_playback/` — arm model, physics, recording
- `ai/`, `voice/`, `vision/` — Groq/Kimi clients, audio, IP camera
- `static/` — dashboard (index.html, app.js, tabs.js, camera.js, style.css, STL models)
- `*.task` — MediaPipe hand/pose landmarker models

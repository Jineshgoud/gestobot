#!/usr/bin/env bash
# GestoBot V2 — one-command web dashboard launcher (Linux/macOS).
# Usage: ./start.sh   (from the GestoBot folder)
# Then open http://localhost:8000 in a browser.
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  echo "Creating virtualenv..."
  python3 -m venv .venv
fi
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q -r requirements.txt
echo "Starting GestoBot V2 dashboard on http://0.0.0.0:8000 ..."
exec .venv/bin/python -m uvicorn main.api_server:app --host 0.0.0.0 --port 8000

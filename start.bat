@echo off
REM GestoBot V2 — one-command web dashboard launcher (Windows).
REM Usage: double-click start.bat (from the GestoBot folder)
REM Then open http://localhost:8000 in a browser.
cd /d "%~dp0"
if not exist .venv (
  echo Creating virtualenv...
  python -m venv .venv
)
.venv\Scripts\python -m pip install -q --upgrade pip
.venv\Scripts\python -m pip install -q -r requirements.txt
echo Starting GestoBot V2 dashboard on http://localhost:8000 ...
.venv\Scripts\python -m uvicorn main.api_server:app --host 0.0.0.0 --port 8000
pause

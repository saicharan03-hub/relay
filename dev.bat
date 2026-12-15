@echo off
rem Development mode: API with auto-reload on :8000 and the Vite dev server (hot reload) on :5173
cd /d "%~dp0"
if not exist backend\.venv python -m venv backend\.venv
backend\.venv\Scripts\python -m pip install -q -r backend\requirements.txt
start "Relay API" cmd /k "cd backend && .venv\Scripts\python -m uvicorn app.main:get_app --factory --reload --port 8000"
cd frontend
if not exist node_modules call npm install --no-audit --no-fund
start "" http://localhost:5173
call npm run dev

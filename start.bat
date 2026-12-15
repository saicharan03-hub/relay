@echo off
setlocal
title Relay
cd /d "%~dp0"
echo.
echo  ===  Relay  -  real-time job queue  ===
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo [!] Python was not found. Install Python 3.10 or newer from https://www.python.org/downloads/
  echo     and tick "Add python.exe to PATH" in the installer, then run this file again.
  pause & exit /b 1
)

if not exist backend\.venv (
  echo [1/3] Creating a virtual environment...
  python -m venv backend\.venv || (echo [!] Could not create the virtual environment & pause & exit /b 1)
)
echo [2/3] Installing backend dependencies (first run takes about a minute)...
backend\.venv\Scripts\python -m pip install -q --disable-pip-version-check -r backend\requirements.txt || (echo [!] pip install failed & pause & exit /b 1)

if not exist frontend\dist\index.html (
  where npm >nul 2>nul
  if errorlevel 1 (
    echo [!] The built frontend is missing and Node.js is not installed. Install Node 18+ from https://nodejs.org and run again.
    pause & exit /b 1
  )
  echo     Building the frontend...
  pushd frontend
  call npm install --no-audit --no-fund && call npm run build
  popd
)

echo [3/3] Starting Relay on http://localhost:8000  (press Ctrl+C to stop)
start "" http://localhost:8000
cd backend
.venv\Scripts\python run.py

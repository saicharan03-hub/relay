@echo off
cd /d "%~dp0backend"
if not exist .venv python -m venv .venv
.venv\Scripts\python -m pip install -q -r requirements-dev.txt
.venv\Scripts\python -m pytest
pause

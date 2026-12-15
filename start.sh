#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
[ -d backend/.venv ] || python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -q --disable-pip-version-check -r backend/requirements.txt
if [ ! -f frontend/dist/index.html ]; then (cd frontend && npm install --no-audit --no-fund && npm run build); fi
echo "Relay -> http://localhost:8000"
cd backend && exec .venv/bin/python run.py

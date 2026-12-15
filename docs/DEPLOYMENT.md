# Deployment and configuration

## 1. Windows (this machine)
1. Install Python 3.10+ (check *Add to PATH*).
2. Double-click `start.bat`. It: creates `backend\.venv` → installs `requirements.txt` → starts `python run.py` on <http://localhost:8000> and opens the browser.
3. Stop with `Ctrl+C` in the console window.

The frontend is **pre-built** in `frontend\dist`. If you change the UI: install Node 18+, run `cd frontend && npm install && npm run build` (or use `dev.bat` for hot reload).

Data lives in `backend\relay.db` (SQLite). Delete it (and `-wal`/`-shm`) to reset everything. `backend\.relay-secret` holds the generated JWT secret.

## 2. Docker
```bash
export RELAY_SECRET_KEY="$(python -c 'import secrets;print(secrets.token_urlsafe(48))')"
docker compose up --build        # http://localhost:8000
```
Data persists in the `relay-data` volume. The container runs as a non-root user and has a health check on `/api/health`.

## 3. Scaled: PostgreSQL + separate workers
```bash
export RELAY_SECRET_KEY="$(python -c 'import secrets;print(secrets.token_urlsafe(48))')"
docker compose -f docker-compose.scale.yml up --build                     # API + db + 3 worker containers
docker compose -f docker-compose.scale.yml up --build --scale worker=6    # more workers
```
One API process serves HTTP and WebSockets (`RELAY_START_WORKERS=0`); worker containers run `python -m app.worker` (4 jobs each). They share one queue through `FOR UPDATE SKIP LOCKED`, and job events travel back to the browser through `LISTEN/NOTIFY`. Without Docker, point several terminals at the same `RELAY_DATABASE_URL=postgresql+psycopg://user:pass@host/db` and start `python run.py` (with `RELAY_START_WORKERS=0`) plus one or more `python -m app.worker`.

Note: this stack was tested with a real PostgreSQL 16 and several processes, but the compose file itself has not been run in the authoring environment (no Docker there); check it with `docker compose config` first.

Load test: `python backend/scripts/loadtest.py --help` (see the README for usage and results).

## 4. Configuration reference (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `RELAY_SECRET_KEY` | generated + saved to `.relay-secret` | JWT signing secret. **Set it in production.** |
| `RELAY_DATABASE_URL` | `sqlite:///./relay.db` | SQLite, or PostgreSQL as `postgresql+psycopg://user:pass@host:5432/db` (driver included in `requirements.txt`). |
| `RELAY_START_WORKERS` | 1 | `0` = API only (no workers, no scheduler); use with separate `app.worker` processes. |
| `RELAY_SCHEDULER_INTERVAL` | 1 | Seconds between checks for due schedules. |
| `RELAY_POLL_INTERVAL` | 0.5 | Fallback poll for idle workers (they are also woken instantly). |
| `RELAY_WORKERS` | 4 | Concurrent jobs |
| `RELAY_JOB_TIMEOUT` | 30 | Seconds before one attempt is failed |
| `RELAY_HEARTBEAT_INTERVAL` | 2 | Seconds between heartbeats |
| `RELAY_VISIBILITY_TIMEOUT` | 15 | No heartbeat for this long ⇒ worker presumed dead |
| `RELAY_BACKOFF_BASE` / `RELAY_BACKOFF_CAP` | 1 / 30 | Retry delay parameters (seconds) |
| `RELAY_RATE_CAPACITY` / `RELAY_RATE_REFILL` | 40 / 10 | Token bucket size and refill per second |
| `RELAY_TOKEN_TTL_MINUTES` | 720 | Login token lifetime |
| `RELAY_CORS` | localhost:5173 | Comma-separated allowed origins (dev UI) |
| `RELAY_STATIC_DIR` | `../frontend/dist` | Where the built UI is |
| `HOST` / `PORT` | 127.0.0.1 / 8000 | Bind address for `run.py` (Docker sets `HOST=0.0.0.0`) |

## 5. Production checklist
- Set `RELAY_SECRET_KEY`; serve behind HTTPS (a reverse proxy such as Caddy/nginx); make sure it forwards WebSocket upgrades.
- Use PostgreSQL (section 3) as soon as you need more than one process or heavy write load. Keep the worker count times connections per process below the database's `max_connections`.
- Cron schedules are evaluated in **UTC**.
- Back up the database file/volume.
- Put the app behind a network egress policy if you keep the `http_check` job type exposed (defence in depth for SSRF).
- Monitor `/api/health` and the queue-depth KPI.

## 6. Troubleshooting
| Symptom | Fix |
|---|---|
| `python` not recognised | Reinstall Python and tick *Add to PATH*, or open a new terminal. |
| Port 8000 in use | `set PORT=8001` before `start.bat` (or close the other program). |
| Dashboard shows "Reconnecting" | The server stopped; restart it. The UI reconnects by itself. |
| Everything logged out after restart | You set a new `RELAY_SECRET_KEY` each time; set one fixed value, or leave it unset. |
| Jobs stay queued with the scaled stack | No worker is running or none can reach the database; check `docker compose logs worker`. |
| Dashboard does not update when workers are separate | Both API and workers must use the same `RELAY_DATABASE_URL`; `NOTIFY` only reaches processes on the same database. |
| "database is locked" | Only one writer at a time in SQLite; avoid opening the DB in another tool while heavy jobs run. |

<div align="center">

# Relay

**A job queue with a live control room.**
Priorities, retries with backoff, chained jobs, cron schedules, crash recovery, and workers that scale from one SQLite file to many processes on PostgreSQL.

`React 18` · `TypeScript` · `FastAPI` · `SQLAlchemy 2` · `PostgreSQL` · `SQLite` · `WebSockets` · `Docker` · `pytest`

![Relay overview](docs/img/dashboard.png)

</div>

---

## What is it?

Most real applications must do work *outside* the web request: send emails, resize images, call slow APIs, run reports.
You put that work on a **queue**, and **workers** take it from there. Relay is a complete version of that idea, built from first principles (no Celery, no Redis) with a control room on top.

On the **Overview** page the whole system is one picture: jobs fly as batons between *Submitted, Queued, Running, Succeeded*, with *Waiting*, *Retrying* and *Dead-letter* branching off. Below it, every worker has a lane.

You can:

- **Submit jobs** (six built-in types, or add your own in about 10 lines) with a priority, a delay and a retry budget
- **Chain jobs**: "run this after those two succeed". If an upstream job dies, everything waiting on it is cancelled for you
- **Schedule jobs**: every N seconds or on a cron timetable, fired exactly once even with several processes running
- **Watch it live**: state changes arrive over WebSockets the instant they happen
- **Break things on purpose**: the *Flaky task* fails randomly so you can watch retries, backoff and the dead-letter queue
- **Scale out**: switch to PostgreSQL, start the API without workers and run as many worker processes as you like

| | |
|---|---|
| ![Job detail](docs/img/job-detail.png) | ![Chain](docs/img/new-job-chain.png) |
| ![Schedules](docs/img/schedules.png) | ![Mobile](docs/img/mobile.png) |

## Why it is a good portfolio project

| Area | What it shows |
|---|---|
| Backend and data | an atomic claim (`UPDATE … RETURNING`, `FOR UPDATE SKIP LOCKED`), a state machine, transactions, keyset pagination, indexes chosen for the queries |
| Distributed systems | at-least-once delivery, heartbeats, a reaper, fencing, idempotency keys, exactly-once schedule firing (compare-and-swap), `LISTEN/NOTIFY` between processes, a race found and fixed in job chains |
| Algorithms | a cron parser and next-run solver written from scratch, a DAG of dependent jobs, token bucket, full-jitter backoff, percentile calculation |
| Real time | WebSocket fan-out with bounded queues, automatic reconnect with jitter, reload-on-reconnect |
| Frontend | a typed React app with a small store, a hash router, a design system in CSS variables, purposeful animation that respects reduced motion, a responsive layout |
| Quality | 68 tests (the whole suite also runs on PostgreSQL, plus multi-process tests), CI on Python 3.10 to 3.12, a load-test script |
| Security | scrypt, JWT, tenant isolation with uniform 404s, an SSRF guard, security headers |
| DevOps | multi-stage Docker build, a scale-out compose file, GitHub Actions with a PostgreSQL service |

## Quick start

### Windows
1. Install **Python 3.10 or newer** (tick *Add python.exe to PATH*).
2. Double-click **`start.bat`**. It creates a virtual environment, installs dependencies and opens <http://localhost:8000>.
3. Click **Try it with a guest account**, then **Run a demo**.

The built frontend is included, so Node.js is not needed to run it.

### macOS / Linux
```bash
./start.sh
```

### Docker
```bash
export RELAY_SECRET_KEY="$(python -c 'import secrets;print(secrets.token_urlsafe(48))')"
docker compose up --build                                  # one container, SQLite
docker compose -f docker-compose.scale.yml up --build      # PostgreSQL + API + 3 worker containers
```

### Development mode (hot reload)
`dev.bat` (Windows) starts the API on :8000 and the Vite dev server on :5173.

### Run the tests
```bash
cd backend
pip install -r requirements-dev.txt
pytest                                                     # 65 pass on SQLite, 3 PostgreSQL-only tests are skipped
RELAY_TEST_PG_URL=postgresql+psycopg://user:pw@localhost/relay pytest     # all 68, on PostgreSQL
```

### Load test
```bash
cd backend
python scripts/loadtest.py --jobs 2000 --workers 8
python scripts/loadtest.py --db postgresql+psycopg://user:pw@localhost/relay --worker-processes 2 --workers 4
```
It starts a real server (and worker processes), sends the jobs over HTTP and prints requests per second, latency percentiles and end-to-end throughput.

Measured while building this, on a shared **2-vCPU sandbox** where the load generator, API, workers and PostgreSQL all compete for the same two cores (2,000 no-op jobs, 32 parallel clients). Treat these as a floor and run it on your own machine:

| Setup | Enqueue (requests/s) | End-to-end (jobs/s) | Queue wait p50 / p95 |
|---|---|---|---|
| SQLite, 1 process, 8 workers | 169 | 103 | 8.0 s / 8.4 s |
| PostgreSQL, 1 process, 8 workers | 137 | 64 | 13.2 s / 16.2 s |
| PostgreSQL, API + 2 worker processes (4 workers each) | 132 | 122 | 1.2 s / 1.6 s |

The interesting result is the last row: with the API and the workers sharing one Python process, they fight over the interpreter lock, so moving the workers into their own processes **almost doubled throughput on PostgreSQL (64 to 122 jobs/s)** and cut the p95 wait from 16 s to 1.6 s. (The queue-wait figures are dominated by the backlog, since all jobs are submitted at once.)

## Architecture in one picture

```
Browser (React) ──HTTP──▶ FastAPI ──▶ SQLAlchemy ──▶ SQLite  or  PostgreSQL
       ▲                     │                              ▲
       └──── WebSocket ◀─── Hub ◀── worker pool ───────────┘   claim · run · heartbeat · retry · reap
                              ▲        scheduler  ──▶ turns due schedules into jobs (once)
                              └──── LISTEN/NOTIFY (PostgreSQL) ◀── other worker processes
```

The **database is the queue**: state lives in one durable place, so a crash never loses work and any part can restart on its own. Details in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Documentation

| Document | What you will find |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, data flow, state machine, schema, concurrency model, chains, schedules, multi-process design, trade-offs |
| [docs/FEATURES.md](docs/FEATURES.md) | Every feature: what you see, how it works, why it is valuable, where the code is |
| [docs/CONCEPTS.md](docs/CONCEPTS.md) | Every computer-science concept used, explained from zero with Relay examples |
| [docs/CODE_WALKTHROUGH.md](docs/CODE_WALKTHROUGH.md) | File-by-file tour of the backend and the frontend |
| [docs/API.md](docs/API.md) | REST and WebSocket reference with examples |
| [docs/INTERVIEW_GUIDE.md](docs/INTERVIEW_GUIDE.md) | Pitch, resume bullets, demo script, and likely interview questions with answers |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Local, Docker, PostgreSQL and multi-process setup, configuration reference, production checklist |

## Project structure

```
relay/
├── backend/
│   ├── app/
│   │   ├── main.py          app factory, WebSocket endpoint, static file serving
│   │   ├── engine.py        worker pool: claim, execute, retry, reap, scheduler loop
│   │   ├── workflow.py      job chains: promote or cancel dependents inside one transaction
│   │   ├── scheduler.py     recurring jobs: compare-and-swap firing, misfire + overlap policy
│   │   ├── cron.py          cron parser and next-run solver
│   │   ├── bridge.py        PostgreSQL LISTEN/NOTIFY between processes
│   │   ├── worker.py        worker-only process entry point
│   │   ├── handlers.py      job types (registry, validation, SSRF guard)
│   │   ├── models.py        users, jobs, job_deps, schedules, job_events
│   │   ├── routers/         auth.py, jobs.py, schedules.py
│   │   └── ...              config, db, deps, hub, metrics, ratelimit, security, schemas, events, seed
│   ├── scripts/loadtest.py
│   └── tests/               68 tests
├── frontend/src/
│   ├── app/                 App, Shell (sidebar, routes)
│   ├── state/               RelayProvider (store), useLive (WebSocket)
│   ├── features/            auth, overview, jobs, schedules
│   ├── ui/                  Modal, Switch, StatusBadge, CountUp, icons, form fields
│   ├── lib/                 api client, types, formatting, router
│   └── styles/              design tokens and component styles
├── docs/
├── Dockerfile · docker-compose.yml · docker-compose.scale.yml · .github/workflows/ci.yml
└── start.bat · start.sh · dev.bat · test.bat
```

## Tech choices (and why)

- **FastAPI + pydantic**: typed request validation and automatic OpenAPI docs at `/docs`.
- **SQLAlchemy 2**: one codebase for SQLite and PostgreSQL; the claim query has a branch for each (`UPDATE … RETURNING` vs `FOR UPDATE SKIP LOCKED`).
- **SQLite (WAL) by default**: zero setup and real SQL. **PostgreSQL** when you want several processes.
- **asyncio worker pool with threads for blocking work**: the event loop never blocks.
- **React + TypeScript + Vite**: a 190 KB production bundle with self-hosted fonts and no chart library (the charts are plain SVG and CSS).
- **No message broker**: a deliberate choice that keeps every guarantee visible in a few hundred lines. The trade-off is discussed in the architecture document.

## Resume-ready summary

> **Relay** - job queue and real-time monitoring platform (React, TypeScript, FastAPI, SQLAlchemy, PostgreSQL, WebSockets)
> - Built a database-backed queue with priorities, retries with full-jitter backoff, a dead-letter queue, heartbeat-based crash recovery and idempotent submission; the atomic claim uses `UPDATE … RETURNING` on SQLite and `FOR UPDATE SKIP LOCKED` on PostgreSQL.
> - Added job chains (a dependency graph with automatic cancellation of downstream jobs) and recurring schedules with a cron parser written from scratch, fired exactly once across processes using compare-and-swap.
> - Separated API and worker processes on PostgreSQL, using `LISTEN/NOTIFY` to carry job events to WebSocket clients; moving workers out of the API process raised throughput from 64 to 122 jobs/s in a load test (2 vCPUs).
> - Built a live React dashboard (animated flow diagram, worker lanes, throughput chart) with automatic WebSocket reconnection.
> - Wrote 68 automated tests that also run on PostgreSQL (including multi-process tests), and set up GitHub Actions CI with a PostgreSQL service and a multi-stage Docker build.

## Roadmap ideas

Priority aging · per-job-type concurrency limits · a Prometheus `/metrics` endpoint · OpenTelemetry traces · database migrations with Alembic · passing an upstream job's result to the job that follows it.

## License

MIT

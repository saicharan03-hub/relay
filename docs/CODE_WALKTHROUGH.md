# Code walkthrough: every file, every important function

Read in this order for the fastest understanding: `models.py` → `handlers.py` → `engine.py` → `workflow.py` → `scheduler.py` → `routers/jobs.py` → `main.py` → the frontend (`state/RelayProvider.tsx` first).

## Backend (`backend/`)

### Entry points
| File | Purpose |
|---|---|
| `run.py` | `python run.py` starts uvicorn with the app factory on `HOST:PORT`. |
| `app/main.py` | `create_app(settings)`: builds the engine and session factory, creates tables, wires the `Hub`, `WorkerPool`, `RateLimiter`, CORS, timing/security-headers middleware, routers, `/api/health`, the `/ws` WebSocket and static-file serving. `get_app()` is the factory uvicorn calls. The **lifespan** context starts the worker pool on startup and stops it (and disposes the engine) on shutdown. |
| `app/worker.py` | `python -m app.worker`: a worker-only process (pool + scheduler + bridge, no HTTP). PostgreSQL only. |
| `app/seed.py` | Optional: `python -m app.seed` creates `demo@relay.dev`. |

### Configuration and infrastructure
| File | What is inside |
|---|---|
| `app/config.py` | `Settings` frozen dataclass with defaults. `from_env()` reads `RELAY_*` variables. `_persistent_secret()` creates `.relay-secret` once so tokens survive restarts. |
| `app/bridge.py` | `PgBridge`: a listener thread (`LISTEN relay_events`, `relay_wake`) and a sender thread fed by a queue (`pg_notify`, batched). Messages carry only ids plus the sender's instance id so a process ignores its own echoes. `make_bridge()` returns `None` on SQLite. |
| `app/db.py` | `create_schema()` (advisory lock on PostgreSQL), `Base` (declarative base), `utcnow()` (naive UTC convention), `iso()` (adds `Z`), `make_engine()` (SQLite connection args, WAL + foreign-keys pragmas via a `connect` event), `make_session_factory()` (`expire_on_commit=False`). |
| `app/deps.py` | FastAPI dependencies: `get_db` (one session per request), `current_user` (parses `Bearer`, decodes JWT, loads user), `rate_limited` (wraps `current_user` and spends a token; raises 429). |
| `app/schemas.py` | Request models: `Credentials`, `JobCreate` (priority 1–10, attempts 1–8, delay 0–3600, `depends_on` up to 10), `BurstRequest`, `ScheduleCreate` (exactly one of `interval_seconds` ≥ 5 or `cron`), `ScheduleUpdate`. |

### Domain
| File | What is inside |
|---|---|
| `app/models.py` | `User`, `Job`, `JobEvent`, `JobDep` (chain edges), `Schedule`. Constants `STATUSES` (now including `waiting`), `CLAIMABLE`, `FINAL`. The `Job` table declares the unique idempotency constraint and indexes. `Job.to_dict()` is the single serialisation used by REST **and** WebSocket, so both always agree. |
| `app/workflow.py` | Chains. `on_finished(db, job)`: promote dependents whose parents all succeeded, or cancel the downstream tree (locks dependent rows first). `initial_state()` decides `queued` vs `waiting` (and locks upstream rows). `recheck()` closes the check-then-act race after the insert. |
| `app/cron.py` | `parse`, `next_after` (field-jumping solver), `validate`, `CronError`. |
| `app/scheduler.py` | `fire_due()`: compare-and-swap on `next_run_at`, overlap check, job creation with a per-slot idempotency key. `compute_next`, `spawn_job` (also used by *Run now*). |
| `app/events.py` | `record(db, job, kind, message)`: appends a `JobEvent` (the timeline). |
| `app/handlers.py` | `JobContext` (stop flag, `check()`, interruptible `sleep()`), `JobCancelled`, `HandlerSpec`, the `REGISTRY` and the `@job_type` decorator, six handlers, `validate_payload()`, `catalog()` and `assert_public_url()` (SSRF guard). |

### The engine (`app/engine.py`), the heart of the project
| Member | What it does |
|---|---|
| `backoff_delay(attempt, base, cap, rng)` | Full-jitter exponential backoff. `rng` is injectable for tests. |
| `WorkerPool.start()` | Binds the loop, runs instant crash recovery on SQLite only, spawns N worker tasks (ids like `a1b2c3-w1`), the reaper and the scheduler. |
| `WorkerPool.stop()` | Cancels tasks and waits for them (graceful shutdown). |
| `wake()` / `wake_local()` | Thread-safe `asyncio.Event.set()`, called after every enqueue so idle workers start immediately; `wake()` also sends a `NOTIFY` so other processes wake. |
| `publish()` / `publish_remote()` | Push a job to this process's WebSocket clients and notify other processes / read a job another process changed and push it. |
| `claim(worker_id)` | SQLite: the atomic `UPDATE … WHERE id = (SELECT … ORDER BY priority DESC …) RETURNING id`. PostgreSQL: `SELECT … FOR UPDATE SKIP LOCKED` then update. Either way bumps `attempts`, stamps `started_at`/`heartbeat_at`/`worker`; records a `started` event. |
| `_worker(worker_id)` | Infinite loop: claim → (no job? wait for wake or poll interval) → execute. Catches all exceptions so one bug cannot kill a worker; re-raises `CancelledError` so shutdown works. |
| `_execute(job, worker_id)` | Publishes "running", starts the heartbeat task, validates payload, runs the handler via `asyncio.to_thread` inside `asyncio.wait_for(timeout)`, maps outcome to `ok` / `err` / `cancelled`, then calls `finish()` in a thread and publishes the result. |
| `_heartbeat(job_id, ctx)` / `_beat()` | Every `heartbeat_interval`: refresh `heartbeat_at`, read `cancel_requested`; if set, `ctx.stop()`. |
| `finish(...)` | The **state machine**. First the **fencing** check; then `cancelled` / `succeeded` / (`retrying` or `dead` via `_fail`). Writes events, then `on_finished` promotes or cancels chained jobs in the same transaction and the changed jobs are published. |
| `_scheduler()` | Every second: `fire_due`, publish the new jobs, wake workers. |
| `_fail(db, job, now)` | Decides retry vs dead-letter, computes backoff, sets `run_at`. |
| `reap(everything)` / `_reaper()` | Finds `running` jobs with stale heartbeats (`SKIP LOCKED` on PostgreSQL) and fails them through `_fail`, adding a `reaped` event; a job that dies this way also cancels its downstream chain. |
| `stats()` | Busy count, processed count, uptime, for the dashboard. |

### API layer
| File | Endpoints / functions |
|---|---|
| `app/routers/auth.py` | `register`, `login`, `me`. Emails are lower-cased; login gives one generic error. |
| `app/routers/jobs.py` | `_own_job` (ownership + uniform 404), `_enqueue` (validate, dependency checks, insert, `recheck`, event, idempotency via `IntegrityError`, publish, wake), `create_job`, `burst`, `pipeline` (the 4-job diamond demo), `list_jobs` (+ `_cursor_encode/_decode`, keyset filter), `get_job`, `cancel_job` (also cancels waiting dependents), `retry_job` (refuses while an upstream job is dead), `clear_finished`, `get_metrics`, `job_types`. |
| `app/routers/schedules.py` | `preview` (next run times of a cron expression), list, create (validates type, payload, cron; max 20 per user), `update_schedule` (pause/resume restarts from now), delete, `run_now`. |
| `app/metrics.py` | `percentile()` (linear interpolation), `compute()` (status counts by `GROUP BY`, per-minute buckets with zero-fill, success rate, latency percentiles, throughput). |
| `app/security.py` | `hash_password` / `verify_password` (scrypt, salted, `hmac.compare_digest`), `create_token` / `decode_token` (PyJWT HS256 with `iat`/`exp`). |
| `app/ratelimit.py` | `RateLimiter.take(key)` returns `(allowed, wait_seconds)`; lazy refill; thread-safe with a lock; injectable clock. |
| `app/hub.py` | `Hub`: `subscribe/unsubscribe/publish`; `publish` is thread-safe via `call_soon_threadsafe`; bounded queues drop on overflow. |

### Tests (`backend/tests/`, 68 tests)
| File | Covers |
|---|---|
| `conftest.py` | `make_settings()` (fast timings, temp DB, or PostgreSQL when `RELAY_TEST_PG_URL` is set), `client`, `auth` fixtures, `wait_for()` poll helper. |
| `test_auth.py` | register/login/me, duplicates, bad password, protected routes, validation, hashing, tenant isolation. |
| `test_jobs.py` | success + timeline, validation, idempotency, retry→dead, manual retry, cancel, priority ordering, pagination/filter/search, rate limit, metrics, clear, crash recovery, fencing. |
| `test_chains.py` | waiting then promoted, diamond waits for both parents, failed upstream cancels the chain, cancelling a waiting job, unknown/foreign/dead dependencies, retry rules, the pipeline demo. |
| `test_cron.py` | next-run solver (steps, ranges, weekends, leap day, either-or day rule) and 10 invalid expressions. |
| `test_schedules.py` | validation, firing and advancing, disabled and not-due, 6 racing threads fire once, missed runs skipped, overlap policy, cron preview, run now, limits, the loop inside the app. |
| `test_postgres.py` | (needs PostgreSQL) `SKIP LOCKED` under 12 threads, two worker pools sharing a queue exactly once, `NOTIFY` reaching a WebSocket. |
| `test_units.py` | backoff, percentile, token bucket, SSRF guard (parametrised). |
| `test_realtime.py` | WebSocket stream, bad token, health + headers, demo burst. |

## Frontend (`frontend/src/`)

Layers, from the bottom: `lib/` (pure helpers) → `state/` (the store) → `ui/` (generic pieces) → `features/` (screens) → `app/` (shell and routes). A feature may import from layers below it, never from another feature.

| File | Role |
|---|---|
| `main.tsx` | Imports the bundled fonts and the style files, mounts `<App/>` in `StrictMode`. |
| `app/App.tsx` | Session bootstrap (token → `/me`), then `RelayProvider` around the routes, the job drawer, the new-job modal and the toasts. |
| `app/Shell.tsx` | Sidebar: logo, navigation with a sliding highlight, live-connection status, database name, user and sign-out; bottom tab bar on phones. |
| `lib/api.ts` | Typed `fetch` wrapper: bearer token, `ApiError` (with `retryAfter`), readable validation errors. One typed function per endpoint. |
| `lib/types.ts` | The API contract (`Job`, `Metrics`, `Schedule`, `Status`, `Transition`). |
| `lib/format.ts`, `lib/status.ts`, `lib/useNow.ts`, `lib/router.ts` | Formatting (`ago`, `until`, `ms`, `every`), status labels, a ticking clock, a 15-line hash router. |
| `state/useLive.ts` | WebSocket lifecycle with reconnection (backoff + jitter), keep-alive ping, handler-in-a-ref. |
| `state/RelayProvider.tsx` | The store. Loads job types, metrics, jobs, running jobs, recent jobs and schedules; merges live events by id; detects **transitions** (a job's previous status vs the new one) and sends them to listeners (the relay line) and to the activity feed; throttles metrics refreshes; reloads everything on each reconnect; exposes actions (`cancel`, `retry`, `burst`, `pipeline`, `createJob`). |
| `features/auth/AuthScreen.tsx` | Landing page with a decorative baton on a track, sign-in/register forms, guest login. |
| `features/overview/Overview.tsx` | Page header, demo menu, and the sections below. |
| `features/overview/RelayLine.tsx` | The hero. Seven stages on an 8-column grid, curved edges drawn as SVG paths that animate in once, positions measured with `ResizeObserver`, batons animated with the Web Animations API when a transition arrives. |
| `features/overview/Lanes.tsx` | One lane per worker; a running job gets a moving bar (determinate for *Sleep*); elapsed time ticks. |
| `features/overview/Stats.tsx`, `Throughput.tsx`, `Activity.tsx` | Key numbers strip, the per-minute bar chart (HTML + CSS), the live transition feed. |
| `features/jobs/JobsPage.tsx` | Status tabs with counts, debounced search, type filter, table with row flash on change, load more. |
| `features/jobs/JobDrawer.tsx` | Side panel: facts, "Waits for" chips, error, payload, result, timeline; refetches when its job changes. |
| `features/jobs/NewJobModal.tsx` | Type picker, dynamic fields, priority/attempts/delay, "Run after" checklist (chains), inline errors. |
| `features/schedules/SchedulesPage.tsx`, `NewScheduleModal.tsx` | Schedule list with live countdowns, pause switch, run now, delete; the creation dialog with interval or cron (presets and a debounced live preview from the API). |
| `ui/Modal.tsx` | One component for centred dialogs and the drawer: Escape, outside click, focus moves in and returns. |
| `ui/CountUp.tsx`, `Switch.tsx`, `StatusBadge.tsx`, `Toasts.tsx`, `Icon.tsx`, `Logo.tsx`, `JobFields.tsx` | Animated counter, switch, status badge, toasts, inline icon set, logo, and the job-type picker + dynamic payload fields shared by *New job* and *New schedule*. |
| `styles/tokens.css` | Design tokens: colours, state colours, radii, shadows, easing, fonts. |
| `styles/base.css`, `ui.css`, `shell.css`, `overview.css`, `pages.css` | Reset and keyframes, controls and dialogs, layout and sign-in, the overview, the jobs and schedules pages. Reduced-motion rules are in `base.css`. |
| `vite.config.ts` | Dev proxy for `/api` and `/ws` to the API. |

## Data flow for one click on "Queue job"

```
NewJobModal.submit → api.create (POST /api/jobs, Idempotency-Key)
  → rate_limited dep → _enqueue (validate, dependency check, INSERT, recheck, event) → pool.publish + pool.wake
  → WorkerPool._worker wakes → claim() (atomic UPDATE) → _execute → handler in thread
  → finish() → pool.publish(job)
  → Hub → /ws → useLive.onmessage → RelayProvider.onJob → table row, lanes, activity feed,
    a baton on the relay line (transition), toast if dead, throttled metrics refresh
  (and if the worker is another process: NOTIFY → API process → read row → Hub, same path)
```

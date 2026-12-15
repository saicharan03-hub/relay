# Architecture

This document explains **how Relay works inside**, in the order you would draw it on a whiteboard.

## 1. The big picture

```mermaid
flowchart TB
    subgraph Browser
      UI[React app]
    end
    subgraph "One Python process (uvicorn)"
      direction TB
      R[REST routers<br/>auth · jobs · metrics]
      WS[/WebSocket /ws/]
      HUB[Hub<br/>per-user pub/sub]
      POOL[WorkerPool<br/>N asyncio workers]
      RP[Reaper task]
      H[Handlers<br/>run in threads]
      DB[(SQLite · WAL<br/>users · jobs · job_events)]
    end
    UI -- "HTTPS JSON + Bearer JWT" --> R
    UI <-- "job events" --> WS
    WS --- HUB
    R -- "INSERT job + wake()" --> DB
    R -- publish --> HUB
    POOL -- "atomic claim" --> DB
    POOL --> H
    POOL -- "finish / retry / dead" --> DB
    POOL -- publish --> HUB
    RP -- "stale heartbeats" --> DB
```

**Single process, three kinds of work**

1. *Request handlers* (FastAPI runs the `def` endpoints in a thread pool) create and query jobs.
2. *Workers* (asyncio tasks) claim jobs from the database and run them.
3. *Background tasks*: the reaper, and per-job heartbeats.

The **database is the queue**. That is the most important design decision: state lives in one durable place, so a crash never loses work, and any component can be restarted independently.

## 2. The job life cycle (state machine)

```mermaid
stateDiagram-v2
    [*] --> queued: POST /api/jobs
    [*] --> waiting: POST /api/jobs with depends_on
    waiting --> queued: every dependency succeeded
    waiting --> cancelled: cancelled, or an upstream job ended dead or cancelled
    queued --> running: worker claims
    retrying --> running: backoff elapsed, worker claims
    running --> succeeded: handler returned
    running --> retrying: handler failed, attempts left
    running --> dead: handler failed, attempts exhausted
    running --> retrying: worker died (reaper), attempts left
    running --> cancelled: cancel requested
    queued --> cancelled: cancel
    retrying --> cancelled: cancel
    dead --> queued: manual retry
    cancelled --> queued: manual retry
    succeeded --> [*]
```

| State | Meaning |
|---|---|
| `waiting` | Part of a chain: held until every job in `depends_on` has `succeeded`. Never claimed by a worker. |
| `queued` | Waiting for a worker (or for its `run_at` delay). |
| `running` | A worker holds it and is sending heartbeats. |
| `retrying` | Failed, waiting for its backoff time (`run_at` is in the future). Claimable once `run_at` passes. |
| `succeeded` | Finished; `result` and `duration_ms` are stored. |
| `dead` | Failed `max_attempts` times. This is the **dead-letter queue**: kept for inspection and manual retry. |
| `cancelled` | Stopped by the user. |

Every transition appends a row to `job_events`, which is the timeline you see in the UI.

## 3. How a job travels (step by step)

1. **Submit.** `POST /api/jobs` passes authentication, the rate limiter, and payload validation (a pydantic model per job type). The row is inserted with `status='queued'`. If an `Idempotency-Key` was sent and the same key already exists for this user, the unique constraint fires and the *existing* job is returned instead of creating a duplicate.
2. **Wake.** The API publishes a `job` event to the user's WebSocket subscribers and calls `pool.wake()` which sets an `asyncio.Event` (thread-safely) so idle workers do not wait for the next poll.
3. **Claim.** A worker runs one SQL statement:

   ```sql
   UPDATE jobs SET status='running', attempts=attempts+1, started_at=:now, heartbeat_at=:now, worker=:w
   WHERE id = (SELECT id FROM jobs
               WHERE status IN ('queued','retrying') AND run_at <= :now
               ORDER BY priority DESC, run_at ASC, created_at ASC LIMIT 1)
     AND status IN ('queued','retrying')
   RETURNING id;
   ```

   Selecting and updating happen in **one atomic statement**, so two workers can never claim the same job. The composite index `ix_jobs_claim (status, run_at, priority)` serves this query.
4. **Execute.** The worker validates the payload again, then runs the handler in a thread (`asyncio.to_thread`) under `asyncio.wait_for(timeout)`. Alongside it runs a **heartbeat task** that updates `heartbeat_at` every 2 s and reads the `cancel_requested` flag.
5. **Finish.** `finish()` loads the job and applies the state machine:
   - handler returned → `succeeded`
   - handler raised → `retrying` with `run_at = now + jittered backoff`, or `dead` if attempts are exhausted
   - cancelled → `cancelled`
6. **Notify.** The new state is published through the Hub to the browser, which updates the row, the KPIs (debounced) and shows a toast for dead-lettered jobs.

## 4. Reliability design

| Failure | What happens | Mechanism |
|---|---|---|
| Handler raises an exception | Retried with backoff, then dead-lettered | `_fail()` + `backoff_delay()` |
| Handler hangs | Attempt times out after `job_timeout`, counted as a failure | `asyncio.wait_for` + cooperative stop flag |
| The whole server crashes mid-job | On next boot every `running` job is returned to the queue | `reap(everything=True)` in `WorkerPool.start()` |
| One worker dies but the server lives | After `visibility_timeout` without a heartbeat the job is reclaimed | reaper loop |
| A "zombie" worker finishes after its job was reclaimed | Its result is **ignored** | fencing check in `finish()` (status, worker id, attempt number must all match) |
| Duplicate submission (client retry, double click) | Same job returned, not duplicated | idempotency key + unique constraint |
| Burst of failures retrying together | Retries are spread randomly | full-jitter backoff |
| Client floods the API | `429` with `Retry-After` | token bucket |
| Slow WebSocket client | Events are dropped for that client only | bounded queue in `Hub` |

**Delivery guarantee: at-least-once.** A job is only marked finished *after* the handler returns, so after a crash it may run a second time. Handlers should be idempotent. (Exactly-once is not achievable in general; see `CONCEPTS.md`.)

## 5. Data model

```mermaid
erDiagram
    users ||--o{ jobs : owns
    users ||--o{ schedules : owns
    jobs ||--o{ job_events : has
    jobs ||--o{ job_deps : "waits for"
    schedules ||--o{ jobs : fires
    users { string id PK  string email UK  string password_hash  datetime created_at }
    jobs { string id PK  string user_id FK  string type  json payload  int priority  string status  int attempts  int max_attempts  datetime run_at  datetime created_at  datetime started_at  datetime finished_at  datetime heartbeat_at  float duration_ms  json result  text error  string idempotency_key  bool cancel_requested  string worker  string schedule_id FK }
    job_deps { string job_id PK  string depends_on_id PK }
    schedules { string id PK  string user_id FK  string name  string type  json payload  string kind  int interval_seconds  string cron  bool enabled  bool allow_overlap  datetime next_run_at  datetime last_run_at  int run_count  int skipped_count }
    job_events { int id PK  string job_id FK  datetime at  string kind  text message }
```

Indexes and constraints (and why):

- `UNIQUE (user_id, idempotency_key)`: makes idempotent submission race-free.
- `INDEX (status, run_at, priority)`: the claim query touches only runnable rows.
- `INDEX (user_id, created_at, id)`: the keyset-paginated job list.
- `PRIMARY KEY (job_id, depends_on_id)` on `job_deps` and an index on `depends_on_id`: finding the dependents of a finished job is one index lookup.
- `INDEX (enabled, next_run_at)` on `schedules`: the scheduler only touches schedules that are due.
- `ON DELETE CASCADE` on foreign keys (with `PRAGMA foreign_keys=ON`): deleting jobs removes their events.

All timestamps are naive UTC (SQLite has no time-zone type, so the convention is "always UTC") and are serialised with a `Z` suffix.

## 6. Concurrency model

- **Event loop** (one thread): runs the worker coroutines, heartbeats, reaper and WebSocket pumps. It never blocks, because all database access and handler code is pushed to threads with `asyncio.to_thread`.
- **Thread pool**: runs blocking SQLAlchemy calls, CPU-bound handlers and FastAPI `def` endpoints.
- **Python's GIL** means CPU-bound handlers do not run in parallel across threads. This is fine for a demo, and the documented upgrade path is multiple worker *processes* (they coordinate safely because the claim is atomic in the database).
- **Hub.publish** can be called from any thread; it uses `loop.call_soon_threadsafe` to hand the message to the event loop.

## 7. Real-time delivery

The browser opens `ws://host/ws?token=<JWT>`. The server authenticates the token, subscribes the socket to a per-user `asyncio.Queue`, and forwards every message. A `ping` is sent every 20 s of silence so proxies do not close the idle connection. The client reconnects with exponential backoff and jitter, and each time it (re)connects the dashboard reloads the job list and the metrics, so anything missed while offline is recovered, and afterwards it keeps merging events by job id.

## 8. Security design

- Passwords: **scrypt** (memory-hard) with a random 16-byte salt, compared in constant time.
- Sessions: short-lived **JWT** (HS256). The secret comes from the environment, or is generated once into `.relay-secret`.
- **Authorization:** every query is scoped by `user_id`. Another user's job id returns `404` (not `403`) so ids cannot be probed.
- Login returns the same message for unknown email and wrong password (no user enumeration).
- **SSRF guard** on `http_check`: the host is resolved and loopback, private, link-local, reserved and multicast addresses are rejected.
- Security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`), CORS allow-list, input validation with pydantic everywhere, request size limits on payload fields.
- Static file serving resolves paths and refuses anything outside the build directory (path traversal).

## 9. Scaling story (what to say when asked "how would you scale this?")

| Bottleneck | Next step |
|---|---|
| SQLite single-writer | **Done:** set `RELAY_DATABASE_URL` to PostgreSQL. The claim becomes `SELECT … FOR UPDATE SKIP LOCKED`. |
| One process | **Done:** run the API with `RELAY_START_WORKERS=0` and any number of `python -m app.worker` processes. Job events reach the API's WebSocket clients through `LISTEN/NOTIFY` (section 13). |
| Polling latency | `wake()` inside a process, a `NOTIFY` between processes; the poll interval is only a fallback. |
| One database for everything | Read replicas for the dashboard queries; partition `jobs` by time and archive old rows. |
| Hot job types starving others | Per-type concurrency limits and priority aging. |
| Metrics cost | Pre-aggregate into a rollup table, or export to Prometheus. |
| CPU-bound handlers | Process pool or separate worker fleet per job type. |

## 10. Known trade-offs (honest limitations)

- Priority is strict: a flood of high-priority jobs can starve low-priority ones. (Fix: priority aging.)
- A timed-out Python thread cannot be killed; handlers must call `ctx.check()` / `ctx.sleep()` to stop promptly. The attempt is *recorded* as failed immediately.
- Rate limiter state is in memory, so it is per process. (Fix: Redis token bucket.)
- `NOTIFY` is best effort: a lost notification is repaired by the browser's reload on reconnect and by the poll fallback, not by a durable log.
- Chains do not pass data: a downstream job cannot read its upstream job's result yet. Retrying a dead upstream job does not revive downstream jobs that were already cancelled; retry them one by one.
- Schema is created with `create_all`; there are no migrations yet (the fix is Alembic).

## 11. Job chains (dependencies)

A job may list up to 10 `depends_on` job ids. Because an edge can only point at a job that already exists, the graph is a DAG by construction: cycles are impossible.

```
fetch ──▶ crunch ──┐
      └─▶ hash  ───┴─▶ report         (the "pipeline" demo)
```

- **Create:** if every dependency has already succeeded the job is `queued`; if one is `dead` or `cancelled` the request is rejected with `409` (it could never run); otherwise it is `waiting`.
- **Promote:** when a job reaches `succeeded`, `workflow.on_finished` finds its `waiting` dependents and moves each one to `queued` once **all** its dependencies have succeeded. This runs **in the same transaction** that marks the job finished, so the two changes are atomic.
- **Cancel downstream:** when a job ends `dead` or `cancelled` (including through the reaper or a user cancel), every job waiting on it is cancelled with the reason "upstream job … ended as dead", and so on down the chain.
- **A race that had to be fixed:** the first version checked "are the dependencies finished?" and then inserted the new job. If an upstream job finished in the gap, the new job waited forever. The fix has two parts: lock the upstream rows (`SELECT … FOR UPDATE`, PostgreSQL) before deciding, and re-check right after the insert (SQLite takes its single write lock at that insert). A test (`test_diamond_waits_for_every_parent`) caught the original bug.
- **Two parents finishing at once** (different processes): each transaction locks the dependent row before checking, so the second one waits and then sees the first one's commit.

## 12. Schedules (recurring jobs)

A `schedules` row is a template: job type, payload, priority, and either `interval_seconds` or a `cron` expression (UTC). The scheduler loop (every second, inside every worker process) turns due schedules into ordinary jobs.

1. **Compare-and-swap:** `UPDATE schedules SET next_run_at = <next> WHERE id = ? AND next_run_at = <old>`. Only one process sees `rowcount == 1`, so only one process fires that slot.
2. **Idempotency key:** the new job carries `sched:<id>:<slot time>`, so even a bug in step 1 could not create a duplicate (the unique constraint would reject it).
3. **Misfire policy:** after downtime a schedule fires **once** and continues from now. It does not replay every missed run.
4. **Overlap policy:** unless `allow_overlap` is on, a run is skipped (and counted in `skipped_count`) while the previous run is still unfinished.
5. Pausing and resuming restarts the timetable from now, so a paused schedule never "catches up".

`cron.py` parses five fields with `*`, lists, ranges and steps, and finds the next match by jumping month, day, hour and minute in turn (not minute by minute). Day-of-month and day-of-week follow Vixie-cron semantics: if both are restricted, either may match.

## 13. Running many processes (PostgreSQL)

```
            ┌────────── PostgreSQL ──────────┐
            │ jobs · job_deps · schedules …  │◀── claim: FOR UPDATE SKIP LOCKED
            └──▲───────────▲──────────▲──────┘
               │           │          │        LISTEN/NOTIFY: "relay_events", "relay_wake"
        API process   worker process  worker process
        (HTTP + WS)   (4 workers)     (4 workers)
```

- **Claim:** `SELECT … FOR UPDATE SKIP LOCKED LIMIT 1`. A row another worker has locked is skipped, not waited for, so any number of workers pull from one queue without blocking each other. The test `test_skip_locked_never_hands_the_same_job_to_two_workers` runs 12 threads against 60 jobs.
- **Events:** a worker process has no WebSocket clients, so after each state change it sends `NOTIFY relay_events` with only ids (the payload limit is 8,000 bytes). The API process receives it, reads the row and pushes it to the browser. A process ignores its own notifications (each message carries an instance id).
- **Wake-up:** an enqueue sends `NOTIFY relay_wake`, so an idle worker in another process starts at once instead of waiting for the next poll.
- **Reaper:** uses `SKIP LOCKED` too, so two reapers split the stale jobs between them. On boot, SQLite recovers all `running` jobs immediately (it knows it is the only process); PostgreSQL waits for the heartbeat timeout because other processes may be alive.
- **Schema creation** takes an advisory lock so several processes starting together do not race.
- **Measured:** moving the workers out of the API process roughly doubled throughput in the load test (64 to 122 jobs/s on two cores), because the API and the workers no longer share one interpreter lock. See the README.

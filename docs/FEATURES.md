# Features

Each feature lists **what you see**, **how it works**, **why it is valuable (pros)** and **where the code is**.

| # | Feature | Code |
|---|---|---|
| 1 | Accounts and instant guest access | `routers/auth.py`, `security.py`, `AuthScreen.tsx` |
| 2 | Job submission with validation | `routers/jobs.py`, `handlers.py`, `NewJobModal.tsx` |
| 3 | Pluggable job types | `handlers.py` |
| 4 | Priority and delayed jobs | `engine.claim`, `models.py` |
| 5 | Worker pool | `engine.py` |
| 6 | Retries with jittered backoff | `engine._fail`, `backoff_delay` |
| 7 | Dead-letter queue and manual retry | `engine._fail`, `routers/jobs.py::retry_job` |
| 8 | Cancel (queued and running) | `routers/jobs.py::cancel_job`, `engine._heartbeat` |
| 9 | Idempotent submission | `routers/jobs.py::_enqueue` |
| 10 | Crash recovery (heartbeat + reaper) | `engine.reap`, `engine._reaper` |
| 11 | Rate limiting | `ratelimit.py`, `deps.rate_limited` |
| 12 | Live dashboard over WebSockets | `hub.py`, `main.py /ws`, `state/useLive.ts` |
| 13 | Metrics and charts | `metrics.py`, `Stats.tsx`, `Throughput.tsx` |
| 14 | Job explorer (filter, search, paginate) | `routers/jobs.py::list_jobs`, `JobsPage.tsx` |
| 15 | Job detail drawer and timeline | `JobDrawer.tsx`, `events.py` |
| 16 | Demo burst | `routers/jobs.py::burst` |
| 17 | Security hardening | `security.py`, `handlers.assert_public_url`, `main.py` |
| 18 | One-command run, Docker, CI | `start.bat`, `Dockerfile`, `.github/workflows/ci.yml` |
| 19 | Job chains (dependencies) | `workflow.py`, `routers/jobs.py::_enqueue`, `NewJobModal.tsx` |
| 20 | Schedules: interval and cron | `scheduler.py`, `cron.py`, `routers/schedules.py`, `SchedulesPage.tsx` |
| 21 | Many processes on PostgreSQL | `engine.claim`, `bridge.py`, `worker.py`, `docker-compose.scale.yml` |
| 22 | Load test | `backend/scripts/loadtest.py` |
| 23 | The relay line and worker lanes | `RelayLine.tsx`, `Lanes.tsx` |
| 24 | Design system and motion | `frontend/src/styles/`, `ui/` |

---

## 1. Accounts and instant guest access
**You see:** a landing page with *Create account / Sign in* tabs and a **"Try it with a guest account"** button.
**How:** registration stores an scrypt hash; login/registration return a JWT kept in `localStorage`; the guest button simply registers a random `guest-xxxx@relay.dev` user with a random password.
**Pros:** recruiters can try it in one click, no sign-up friction; real auth still demonstrated; each user's data is fully isolated.

## 2. Job submission with validation
**You see:** the *Submit a job* card: type, type-specific fields, priority slider, max attempts, delay.
**How:** the form is **generated from the server's job-type catalogue** (`GET /api/job-types`), so adding a handler adds its form automatically. The server validates with a pydantic model and returns field-level errors (shown inline). Rate-limit errors show "Try again in Ns".
**Pros:** single source of truth for validation; UI never drifts from the API; helpful errors.

## 3. Pluggable job types
Built in: **Sleep**, **Prime sieve** (CPU), **Proof of work** (SHA-256 mining, CPU), **Word statistics**, **HTTP health check** (network, SSRF-guarded), **Flaky task** (fails on purpose).
Adding one:
```python
class ResizeIn(BaseModel):
    width: int = Field(200, ge=1, le=4000)

@job_type("resize", "Resize image", "Shrinks an image.", ResizeIn,
          [{"name": "width", "label": "Width", "type": "number", "default": 200, "min": 1, "max": 4000}])
def run_resize(p: ResizeIn, ctx: JobContext):
    ctx.check()                 # lets cancel/timeout stop the job promptly
    return {"width": p.width}
```
**Pros:** open/closed design (extend without modifying the engine); the registry is the only coupling point.

## 4. Priority and delayed jobs
Priority 1–10 (higher runs first); `delay_seconds` postpones the start. Both are expressed by two columns (`priority`, `run_at`) and one `ORDER BY`. The same `run_at` mechanism implements retry backoff, so there is one scheduling concept, not three.

## 5. Worker pool
4 concurrent workers by default (`RELAY_WORKERS`). The top bar shows `Workers 2/4` (busy/total) and the *Running now* card shows utilisation. Workers are woken instantly on submit (no waiting for a poll), and a crash inside one iteration is logged and survived (a bug in one job cannot kill the pool).

## 6. Retries with jittered backoff
A failed attempt becomes `retrying` with `run_at = now + random(0, min(cap, base·2^(n-1)))`. The timeline shows e.g. *"RuntimeError: simulated transient failure; retry in 0.7s"*. Try the **Flaky task** at 60 % failure.
**Pros:** survives transient faults automatically; jitter prevents synchronized retry storms.

## 7. Dead-letter queue and manual retry
After `max_attempts` the job becomes **Dead-letter**: it stays visible with its last error, triggers a toast, and has a **Retry** button (resets attempts and re-queues).
**Pros:** nothing fails silently; operators can fix the cause and replay.

## 8. Cancel
Queued/retrying jobs are cancelled instantly. For a **running** job the API sets `cancel_requested`; the worker's heartbeat (every 2 s) notices and trips the job's stop flag; the handler stops at its next `ctx.check()` and ends as `cancelled`.
**Pros:** safe cancellation without killing threads.

## 9. Idempotent submission
The UI sends a fresh `Idempotency-Key` per submit, so a double-click or network retry never creates two jobs. API clients can reuse a key to make retries safe.

## 10. Crash recovery
Stop the server (or kill it) while jobs are running, start it again: orphaned `running` jobs are recovered on boot. While running, a worker that stops heartbeating for 15 s is reaped. Timeline shows `reaped: reclaimed from a worker that stopped heartbeating`.
**Pros:** the property that separates a toy queue from a trustworthy one.

## 11. Rate limiting
Per-user token bucket on job creation (default burst 40, 10 jobs/s sustained). Excess requests get `429` + `Retry-After`.
**Pros:** protects the system from a runaway client; permits bursts so normal use is never blocked.

## 12. Live dashboard over WebSockets
The **Live** indicator in the sidebar shows connection state (*Connecting / Live / Reconnecting*). Everything on screen changes in place: rows flip status, the relay line counts up, lanes fill, and dead-lettered jobs raise a toast. If the connection drops it reconnects with backoff and jitter and reloads the data, so nothing missed while offline stays missing.

## 13. Metrics and charts
- **Success rate**, **throughput** (jobs finished per minute), **typical run** (p50, with p95 and p99 underneath) and **workers busy** (or "external" when the workers run in other processes)
- **Finished per minute:** one bar per minute for the last 30 minutes, green for succeeded and red for dead-lettered, hover for exact counts. Empty minutes are zero-filled so the chart has no gaps. It is drawn with plain HTML and CSS, so there is no chart library.
- Counts per status feed the relay line (feature 23).

## 14. Job explorer
Status tabs with live counts, type filter, debounced search (id, type or error text), **cursor pagination** ("Load more"), *Clear finished*. Rows show a link tag for chained jobs and a clock tag for jobs created by a schedule. A row flashes when its status changes.

## 15. Job detail drawer
Click any row: status, attempt, priority, run time and worker; **Waits for** (clickable chips that show the live status of each upstream job); payload, result, last error and a **vertical timeline** of every event. The drawer refreshes itself when that job changes. `Esc` closes it.

## 16. Demo menu
*Run a demo* offers a **burst of 12 mixed jobs** and a **pipeline of 4 chained jobs** (fetch, then crunch and hash in parallel, then report), so the dashboard comes alive in seconds. Good for interviews and screen recordings.

## 17. Security hardening
scrypt + salt, JWT expiry, per-user isolation with uniform 404, constant-time compare, no user enumeration on login, SSRF guard, CORS allow-list, security headers, strict input validation, path-traversal-safe static serving, non-root Docker user.

## 18. Delivery and developer experience
`start.bat` (Windows) / `start.sh`, `dev.bat` (hot reload), `test.bat`, Docker + compose with health check and volume, GitHub Actions CI (Python 3.10–3.12 matrix + frontend build), `.env.example`, Swagger UI at `/docs`.

## 19. Job chains (dependencies)
**You see:** in *New job*, a list "Run after these jobs succeed". The new job shows as **Waiting** (purple) and starts the moment all of them have succeeded. If one of them dies, the waiting job is cancelled automatically with the reason shown in its timeline.
**How:** a `job_deps` table of edges plus a `waiting` status; promotion and cancellation run inside the transaction that finishes the upstream job (see `ARCHITECTURE.md` section 11).
**Pros:** real workflows (fetch, process, report) without an external orchestrator; failures propagate cleanly instead of leaving jobs stuck.

## 20. Schedules: interval and cron
**You see:** the *Schedules* page. Each row shows the next run as a live countdown, the last run, how many runs and skips, a pause switch, *Run now* and delete. *New schedule* offers "every N seconds/minutes/hours" or a cron expression with presets and a **live preview of the next runs**.
**How:** a scheduler loop with compare-and-swap firing, an idempotency key per slot, a misfire policy (one catch-up run) and an overlap policy (skip while the previous run is unfinished). The cron parser is written from scratch (`cron.py`).
**Pros:** exactly-once firing even with several processes; no catch-up storms after downtime.

## 21. Many processes on PostgreSQL
**You see:** nothing changes in the UI, except the sidebar says *PostgreSQL* and the workers card says *external*.
**How:** `SKIP LOCKED` claims, `LISTEN/NOTIFY` for events and wake-ups, a worker-only entry point (`python -m app.worker`) and a compose file that starts PostgreSQL, one API and three worker containers.
**Pros:** horizontal scaling of workers with no change to the application logic; the same 68 tests run on both databases.

## 22. Load test
`python backend/scripts/loadtest.py` starts a real server (and worker processes), submits jobs over HTTP and prints enqueue requests per second, latency percentiles, end-to-end jobs per second and queue-wait percentiles, so a resume line can carry a measured number.

## 23. The relay line and worker lanes
**You see:** a map of the job life cycle. Seven circles (Submitted, Queued, Running, Succeeded on the top row; Waiting, Retrying, Dead-letter below) joined by curves, each showing a live count. Every time a job changes stage, a small baton flies along the curve from one circle to the next, and the circle it arrives at pulses. Under the map, **On the track** shows one lane per worker; a running job has a moving bar (a real progress bar for the *Sleep* type).
**How:** the store detects stage changes by remembering each job's last status; the map listens for them and animates a dot with the Web Animations API along the same curve that is drawn. A burst of 40 jobs draws at most 36 batons at once.
**Pros:** you can see queueing, retrying and dead-lettering as they happen, which is the point of an observability tool.

## 24. Design system and motion
A light theme built from CSS variables (`styles/tokens.css`): cool chalk background, white panels, ink-navy text, one accent (ultramarine) and a separate colour for each job state. Bricolage Grotesque for headings and numbers, Instrument Sans for text, JetBrains Mono for payloads; all fonts are bundled, so nothing is fetched from the internet. Motion is used for meaning: the map draws itself once on load, counts tick, batons fly, rows flash on change, switches and the sidebar highlight spring, drawers slide. `prefers-reduced-motion` turns all of it off. The layout adapts to phones with a bottom navigation bar.

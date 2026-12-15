# Concepts used in Relay, explained from zero

Each section: **what it is → the problem it solves → how Relay uses it (with the file) → the interview one-liner.**

---

## Part A: Backend and systems

### 1. Job queue / background processing
**What:** a list of "work to do later" plus workers that do it.
**Problem:** slow work (email, image processing, reports) must not make a web request wait. The request just *records* the work and returns immediately.
**In Relay:** the `jobs` table is the queue; `engine.py` workers are the consumers.
**One-liner:** "It decouples producing work from doing work, so latency and failures of the slow part do not leak into the request."

### 2. Producer / consumer and the worker pool
**What:** producers add jobs; N consumers (workers) take them. N controls how many jobs run at once.
**In Relay:** `RELAY_WORKERS` (default 4) asyncio tasks, each looping *claim → execute → finish*.
**Why a pool:** unlimited parallelism would exhaust the CPU/DB; a fixed pool gives predictable load (this is also called *bounded concurrency*).

### 3. Atomic claim (preventing double processing)
**Problem:** if two workers both read "job 7 is queued" and both start it, the work runs twice (a *race condition*).
**Fix:** make *find + mark as taken* a **single atomic statement**: `UPDATE jobs SET status='running' WHERE id=(SELECT … LIMIT 1) RETURNING id`. The database serialises writers, so only one worker wins each row.
**In Relay:** `WorkerPool.claim()`. On PostgreSQL the equivalent is `SELECT … FOR UPDATE SKIP LOCKED` (workers skip rows other workers have locked, so they never wait for each other).
**Test:** `test_zombie_result_is_fenced_off` shows `claim("w2")` returns `None` while w1 holds the job.

### 4. Priority queue and scheduling (`run_at`)
**What:** `ORDER BY priority DESC, run_at ASC, created_at ASC`: highest priority first, then oldest.
`run_at` is "not before": delayed jobs and retry backoffs simply set it in the future, and the claim query ignores rows whose `run_at` has not arrived.
**Trade-off:** strict priority can starve low-priority jobs → real systems add *priority aging* (waiting raises priority). Mentioned in the roadmap.
**Test:** `test_higher_priority_runs_first`.

### 5. Delivery guarantees: at-most-once, at-least-once, exactly-once
- *At-most-once*: never retried; a crash can lose work.
- *At-least-once* (**Relay**): a job is marked done only after the handler succeeds; if anything crashes before that, it runs again. Work is never lost but may repeat.
- *Exactly-once*: impossible in general across unreliable networks; achieved in practice as **at-least-once + idempotent handlers**.

### 6. Idempotency and idempotency keys
**Idempotent operation:** doing it twice has the same effect as once (`set x = 5` is, `x = x + 1` is not).
**Problem:** a client sends "create job", the network drops the reply, the client retries → duplicate job.
**Fix:** the client sends a unique `Idempotency-Key`. A `UNIQUE (user_id, idempotency_key)` constraint guarantees the database accepts only one; the second request gets the original job back (HTTP 200 with `Idempotent-Replay: true`). The check is done by the *constraint*, not by "select then insert", so it is race-free.
**In Relay:** `routers/jobs.py::_enqueue`, and the UI sends a fresh UUID per submit. **Test:** `test_idempotency_key_returns_same_job`.

### 7. Retries and exponential backoff
**Problem:** transient failures (network blip, overloaded service) usually succeed if you try again later. Retrying instantly hammers a struggling service.
**Exponential backoff:** wait 1 s, 2 s, 4 s, 8 s… (doubling) up to a cap.
**In Relay:** `engine.backoff_delay`. `max_attempts` (default 3) bounds retries.

### 8. Jitter (and the thundering herd)
**Problem:** if 1,000 jobs fail at the same moment and all retry after exactly 2 s, they all hit the service at the same moment again (a *thundering herd*).
**Fix:** randomise the wait. Relay uses **full jitter**: `random(0, min(cap, base·2^(attempt-1)))`, the strategy recommended in the AWS Architecture Blog.
**Test:** `test_backoff_is_bounded_and_jittered` (injects the random function to make the test deterministic).

### 9. Dead-letter queue (DLQ)
**What:** a holding place for jobs that exhausted their retries. They are not silently dropped; a human can inspect the error and re-run them.
**In Relay:** `status='dead'`, shown as "Dead-letter" with a Retry button. **Test:** `test_retry_with_backoff_then_dead_letter`.

### 10. Heartbeats, visibility timeout and the reaper (crash recovery)
**Problem:** a worker takes a job and then dies. The job is stuck in `running` forever.
**Heartbeat:** while working, the worker updates `heartbeat_at` every 2 s ("I'm alive").
**Visibility timeout:** if no heartbeat arrives for `visibility_timeout` (15 s) the job is considered orphaned. (The term comes from Amazon SQS.)
**Reaper:** a background task finds stale `running` jobs and sends them back to `retrying` (or `dead`).
**On boot:** every job still marked `running` is orphaned by definition (the previous process is gone) → recovered immediately.
**Test:** `test_crash_recovery_reaps_orphans`.

### 11. Fencing (protecting against zombie workers)
**Problem:** worker A is slow (GC pause, network partition), the reaper hands its job to worker B, then A wakes up and writes its result, overwriting B's.
**Fix:** a result is accepted only if the job is *still* `running`, owned by the *same worker id*, and on the *same attempt number*. Otherwise it is discarded.
**In Relay:** the first lines of `WorkerPool.finish`. **Test:** `test_zombie_result_is_fenced_off`.

### 12. Cooperative cancellation and timeouts
**Problem:** you cannot safely kill a running thread in Python.
**Fix:** handlers receive a `JobContext` with a stop flag. They call `ctx.check()` / `ctx.sleep()` at safe points, which raise `JobCancelled` when the flag is set. The flag is set by a timeout, or by the heartbeat task after the user clicks Cancel (`cancel_requested` is read from the database).
**Trade-off:** a handler that never checks the flag cannot be interrupted; its attempt is still recorded as failed on timeout.

### 13. Token-bucket rate limiting
**What:** each user has a bucket holding up to `capacity` tokens; every request spends one; tokens refill at `rate` per second.
**Why it is good:** allows short **bursts** (a full bucket) while enforcing a long-run **average** rate; O(1) memory and time per user; refills lazily (computed from elapsed time, no timer thread).
**In Relay:** `ratelimit.py`, applied as a FastAPI dependency. Over the limit → `429 Too Many Requests` + `Retry-After`.
**Test:** `test_token_bucket_refills` uses an injectable clock; `test_rate_limit` checks the HTTP behaviour.

### 14. Authentication: password hashing and JWT
- **Never store passwords.** Store a *hash*. A normal hash (SHA-256) is too fast to brute-force defend; **scrypt** is deliberately slow and memory-hungry. A random **salt** per user makes identical passwords hash differently (`test_hash_is_salted_and_verifies`). Comparison uses `hmac.compare_digest` (**constant-time**) so response time leaks nothing.
- **JWT (JSON Web Token):** a signed token `header.payload.signature` containing the user id (`sub`) and an expiry (`exp`). The server verifies the signature with a secret, so it needs **no session table**: *stateless authentication*. Sent as `Authorization: Bearer <token>`.
- **Authorization vs authentication:** authentication = who are you; authorization = what may you touch. Every query adds `WHERE user_id = me`.
- **404 instead of 403:** a job that is not yours looks identical to one that does not exist, so ids cannot be probed.

### 15. SSRF and the outbound-request guard
**SSRF (Server-Side Request Forgery):** if the server fetches user-supplied URLs, an attacker can make it call internal addresses (`http://169.254.169.254/` cloud metadata, `http://localhost:…` admin panels).
**Fix:** resolve the hostname and reject loopback, private (10.x, 192.168.x…), link-local, reserved and multicast IPs. **Test:** `test_ssrf_guard_blocks_private_targets`.
**Honest note:** a determined attacker can try DNS rebinding; production systems also pin the resolved IP for the actual connection or route through an egress proxy.

### 16. Input validation (pydantic)
Every request body and every job payload is validated against a typed model (ranges, lengths, patterns). Invalid input returns `422` with *field-level* messages (`seconds: Input should be less than or equal to 15`). Validation happens at the edge, so the rest of the code can trust its data. The payload is validated **twice**: at submit (fast feedback) and again in the worker (defence in depth).

### 17. REST design details
`201 Created` for new resources, `200` for an idempotent replay, `404` not found, `409 Conflict` (cancel a finished job), `422` validation, `429` rate limit, `401` unauthenticated. Query parameters filter and paginate. Actions that are not CRUD are explicit sub-resources (`POST /jobs/{id}/cancel`).

### 18. Keyset (cursor) pagination
**OFFSET pagination** (`LIMIT 25 OFFSET 5000`) makes the database walk 5,000 rows, and shows duplicates/skips if rows are inserted meanwhile.
**Keyset:** "give me the 25 rows *after* the last one I saw": `WHERE (created_at, id) < (last_created_at, last_id) ORDER BY created_at DESC, id DESC LIMIT 25`. It uses the index directly, so every page costs the same and the result is stable. The cursor is an opaque base64 token. Relay fetches `limit + 1` rows to know whether another page exists without a COUNT query.
**Test:** `test_pagination_filters_and_search` walks all pages and asserts no duplicates and no gaps.

### 19. Database indexes and query planning
An index is a sorted lookup structure. Without `ix_jobs_claim (status, run_at, priority)` every claim would scan the whole table. Composite index order matters: equality column first (`status`), then range (`run_at`), then sort (`priority`). The unique index on `(user_id, idempotency_key)` doubles as a correctness tool.

### 20. SQLite WAL mode and transactions
**WAL (write-ahead logging):** writers append to a log and readers read the last consistent snapshot, so reads never block the writer and the writer never blocks reads. `synchronous=NORMAL` trades a tiny durability window for speed. SQLite still allows only **one writer at a time**, which is why Relay keeps transactions short and sets a busy timeout. `PRAGMA foreign_keys=ON` enables cascading deletes (SQLite ignores foreign keys by default!).

### 21. ORM (SQLAlchemy 2.0) and sessions
Models are Python classes; a *session* is a unit of work. `expire_on_commit=False` keeps objects readable after commit, which the worker relies on when it publishes the job. Sessions are **never shared between threads**: each thread opens its own (`with self.sf() as db:`).

### 22. asyncio, threads and the event loop
- **asyncio:** one thread runs many coroutines; each `await` is a point where another can run. Ideal for waiting (network, timers).
- **Blocking code** (SQLAlchemy, CPU loops) inside a coroutine would freeze *everything*, including every WebSocket. So Relay wraps them in `asyncio.to_thread`.
- **Thread safety:** from a non-loop thread you may not touch asyncio objects directly. `loop.call_soon_threadsafe(...)` hands a function to the loop (`Hub.publish`, `WorkerPool.wake`).
- **GIL:** only one thread executes Python bytecode at a time, so CPU-bound threads don't speed up. Use processes for that (documented scaling path).

### 23. WebSockets and pub/sub
HTTP is request → response. A **WebSocket** is a long-lived two-way connection, so the server can *push* events. **Pub/sub:** publishers announce events without knowing who listens; subscribers receive what they subscribed to. `Hub` keeps `user_id → set of queues`, so a user only receives their own events.
**Back-pressure:** each queue is bounded (500). If a client is too slow, new messages are dropped for *that client only*, so memory cannot grow without limit. **Keep-alive:** a ping after 20 s of silence stops proxies closing idle sockets.
**Test:** `test_websocket_streams_job_updates`, `test_websocket_rejects_bad_token`.

### 24. Observability: percentiles instead of averages
An average hides pain: 99 requests at 10 ms and one at 10 s average 110 ms. **p95/p99** (95th/99th percentile) show the slow tail users actually feel. Relay computes linear-interpolated percentiles from sorted durations (`metrics.percentile`) and a per-minute throughput time series with **zero-filled gaps** so the chart is continuous. **Success rate** counts only *finished* jobs.

### 25. 12-factor configuration
Configuration comes from environment variables (`RELAY_*`), not code, so the same build runs on a laptop, in Docker and in production. The JWT secret is generated once and persisted when not provided, so restarts do not log everyone out.

### 26. Application factory and testability
`create_app(settings)` builds a fully isolated application (own database file, own worker pool). Tests create one per test with a temp directory, tiny timeouts and fast backoff, so concurrency tests run in milliseconds. This pattern is called **dependency injection** (the settings and clock are passed in, not hard-coded). `RateLimiter` takes a `clock`; `backoff_delay` takes an `rng`.

### 27. CORS and security headers
**CORS:** browsers block a page on origin A from calling an API on origin B unless B allows it. The dev UI (port 5173) calls the API (port 8000), so an allow-list is configured. In production the API serves the UI itself (same origin), so CORS is not even needed. **Headers:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` (anti-clickjacking), `Referrer-Policy: no-referrer`.

---

## Part B: Frontend

### 28. Component model and state
The UI is a tree of components. Data flows **down** as props and events flow **up** as callbacks. A small **store** (`state/RelayProvider.tsx`, React context) owns the shared state (jobs, filter, metrics, schedules, toasts); features read it with one hook, `useRelay()`, instead of passing props through every level. Components under `ui/` are purely presentational.

### 29. Hooks used
- `useState` / `useEffect` / `useCallback` / `useRef`: basics.
- **Custom hooks:** `useRoute` (a tiny hash router), `useNow` (a ticking clock for "3s ago"), `useJobFields` (the dynamic job form).
- **Custom hook `useLive`:** encapsulates WebSocket connect, reconnect and cleanup behind `const live = useLive(token, onJob)`.
- **The "handler in a ref" pattern** (`handler.current = onJob`): the long-lived socket callback always calls the *latest* handler, avoiding the classic **stale closure** bug without reconnecting on every render.

### 30. Real-time state merging
A pushed job is merged **by id**: replace if present (or remove if it no longer matches the active filter), prepend if new and matching. Pushing full job objects (not diffs) makes the UI **idempotent**: applying the same event twice, or out of order with a fresher one, still converges to the latest state.

### 31. Debouncing and polling
A burst of 50 events would trigger 50 metrics requests. `scheduleMetrics` **throttles**: the first event starts a 250 ms timer and later events join it, so a burst causes a handful of requests while the numbers still move during the burst (a debounce would freeze them until the burst ended). A 5 s poll is the safety net. The search box also debounces (300 ms) before querying.

### 32. Reconnection with exponential backoff + jitter
The browser applies the same idea as the server: after a dropped socket, wait `random(0, min(15 s, 500 ms·2^attempt))`. On a successful reconnect the list and metrics are reloaded so nothing is missed.

### 33. TypeScript
`lib/types.ts` mirrors the API contract (`Job`, `Metrics`, `Status` as a string-literal union). The compiler then catches typos like `"succeded"`, missing fields and wrong prop types at build time (`npm run build` runs `tsc --noEmit` first).

### 34. Accessibility and UX details
Real `<button>`s, labelled inputs, `role="dialog"`, `aria-live` toasts, keyboard support (Enter opens a row, Esc closes the drawer), visible focus rings, colour is never the only signal (badges have text), `prefers-reduced-motion` respected, responsive down to phone width, skeleton loaders while data loads.

### 35. Same-origin production serving
`vite build` outputs static files; FastAPI serves them (with an SPA fallback to `index.html` and path-traversal protection). One process, one port, no CORS, one thing to deploy.

---

## Part C: Engineering practice

### 36. Testing strategy (68 tests)
- **Unit:** backoff, percentile, token bucket, SSRF guard, password hashing (pure functions, no I/O).
- **API/integration:** the real app + a real SQLite file through `TestClient` (auth, validation, idempotency, pagination, cancel, retry, rate limit, metrics).
- **Concurrency and failure:** priority ordering with one worker, double-claim prevention, crash recovery, fencing.
- **Real-time:** WebSocket receives live job events; bad token rejected.
- **Chains and schedules:** promotion, diamonds, cascading cancellation, the cron solver (leap days, month rollover, either-or day rules), exactly-once firing with 6 racing threads, missed-run and overlap policies.
- **Two databases:** set `RELAY_TEST_PG_URL` and the **whole suite** runs on PostgreSQL, plus tests that only make sense there (12 threads claiming 60 jobs, two worker pools sharing one queue, NOTIFY reaching a WebSocket).
- **Timeouts:** `pytest-timeout` fails a hung test with a stack dump instead of blocking CI.
Tests use *polling with a timeout* (`wait_for`) rather than fixed `sleep`s, so they are fast and not flaky.

### 37. CI/CD and containers
GitHub Actions runs the backend tests on Python 3.10/3.11/3.12, runs them again against a **PostgreSQL service container**, and builds the frontend on every push. The **multi-stage Dockerfile** compiles the UI in a Node image and copies only the static result into a slim Python image that runs as a **non-root user** with a health check and a data volume.

---

## Part D: Chains, schedules and many processes

### 38. Dependency graphs (DAGs)
A **directed acyclic graph** is a set of tasks with "A before B" arrows and no loops. If a job can only depend on jobs that **already exist**, every arrow points from newer to older, so a loop is impossible and no cycle check is needed. A job is *ready* when all its parents have succeeded; if any parent fails for good, the job can never run and is cancelled (and so are its own children).
**In Relay:** `job_deps` table, `workflow.on_finished`.

### 39. Check-then-act races, and how to close them
"Look at the state, then act on what you saw" is unsafe when another process can change the state in between. In chains: the new job saw "upstream still running", the upstream finished a millisecond later and looked for dependents (none committed yet), then the new job committed as `waiting` and waited forever.
Fixes, from simplest to most general: do the check and the write in **one atomic statement**; **lock** the rows you depend on (`SELECT … FOR UPDATE`) so the other side must wait; or **re-check after the write** (on SQLite the write itself takes the global lock). Relay uses the second and third.

### 40. `FOR UPDATE SKIP LOCKED`
`SELECT … FOR UPDATE` locks the rows it returns. Normally a second worker asking for the same row **waits**. With `SKIP LOCKED` it **skips** locked rows and takes the next one, so many workers can pull from one table without queueing behind each other and without ever taking the same row. It is the standard way to build a queue on PostgreSQL.

### 41. LISTEN / NOTIFY
PostgreSQL's built-in publish/subscribe: one connection runs `LISTEN channel`, any connection can run `NOTIFY channel, 'text'` (or `pg_notify`), and listeners are woken with the text. It is lightweight and needs no extra service, but it is **best effort** (if nobody is listening, the message is gone) and the text is limited to 8,000 bytes. So Relay sends only ids and lets the receiver read the row, and keeps a polling fallback.

### 42. Compare-and-swap (optimistic concurrency)
"Change X from *old* to *new*, but only if it is still *old*." In SQL: `UPDATE … SET next_run_at = :new WHERE id = :id AND next_run_at = :old`, then check how many rows changed. Of several processes doing this at once, exactly one gets `1`. No lock is held while thinking, and the loser simply moves on. This is how Relay makes a schedule fire exactly once.

### 43. Cron expressions
Five fields: minute, hour, day-of-month, month, day-of-week. `*/15` means every 15, `1-5` a range, `1,15` a list. Quirk worth knowing: when **both** day-of-month and day-of-week are restricted, a day matches if **either** matches (`0 0 1 * 1` is "the 1st, and also every Monday"). Finding the next run by testing every minute would take up to half a million steps for a rare date, so `cron.py` **jumps**: wrong month, skip to the next month; wrong day, skip to tomorrow; wrong hour, skip to the next hour.

### 44. Misfire and overlap policies
Every scheduler must decide two things. **Misfire:** the server was off for an hour, so what about the runs that were missed? Relay fires once and carries on (replaying 60 runs at once would hurt more than the gap). **Overlap:** the previous run is still going when the next is due? Relay skips it by default, and counts the skip, because two copies of a slow job usually make things worse.

### 45. The GIL and why processes help
CPython lets only one thread run Python code at a time (the **global interpreter lock**). Threads still help while waiting on I/O, but CPU work and heavy request handling share one core. Running workers in **separate processes** gives each its own interpreter. The load test shows it: with the API and workers in one process, PostgreSQL managed 64 jobs/s; with two separate worker processes, 122 jobs/s on the same two cores.

### 46. Animating a diagram honestly
The relay line is not decoration; each baton is a **real state change**. The store remembers every job's last status, so when a message arrives it knows the move (`queued → running`). The map keeps the position of each circle (measured with `getBoundingClientRect` and a `ResizeObserver`), and the **Web Animations API** moves a dot along the same quadratic curve that is drawn. Rules that keep it truthful and cheap: a job seen for the first time only animates if it was created seconds ago; at most 36 batons fly at once; everything is skipped under `prefers-reduced-motion`.

### 47. Design tokens
Colours, radii, shadows, easing curves and fonts live as CSS variables in one file. Components never hard-code a colour, so changing the accent or adding a dark theme is a one-file change. Each job state owns one colour that is used for its badge, dot, circle and chart bar, so the colour *means* the same thing everywhere.

# Interview guide

## 30-second pitch
> "Relay is a job queue and observability dashboard I built from scratch: a FastAPI backend with an asyncio worker pool and a React/TypeScript frontend. Jobs are claimed atomically from the database (`SKIP LOCKED` on PostgreSQL), retried with exponential backoff and jitter, and moved to a dead-letter queue when they keep failing. If a worker or the whole server dies, heartbeats and a reaper put the work back, so delivery is at-least-once. It supports job chains (a dependency graph), cron and interval schedules that fire exactly once even with several processes, and workers running as separate processes against PostgreSQL. Everything streams live to the dashboard over WebSockets. I covered the tricky parts with 68 tests that run on both SQLite and PostgreSQL, and I load-tested it."

## 2-minute walkthrough (what to click)
1. Open the app, click **guest account**. Point at the **Live** pill: "that's a WebSocket."
2. **Run a demo burst.** Watch rows flip *queued → running → succeeded*; KPIs update; "Workers 4/4" shows the pool saturating.
3. Open **Overview** and click **Run a pipeline**: the four-job diamond waits, then batons run along the relay line as each stage finishes. "Dependencies are a DAG; a failure upstream cancels the rest."
3b. Open **Schedules**, create `*/1 * * * *` and watch the live countdown; the preview shows the next run times.
3c. Submit a **Flaky task** at 90 % failure. Open it: the **timeline** shows retries with jittered delays, then **dead-letter**. "Failures never disappear; they are inspectable and replayable."
4. Click **Retry** on it.
5. Submit the same thing with a fixed idempotency key via curl twice: second response is `200` with `Idempotent-Replay`.
6. Kill the server mid-run, restart: "orphaned jobs are recovered on boot."
7. Show `pytest`: 68 green tests, and `RELAY_TEST_PG_URL=… pytest` for the same suite on PostgreSQL.
8. Show the load-test table in the README: moving workers into their own processes took PostgreSQL from 64 to 122 jobs/s.

## Resume bullets (pick 3–4)
- Built **Relay**, a real-time job queue and observability platform (React, TypeScript, FastAPI, SQLAlchemy, WebSockets) with priority scheduling, retries and a dead-letter queue.
- Guaranteed **at-least-once delivery** using atomic `UPDATE … RETURNING` claims, worker heartbeats, a reaper, and fencing tokens that reject results from zombie workers.
- Implemented **exponential backoff with full jitter**, per-user **token-bucket rate limiting**, and **idempotency keys** backed by a unique constraint for race-free duplicate protection.
- Designed a **keyset-paginated** REST API and streamed state changes to a React dashboard over **WebSockets** with back-pressure and auto-reconnect; charted p50/p95/p99 latency and throughput.
- Secured the service with **scrypt**, JWT, tenant isolation, an **SSRF guard** and security headers; wrote **68 automated tests** (run on SQLite and PostgreSQL in CI) and shipped a multi-stage **Docker** build with **GitHub Actions** CI.

- Added **job dependencies** (DAG with automatic promotion and cascading cancellation), closed a check-then-act race with row locks, and built **cron/interval scheduling** with compare-and-swap so a schedule fires exactly once across processes.
- Scaled workers out to **separate processes on PostgreSQL** (`FOR UPDATE SKIP LOCKED`, `LISTEN/NOTIFY` for live events) and **load-tested** it: 64 to 122 jobs/s once the API and workers stopped sharing one interpreter (2 vCPU test machine).

## Questions you will be asked, with answers

**1. Why use the database as the queue instead of Redis/RabbitMQ?**
Durability and simplicity: one source of truth, transactions, no extra service, easy to inspect with SQL. The trade-off is polling/throughput limits, mitigated by a wake-up signal and indexes. On PostgreSQL I already use `SKIP LOCKED`. For very high throughput I would move to Redis/SQS; the application logic stays the same.

**2. How do you stop two workers processing the same job?**
The claim is one atomic SQL statement (`UPDATE … WHERE id = (SELECT … LIMIT 1) RETURNING id`). The DB serialises writers, so exactly one wins. On PostgreSQL it is `FOR UPDATE SKIP LOCKED`: concurrent workers skip rows another worker has locked instead of waiting, and a test with 12 threads claiming 60 jobs proves nobody gets the same job twice.

**3. What delivery guarantee do you provide? Can you do exactly-once?**
At-least-once: a job is marked done only after the handler returns. Exactly-once is not achievable across failures in general; the practical answer is at-least-once plus idempotent handlers (and idempotency keys at the API).

**4. What happens if a worker crashes mid-job?**
It stops heartbeating; after the visibility timeout the reaper moves the job to `retrying` (or `dead` if attempts are exhausted). On a single SQLite server all `running` jobs are recovered immediately on boot (with several processes that would be wrong, so there only the heartbeat timeout applies). A late result from the crashed worker is rejected by fencing (status + worker id + attempt must match).

**5. Why jitter in backoff?**
To avoid thundering herds: many failed jobs would otherwise retry at the same instants and overload the dependency again.

**6. Explain your idempotency design.**
Client sends `Idempotency-Key`; `UNIQUE(user_id, key)` makes the database the arbiter. On conflict I roll back and return the existing job. It is race-free because the constraint, not a prior SELECT, decides.

**7. Why keyset pagination?**
OFFSET is O(offset) and unstable under inserts; keyset uses the `(created_at, id)` index so each page is O(log n) and consistent.

**8. How does rate limiting work and why token bucket?**
Per-user bucket, lazy refill from elapsed time. It permits bursts, enforces an average rate, is O(1), and is trivial to test with an injectable clock. The buckets are in memory per API process, so with several API instances I'd move state to Redis.

**9. How do you do real-time updates?**
WebSocket per browser tab. A per-user pub/sub hub with bounded queues (back-pressure). The client reconnects with jittered exponential backoff and reloads state on reconnect, and merges events by id so it is idempotent.

**10. asyncio plus threads: why both?**
Event loop for lots of concurrent waiting (workers, heartbeats, sockets); blocking DB and CPU code goes to threads so the loop never stalls. Cross-thread calls use `call_soon_threadsafe`.

**11. How do you cancel a running Python function?**
You cannot safely kill threads, so cancellation is cooperative: a stop flag checked via `ctx.check()` / interruptible `ctx.sleep()`, triggered by timeout or by a cancel request delivered through the heartbeat.

**12. What is SSRF and how do you prevent it?**
Making the server fetch attacker-chosen internal URLs. I resolve the host and block loopback/private/link-local/reserved ranges. Limitation: DNS rebinding; mitigate by pinning the resolved IP or using an egress proxy.

**13. Why scrypt and not SHA-256?**
Password hashes must be slow and memory-hard to resist GPU brute force; SHA-256 is fast. Salt per user, constant-time comparison.

**14. JWT downsides?**
Stateless means no easy revocation before expiry; mitigate with short TTL, refresh tokens or a denylist. HS256 needs a strong secret; I generate 48 random bytes.

**15. Why does an unauthorised job return 404?**
Returning 403 confirms the id exists. Uniform 404 prevents enumeration.

**16. How would you scale to millions of jobs/day?**
Postgres (or Redis/Kafka for the queue), multiple worker processes/containers, Redis pub/sub for WebSocket fan-out, per-job-type queues and concurrency limits, metrics rollups/Prometheus, partition the jobs table by time and archive old rows.

**17. How do you prevent starvation of low-priority jobs?**
Currently strict priority (a known limitation). Add *priority aging*: effective priority grows with waiting time, or reserve a fraction of workers for lower priorities.

**18. What would you monitor in production?**
Queue depth and age of the oldest job, worker utilisation, success rate, p95/p99 latency, retry and dead-letter rates, heartbeat reaps (indicates crashes).

**19. How did you test concurrency without flaky tests?**
Injectable settings (tiny timeouts), injectable clock/rng for pure logic, polling helper with a deadline instead of sleeps, and deterministic setups (one worker + a blocker job to test priority order).

**20. SQLite is single-writer, isn't that a problem?**
For this scale no: WAL lets readers proceed, transactions are tiny, and a busy timeout handles contention. The ORM and claim logic are portable; the upgrade path is Postgres.

**21. What does "WAL" do?**
Write-ahead logging: writes go to a log, readers see a snapshot, so reads don't block writes.

**22. Why validate the payload twice?**
At submit for fast, field-level feedback; in the worker as defence in depth (data could have been written by another path or an older version).

**23. How does the frontend avoid stale-closure bugs with WebSockets?**
The socket's callback calls `handler.current`, a ref updated on each render, so it always uses the latest handler without reconnecting.

**24. What would you do differently / next?**
Priority aging, OpenTelemetry tracing, Prometheus endpoint, per-type concurrency limits, RBAC/API keys.

**25. What was the hardest bug or design problem?**
Good answers from this codebase: (a) making idempotent insert race-free (the unique constraint fires at `flush`, not `commit`, so the whole unit must sit inside the `try`); (b) preventing zombie workers from overwriting reclaimed jobs (fencing); (c) thread-safe publishing from request threads to the event loop.

**26. How does a chain avoid running a job before its parents finish, and what races exist?**
A job with unfinished parents is stored as `waiting`. When a job finishes, the same transaction promotes children whose parents all succeeded (or cancels the descendants if one is dead). The race: the parent finishes between "I saw it running" and "I inserted the child", so nothing promotes the child. I lock the parent rows (`FOR UPDATE`) on PostgreSQL and re-check after the insert on SQLite.

**27. How do you make a schedule fire exactly once with several processes?**
Compare-and-swap: `UPDATE schedules SET next_run_at = :new WHERE id = :id AND next_run_at = :old`. Only one process sees `rowcount = 1` and creates the job; the job also has a per-slot idempotency key (`sched:<id>:<slot>`), so even a duplicate attempt cannot create two jobs.

**28. What if the server was down for an hour?**
Misfire policy: run once, then continue from now. Replaying every missed slot would flood the queue. And if the previous run is still going, the next is skipped and counted unless `allow_overlap` is on.

**29. How do events from a worker in another process reach the browser?**
PostgreSQL `NOTIFY` with only the job id (payload limit 8 KB, best effort); the API process reads the row and pushes it through its WebSocket hub. A process ignores its own notifications through an instance id, and the UI reloads state on reconnect, so a lost notification is self-healing.

**30. Why did separate processes make it faster?**
Python's GIL: API handling and worker code in one process share one interpreter lock. Separate processes use separate cores. Measured: 64 to 122 jobs/s on PostgreSQL on 2 vCPUs.

**31. Where did the load-test numbers come from, and how far can you trust them?**
`backend/scripts/loadtest.py` against a real API with 2 worker processes on a shared 2-vCPU machine, no network latency, trivial jobs. They show the relative effect of the architecture, not production capacity.

## Honest limitations (say them first, interviewers like it)
Strict priority (no aging); in-memory rate limiter (per API process); cooperative cancellation only; `LISTEN/NOTIFY` is best effort (backed by polling and reload-on-reconnect); cron is UTC only; the Docker files were not run in the build environment; the benchmark is from a small shared machine. Each has a named fix in `ARCHITECTURE.md`.

Also be ready to say how you built it: you can explain every design choice above and run the project yourself, and AI tools helped write the code.

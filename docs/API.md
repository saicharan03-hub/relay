# API reference

Base URL: `http://localhost:8000`. Interactive Swagger UI: `/docs`. All `/api/*` routes except register, login and health need `Authorization: Bearer <token>`.

Error shape: `{"detail": "message"}` or, for validation, `{"detail": [{"field": "seconds", "message": "..."}]}`.

## Auth

| Method & path | Body | Success | Errors |
|---|---|---|---|
| `POST /api/auth/register` | `{email, password(≥8)}` | `201 {token, user}` | `409` email exists · `422` invalid |
| `POST /api/auth/login` | `{email, password}` | `200 {token, user}` | `401` incorrect email or password |
| `GET /api/auth/me` | – | `200 {id, email}` | `401` |

## Jobs

### `POST /api/jobs`
Headers: optional `Idempotency-Key: <string ≤128>`.
```json
{ "type": "flaky", "payload": {"fail_rate": 0.6, "work_seconds": 0.5}, "priority": 5, "max_attempts": 3, "delay_seconds": 0 }
```
- `depends_on` (optional): up to 10 ids of your own existing jobs. The job starts as `waiting` and is queued when all of them have succeeded. `422` unknown/foreign id; `409` if a dependency is already `dead` or `cancelled`.
- `201` new job · `200` + `Idempotent-Replay: true` when the key was already used · `422` unknown type or invalid payload · `429` + `Retry-After`.
- `priority` 1–10, `max_attempts` 1–8, `delay_seconds` 0–3600.

Response (job object):
```json
{ "id": "…32 hex…", "type": "flaky", "payload": {…}, "priority": 5, "status": "queued", "attempts": 0, "max_attempts": 3,
  "depends_on": [], "schedule_id": null,
  "run_at": "2026-11-07T10:00:00.000Z", "created_at": "…", "started_at": null, "finished_at": null,
  "duration_ms": null, "result": null, "error": null, "worker": null, "cancel_requested": false }
```

### `GET /api/jobs`
Query: `status` (waiting|queued|running|retrying|succeeded|dead|cancelled), `type`, `q` (matches id/type/error), `limit` (1–100, default 25), `cursor`.
Returns `{"items": [job…], "next_cursor": "…" | null}` newest first. Pass `next_cursor` back as `cursor` for the next page. Invalid status → `422`, invalid cursor → `400`.

### `GET /api/jobs/{id}`
Job plus `events: [{at, kind, message}]`. `404` if missing or not yours.

### `POST /api/jobs/{id}/cancel`
Waiting/queued/retrying → `cancelled` immediately (jobs waiting on it are cancelled too). Running → sets `cancel_requested`; the worker stops at its next checkpoint. `409` if already finished.

### `POST /api/jobs/{id}/retry`
Only `dead` or `cancelled` jobs; resets attempts and re-queues (or `waiting`, if its upstream jobs have not finished). `409` otherwise, or while an upstream job is itself dead or cancelled.

### `DELETE /api/jobs`
Deletes all of your finished jobs (`succeeded`, `dead`, `cancelled`). Returns `{"deleted": n}`.

### `POST /api/demo/burst`
`{"count": 1–60}` creates a mix of jobs. Returns `{"created": n, "ids": […]}`.

### `POST /api/demo/pipeline`
Creates a four-job diamond (fetch → two parallel steps → merge) so chains can be seen without typing. Returns `{"created": 4, "ids": [...]}`.

### `GET /api/job-types`
Catalogue used to build forms: `[{name, title, description, fields:[{name,label,type,default,min,max,step}]}]`.

## Schedules

A schedule is a job template plus *either* `interval_seconds` (5 to 604800) *or* a 5-field `cron` expression (UTC). Each due time creates an ordinary job (`schedule_id` is set on it).

| Method & path | Body / query | Success | Errors |
|---|---|---|---|
| `GET /api/schedules/preview?cron=…&count=5` | cron, count 1–10 | `200 {"next": [iso…]}` | `422` with the reason (e.g. "minute: 61 is outside 0-59") |
| `GET /api/schedules` | – | `200 [schedule…]` | – |
| `POST /api/schedules` | `{name, type, payload, priority, max_attempts, interval_seconds | cron, allow_overlap}` | `201 schedule` | `422` both/neither of interval and cron, bad cron, bad payload · `409` more than 20 schedules · `429` |
| `PATCH /api/schedules/{id}` | `{enabled?, name?, allow_overlap?}` | `200 schedule` (resuming restarts from now) | `404` |
| `DELETE /api/schedules/{id}` | – | `200` | `404` |
| `POST /api/schedules/{id}/run` | – | `201 job` (does not move `next_run_at`) | `404` · `429` |

Schedule object: `{id, name, type, payload, priority, max_attempts, kind: "interval"|"cron", interval_seconds, cron, enabled, allow_overlap, next_run_at, last_run_at, last_job_id, run_count, skipped_count, created_at}`.
Policies: a run missed while the server was down fires **once**, then the schedule continues from now; if the previous job is still active the run is **skipped** (`skipped_count`) unless `allow_overlap` is true.

## Metrics

### `GET /api/metrics?minutes=30` (5–120)
```json
{ "counts": {"waiting":0,"queued":0,"running":1,"retrying":0,"succeeded":21,"dead":2,"cancelled":0},
  "queue_depth": 1, "running": 1, "total": 24, "success_rate": 91.3,
  "latency_ms": {"p50": 600.0, "p95": 3200.0, "p99": 3600.0},
  "throughput_per_min": 0.77,
  "series": [{"t": "2026-11-07T10:12:00.000Z", "succeeded": 0, "failed": 0}, …],
  "window_minutes": 30,
  "pool": {"workers": 4, "busy": 1, "processed": 31, "uptime_s": 120.4,
           "instance": "a1b2c3", "database": "postgresql", "embedded": true},
  "connections": 1 }
```

## Health
`GET /api/health` → `{"status":"ok","version":"1.0.0","workers":{…}}` (`embedded: false` when the API runs without workers) (no auth; used by the Docker health check).

## WebSocket `GET /ws?token=<JWT>`
Invalid token → closed with code `4401`. Messages from server (JSON):

| `type` | Payload | When |
|---|---|---|
| `hello` | `{version}` | right after connect |
| `job` | `{job: <job object>}` | on every state change of one of *your* jobs |
| `ping` | – | after 20 s of silence |

With several processes, events reach the socket no matter which process ran the job (see `ARCHITECTURE.md` §12).

The client may send any text (the dashboard sends `"ping"` every 20 s); it is only used to detect disconnects.

## Response headers worth knowing
`X-Request-Time-ms` (server timing), `Retry-After` (429), `Idempotent-Replay`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`.

## curl example
```bash
TOKEN=$(curl -s -X POST localhost:8000/api/auth/register -H 'content-type: application/json' \
        -d '{"email":"me@example.com","password":"correct-horse-battery"}' | python -c 'import sys,json;print(json.load(sys.stdin)["token"])')
curl -s -X POST localhost:8000/api/jobs -H "authorization: Bearer $TOKEN" -H 'content-type: application/json' \
     -H 'idempotency-key: demo-1' -d '{"type":"prime_count","payload":{"limit":1000000},"priority":8}'
```

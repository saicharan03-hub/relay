from __future__ import annotations

import base64
import random
from datetime import timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError

from .. import metrics
from ..db import iso, utcnow
from ..deps import current_user, get_db, rate_limited
from ..events import record
from ..handlers import REGISTRY, catalog, validate_payload
from ..models import CLAIMABLE, FINAL, STATUSES, Job, JobDep, User
from ..workflow import MAX_DEPENDENCIES, initial_state, on_finished, recheck
from ..schemas import BurstRequest, JobCreate

router = APIRouter(prefix="/api", tags=["jobs"])


def _own_job(db, user: User, job_id: str) -> Job:
    job = db.get(Job, job_id)
    if job is None or job.user_id != user.id:        # same 404 for "missing" and "not yours": no information leak
        raise HTTPException(404, "job not found")
    return job


def _enqueue(request: Request, db, user: User, body: JobCreate, idem: str | None) -> tuple[Job, bool]:
    if body.type not in REGISTRY:
        raise HTTPException(422, f"unknown job type '{body.type}'. Known: {', '.join(REGISTRY)}")
    try:
        payload = validate_payload(body.type, body.payload)
    except ValidationError as e:
        raise HTTPException(422, [{"field": ".".join(map(str, x["loc"])), "message": x["msg"]} for x in e.errors()])
    deps = list(dict.fromkeys(body.depends_on))                  # de-duplicate, keep order
    if len(deps) > MAX_DEPENDENCIES:
        raise HTTPException(422, f"a job can depend on at most {MAX_DEPENDENCIES} jobs")
    if deps:
        owned = set(db.execute(select(Job.id).where(Job.user_id == user.id, Job.id.in_(deps))).scalars())
        missing = [d for d in deps if d not in owned]
        if missing:                                              # same answer for "missing" and "not yours"
            raise HTTPException(422, f"unknown dependency: {missing[0]}")
    try:
        state = initial_state(db, deps)
    except ValueError as e:
        raise HTTPException(409, str(e))
    job = Job(user_id=user.id, type=body.type, payload=payload, priority=body.priority, max_attempts=body.max_attempts,
              run_at=utcnow() + timedelta(seconds=body.delay_seconds), idempotency_key=idem, status=state,
              dependencies=[JobDep(depends_on_id=d) for d in deps])
    try:
        db.add(job)
        db.flush()                      # the unique (user_id, idempotency_key) constraint fires here
        try:
            recheck(db, job, deps)      # an upstream job may have finished while we were deciding
        except ValueError as e:
            db.rollback()
            raise HTTPException(409, str(e))
        state = job.status
        note = f"priority {job.priority}" + (f", delayed {body.delay_seconds:g}s" if body.delay_seconds else "")
        if state == "waiting":
            note += f"; waiting for {len(deps)} job{'s' if len(deps) != 1 else ''} to succeed"
        record(db, job, "waiting" if state == "waiting" else "queued", note)
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.execute(select(Job).where(Job.user_id == user.id, Job.idempotency_key == idem)).scalar() if idem else None
        if existing is None:
            raise
        return existing, True
    request.app.state.pool.publish(job)
    if state == "queued":
        request.app.state.pool.wake()
    return job, False


@router.get("/job-types")
def job_types(_: User = Depends(current_user)):
    return catalog()


@router.post("/jobs", status_code=201)
def create_job(body: JobCreate, request: Request, response: Response, user: User = Depends(rate_limited), db=Depends(get_db),
               idempotency_key: str | None = Header(default=None, max_length=128)):
    job, replay = _enqueue(request, db, user, body, idempotency_key)
    if replay:
        response.status_code = 200
        response.headers["Idempotent-Replay"] = "true"
    return job.to_dict()


@router.post("/demo/burst", status_code=201)
def burst(body: BurstRequest, request: Request, user: User = Depends(rate_limited), db=Depends(get_db)):
    """Creates a realistic mix of jobs in one call so the dashboard has something to show."""
    recipes = [
        ("sleep", lambda: {"seconds": round(random.uniform(0.5, 4), 1)}, 5),
        ("prime_count", lambda: {"limit": random.choice([200_000, 500_000, 1_000_000])}, 5),
        ("hash_pow", lambda: {"difficulty": random.choice([3, 4, 4, 5]), "data": f"demo-{random.randint(1, 9999)}"}, 6),
        ("flaky", lambda: {"fail_rate": random.choice([0.3, 0.6, 0.9]), "work_seconds": 0.6}, 4),
        ("word_stats", lambda: {"text": "relay moves jobs from the queue to the workers and tells the dashboard live"}, 3),
    ]
    created = []
    for _ in range(body.count):
        name, make, prio = random.choice(recipes)
        job, _ = _enqueue(request, db, user, JobCreate(type=name, payload=make(), priority=max(1, min(10, prio + random.randint(-2, 3)))), None)
        created.append(job.id)
    return {"created": len(created), "ids": created}


@router.post("/demo/pipeline", status_code=201)
def pipeline(request: Request, user: User = Depends(rate_limited), db=Depends(get_db)):
    """A diamond-shaped chain: fetch -> (crunch, hash) -> report. Shows `waiting` jobs unlocking one by one."""
    def add(name: str, type_: str, payload: dict, deps: list[str], prio: int = 6) -> str:
        job, _ = _enqueue(request, db, user, JobCreate(type=type_, payload=payload, priority=prio, depends_on=deps), None)
        return job.id
    fetch = add("fetch", "sleep", {"seconds": 1.5}, [])
    crunch = add("crunch", "prime_count", {"limit": 1_000_000}, [fetch])
    mine = add("hash", "hash_pow", {"difficulty": 4, "data": "pipeline"}, [fetch])
    report = add("report", "word_stats", {"text": "the report waits for both the crunch and the hash to finish"}, [crunch, mine])
    return {"created": 4, "ids": [fetch, crunch, mine, report]}


def _cursor_encode(job: Job) -> str:
    return base64.urlsafe_b64encode(f"{iso(job.created_at)}|{job.id}".encode()).decode()


def _cursor_decode(token: str):
    from datetime import datetime
    try:
        ts, jid = base64.urlsafe_b64decode(token.encode()).decode().split("|")
        return datetime.fromisoformat(ts.rstrip("Z")), jid
    except Exception:
        raise HTTPException(400, "invalid cursor")


@router.get("/jobs")
def list_jobs(user: User = Depends(current_user), db=Depends(get_db),
              status: str | None = Query(None), type: str | None = Query(None), q: str | None = Query(None, max_length=64),
              limit: int = Query(25, ge=1, le=100), cursor: str | None = None):
    """Keyset (cursor) pagination: stable under inserts and O(log n) at any depth, unlike OFFSET."""
    stmt = select(Job).where(Job.user_id == user.id)
    if status:
        if status not in STATUSES:
            raise HTTPException(422, f"status must be one of {', '.join(STATUSES)}")
        stmt = stmt.where(Job.status == status)
    if type:
        stmt = stmt.where(Job.type == type)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Job.id.like(like), Job.type.like(like), Job.error.like(like)))
    if cursor:
        ts, jid = _cursor_decode(cursor)
        stmt = stmt.where(or_(Job.created_at < ts, and_(Job.created_at == ts, Job.id < jid)))
    rows = db.execute(stmt.order_by(Job.created_at.desc(), Job.id.desc()).limit(limit + 1)).scalars().all()
    page = rows[:limit]
    return {"items": [j.to_dict() for j in page], "next_cursor": _cursor_encode(page[-1]) if len(rows) > limit else None}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, user: User = Depends(current_user), db=Depends(get_db)):
    return _own_job(db, user, job_id).to_dict(with_events=True)


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, request: Request, user: User = Depends(current_user), db=Depends(get_db)):
    job = _own_job(db, user, job_id)
    if job.status in FINAL:
        raise HTTPException(409, f"job is already {job.status}")
    others: list[Job] = []
    if job.status in (*CLAIMABLE, "waiting"):
        job.status, job.finished_at = "cancelled", utcnow()
        record(db, job, "cancelled", "cancelled before it started")
        others = on_finished(db, job)                  # jobs chained after this one can never run now: cancel them too
    else:                                              # running: ask the worker to stop at its next checkpoint
        job.cancel_requested = True
        record(db, job, "cancel_requested", "waiting for the worker to stop")
    db.commit()
    for j in (job, *others):
        request.app.state.pool.publish(j)
    return job.to_dict(with_events=True)


@router.post("/jobs/{job_id}/retry")
def retry_job(job_id: str, request: Request, user: User = Depends(current_user), db=Depends(get_db)):
    job = _own_job(db, user, job_id)
    if job.status not in ("dead", "cancelled"):
        raise HTTPException(409, "only dead or cancelled jobs can be retried")
    try:
        state = initial_state(db, [d.depends_on_id for d in job.dependencies])
    except ValueError:
        raise HTTPException(409, "an upstream job in this chain failed: retry that one first")
    job.status, job.attempts, job.error, job.result = state, 0, None, None
    job.finished_at, job.duration_ms, job.cancel_requested, job.run_at = None, None, False, utcnow()
    db.flush()
    try:
        recheck(db, job, [d.depends_on_id for d in job.dependencies])
    except ValueError:
        db.rollback()
        raise HTTPException(409, "an upstream job in this chain failed: retry that one first")
    state = job.status
    record(db, job, state, "manually retried" + ("" if state == "queued" else ", waiting for its dependencies"))
    db.commit()
    request.app.state.pool.publish(job)
    request.app.state.pool.wake()
    return job.to_dict(with_events=True)


@router.delete("/jobs", status_code=200)
def clear_finished(user: User = Depends(current_user), db=Depends(get_db)):
    from sqlalchemy import delete
    res = db.execute(delete(Job).where(Job.user_id == user.id, Job.status.in_(FINAL)))
    db.commit()
    return {"deleted": res.rowcount}


@router.get("/metrics")
def get_metrics(request: Request, user: User = Depends(current_user), db=Depends(get_db),
                minutes: int = Query(30, ge=5, le=120)):
    data = metrics.compute(db, user.id, minutes)
    data["pool"] = request.app.state.pool.stats()
    data["connections"] = request.app.state.hub.connection_count()
    return data

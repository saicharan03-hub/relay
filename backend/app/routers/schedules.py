from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import ValidationError
from sqlalchemy import func, select

from ..cron import CronError, next_after, validate
from ..db import iso, utcnow
from ..deps import current_user, get_db, rate_limited
from ..handlers import REGISTRY, validate_payload
from ..models import Schedule, User
from ..scheduler import MIN_INTERVAL_SECONDS, compute_next, spawn_job
from ..schemas import ScheduleCreate, ScheduleUpdate

router = APIRouter(prefix="/api/schedules", tags=["schedules"])
MAX_SCHEDULES = 20


def _own(db, user: User, schedule_id: str) -> Schedule:
    s = db.get(Schedule, schedule_id)
    if s is None or s.user_id != user.id:
        raise HTTPException(404, "schedule not found")
    return s


@router.get("/preview")
def preview(cron: str = Query(..., max_length=64), count: int = Query(5, ge=1, le=10), _: User = Depends(current_user)):
    """The next fire times of a cron expression, so the UI can show what 'every weekday at 9' means."""
    try:
        validate(cron)
        t, out = utcnow(), []
        for _ in range(count):
            t = next_after(cron, t)
            out.append(iso(t))
    except CronError as e:
        raise HTTPException(422, str(e))
    return {"next": out}


@router.get("")
def list_schedules(user: User = Depends(current_user), db=Depends(get_db)):
    rows = db.execute(select(Schedule).where(Schedule.user_id == user.id).order_by(Schedule.created_at.desc())).scalars()
    return {"items": [s.to_dict() for s in rows]}


@router.post("", status_code=201)
def create_schedule(body: ScheduleCreate, user: User = Depends(rate_limited), db=Depends(get_db)):
    if body.type not in REGISTRY:
        raise HTTPException(422, f"unknown job type '{body.type}'. Known: {', '.join(REGISTRY)}")
    try:
        payload = validate_payload(body.type, body.payload)
    except ValidationError as e:
        raise HTTPException(422, [{"field": ".".join(map(str, x["loc"])), "message": x["msg"]} for x in e.errors()])
    if body.cron:
        try:
            validate(body.cron)
        except CronError as e:
            raise HTTPException(422, f"invalid cron expression: {e}")
    if db.execute(select(func.count()).select_from(Schedule).where(Schedule.user_id == user.id)).scalar() >= MAX_SCHEDULES:
        raise HTTPException(409, f"you can have at most {MAX_SCHEDULES} schedules")
    s = Schedule(user_id=user.id, name=body.name.strip(), type=body.type, payload=payload, priority=body.priority,
                 max_attempts=body.max_attempts, kind="cron" if body.cron else "interval", cron=body.cron,
                 interval_seconds=body.interval_seconds, allow_overlap=body.allow_overlap, next_run_at=utcnow())
    s.next_run_at = compute_next(s, utcnow())
    db.add(s)
    db.commit()
    return s.to_dict()


@router.patch("/{schedule_id}")
def update_schedule(schedule_id: str, body: ScheduleUpdate, user: User = Depends(current_user), db=Depends(get_db)):
    s = _own(db, user, schedule_id)
    if body.name is not None:
        s.name = body.name.strip()
    if body.enabled is not None:
        if body.enabled and not s.enabled:
            s.next_run_at = compute_next(s, utcnow())        # resume from now: a paused schedule does not "catch up"
        s.enabled = body.enabled
    db.commit()
    return s.to_dict()


@router.delete("/{schedule_id}")
def delete_schedule(schedule_id: str, user: User = Depends(current_user), db=Depends(get_db)):
    s = _own(db, user, schedule_id)
    db.delete(s)
    db.commit()
    return {"deleted": 1}


@router.post("/{schedule_id}/run", status_code=201)
def run_now(schedule_id: str, request: Request, user: User = Depends(rate_limited), db=Depends(get_db)):
    """Fire the schedule immediately without changing its normal timetable."""
    s = _own(db, user, schedule_id)
    job = spawn_job(db, s, None)
    s.last_run_at, s.last_job_id, s.run_count = utcnow(), job.id, s.run_count + 1
    db.commit()
    request.app.state.pool.publish(job)
    request.app.state.pool.wake()
    return job.to_dict()

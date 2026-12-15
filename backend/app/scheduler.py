"""Recurring jobs. A `Schedule` is a template; this module turns due schedules into ordinary jobs.

Exactly-once firing, even with several worker processes:
  1. compare-and-swap: `UPDATE schedules SET next_run_at = <new> WHERE id = ? AND next_run_at = <old>`
     only one process sees rowcount == 1, so only one process fires that slot;
  2. the job it creates carries the idempotency key `sched:<id>:<slot time>`, so a second attempt would hit the
     unique constraint and be rejected: belt and braces.

Misfire policy: if the server was down for hours, a schedule fires ONCE when it comes back and then continues from
"now". It does not replay every missed run (a catch-up storm would be worse than a gap).
Overlap policy: unless `allow_overlap` is set, a run is skipped while the previous run is still unfinished.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import select, update

from .cron import next_after
from .db import utcnow
from .events import record
from .models import FINAL, Job, Schedule

log = logging.getLogger("relay.scheduler")
MIN_INTERVAL_SECONDS = 5


def compute_next(s: Schedule, after: datetime) -> datetime:
    if s.kind == "cron":
        return next_after(s.cron or "", after)
    return after + timedelta(seconds=s.interval_seconds or MIN_INTERVAL_SECONDS)


def spawn_job(db, s: Schedule, key: str) -> Job:
    job = Job(user_id=s.user_id, type=s.type, payload=s.payload, priority=s.priority, max_attempts=s.max_attempts,
              run_at=utcnow(), idempotency_key=key, schedule_id=s.id)
    db.add(job)
    db.flush()
    record(db, job, "queued", f"fired by schedule '{s.name}'")
    return job


def fire_due(session_factory, limit: int = 50) -> list[Job]:
    """Fire every schedule whose time has come. Returns the jobs created (so the caller can publish them)."""
    now = utcnow()
    fired: list[Job] = []
    with session_factory() as db:
        due = db.execute(select(Schedule).where(Schedule.enabled.is_(True), Schedule.next_run_at <= now)
                         .order_by(Schedule.next_run_at).limit(limit)).scalars().all()
        for s in due:
            slot = s.next_run_at
            try:
                new_next = compute_next(s, now)               # from NOW, not from the slot: missed runs are skipped
            except Exception:
                log.exception("schedule %s has an unusable expression; disabling it", s.id)
                s.enabled = False
                continue
            cas = db.execute(update(Schedule).where(Schedule.id == s.id, Schedule.next_run_at == slot)
                             .values(next_run_at=new_next).execution_options(synchronize_session=False))
            if cas.rowcount != 1:
                continue                                      # another process fired this slot first
            if not s.allow_overlap and s.last_job_id:
                previous = db.get(Job, s.last_job_id)
                if previous is not None and previous.status not in FINAL:
                    db.execute(update(Schedule).where(Schedule.id == s.id).values(skipped_count=Schedule.skipped_count + 1))
                    continue
            job = spawn_job(db, s, f"sched:{s.id}:{slot.isoformat()}")
            db.execute(update(Schedule).where(Schedule.id == s.id)
                       .values(last_run_at=now, last_job_id=job.id, run_count=Schedule.run_count + 1))
            fired.append(job)
        db.commit()
        for j in fired:
            db.refresh(j)
    return fired

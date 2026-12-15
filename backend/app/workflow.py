"""Job chains. A job may depend on other jobs and stays `waiting` until all of them have succeeded.

The functions here run INSIDE the transaction that finishes a job, so a job and the dependents it unlocks (or
cancels) change state atomically. Each returns the other jobs it touched so the caller can publish them.

Race on PostgreSQL: if two upstream jobs finish at the same moment in different processes, each transaction could
decide "the other one is not done yet" and the dependent would wait forever. We lock the dependent row first
(SELECT ... FOR UPDATE) and check afterwards; the second transaction then waits for the first to commit and sees it.
SQLite serialises writers anyway, so there the lock is a no-op.
"""
from __future__ import annotations

from sqlalchemy import select

from .db import utcnow
from .events import record
from .models import FINAL, Job, JobDep

MAX_DEPENDENCIES = 10


def dependents_of(db, job_id: str, lock: bool = False) -> list[Job]:
    stmt = select(Job).join(JobDep, JobDep.job_id == Job.id).where(JobDep.depends_on_id == job_id, Job.status == "waiting")
    if lock:
        stmt = stmt.with_for_update()
    return list(db.execute(stmt).scalars().unique())


def _all_succeeded(db, job_id: str) -> bool:
    statuses = db.execute(select(Job.status).join(JobDep, JobDep.depends_on_id == Job.id).where(JobDep.job_id == job_id)).scalars().all()
    return all(s == "succeeded" for s in statuses)


def on_finished(db, job: Job) -> list[Job]:
    """Call when `job` reached a final status. Promotes its dependents on success, cancels them otherwise."""
    db.flush()                       # sessions here do not autoflush: queries below must see the new status
    changed: list[Job] = []
    if job.status == "succeeded":
        for dep in dependents_of(db, job.id, lock=True):
            if dep.status == "waiting" and _all_succeeded(db, dep.id):
                dep.status, dep.run_at = "queued", max(dep.run_at, utcnow())
                record(db, dep, "queued", "all dependencies succeeded")
                changed.append(dep)
    elif job.status in ("dead", "cancelled"):
        frontier = [job]
        while frontier:
            current = frontier.pop()
            for dep in dependents_of(db, current.id, lock=True):
                dep.status, dep.finished_at = "cancelled", utcnow()
                dep.error = f"upstream job {current.id[:8]} ended as {current.status}"
                record(db, dep, "cancelled", dep.error)
                changed.append(dep)
                frontier.append(dep)                 # cancelling it may cancel what waits on it, and so on
            db.flush()
    return changed


def initial_state(db, dependency_ids: list[str], lock: bool = True) -> str:
    """`queued` when every dependency already succeeded, else `waiting`. Raises ValueError if one cannot succeed.

    With `lock`, the upstream rows are locked FOR UPDATE first (PostgreSQL), so an upstream job cannot finish in the
    gap between this check and the moment the dependent job is committed: its finishing transaction would wait for
    ours, and then find the new dependent."""
    if not dependency_ids:
        return "queued"
    if lock:
        db.execute(select(Job.id).where(Job.id.in_(dependency_ids)).with_for_update()).all()
    statuses = db.execute(select(Job.id, Job.status).where(Job.id.in_(dependency_ids))).all()
    for jid, status in statuses:
        if status in ("dead", "cancelled"):
            raise ValueError(f"dependency {jid[:8]} is {status}, so this job could never run")
    return "queued" if all(s == "succeeded" for _, s in statuses) else "waiting"


def recheck(db, job: Job, dependency_ids: list[str]) -> None:
    """Call right AFTER the job row was flushed. SQLite takes its single write lock at that flush, so from here no
    upstream job can finish unseen; if one finished while we were deciding, promote now instead of waiting forever."""
    if job.status == "waiting" and initial_state(db, dependency_ids, lock=False) == "queued":
        job.status = "queued"


__all__ = ["on_finished", "initial_state", "recheck", "MAX_DEPENDENCIES", "FINAL"]

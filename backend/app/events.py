"""Small helpers that record a job event and notify listeners in one place."""
from __future__ import annotations

from .db import utcnow
from .models import Job, JobEvent


def record(db, job: Job, kind: str, message: str = "") -> None:
    db.add(JobEvent(job_id=job.id, kind=kind, message=message, at=utcnow()))

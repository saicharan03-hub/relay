"""ORM models. Three tables: users, jobs, job_events (an append-only audit trail)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, iso, utcnow

# Job lifecycle:
#   waiting -> queued          (a chained job waits until every job it depends on has succeeded)
#   queued -> running -> succeeded
#                    \-> retrying -> running ...   (failure with attempts left, waits for its backoff)
#                    \-> dead                       (attempts exhausted: the dead-letter queue)
#   waiting/queued/retrying/running -> cancelled   (cancelling or killing a job cancels what was waiting on it)
STATUSES = ("waiting", "queued", "running", "retrying", "succeeded", "dead", "cancelled")
CLAIMABLE = ("queued", "retrying")
FINAL = ("succeeded", "dead", "cancelled")


def new_id() -> str:
    return uuid.uuid4().hex


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_job_idempotency"),
        # the claim query filters on status/run_at and orders by priority: this index serves it
        Index("ix_jobs_claim", "status", "run_at", "priority"),
        Index("ix_jobs_user_created", "user_id", "created_at", "id"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    priority: Mapped[int] = mapped_column(Integer, default=5)            # 1 (low) .. 10 (urgent)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    run_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)    # not before (delays + backoff)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    worker: Mapped[str | None] = mapped_column(String(32), nullable=True)
    schedule_id: Mapped[str | None] = mapped_column(ForeignKey("schedules.id", ondelete="SET NULL"), nullable=True, index=True)

    # chain edges: this job waits for every job listed here (a DAG: edges only ever point at older jobs)
    dependencies: Mapped[list["JobDep"]] = relationship(
        foreign_keys="JobDep.job_id", cascade="all, delete-orphan", lazy="selectin")
    events: Mapped[list["JobEvent"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="JobEvent.id")

    def to_dict(self, with_events: bool = False) -> dict:
        d = {
            "id": self.id, "type": self.type, "payload": self.payload, "priority": self.priority,
            "status": self.status, "attempts": self.attempts, "max_attempts": self.max_attempts,
            "run_at": iso(self.run_at), "created_at": iso(self.created_at),
            "started_at": iso(self.started_at), "finished_at": iso(self.finished_at),
            "duration_ms": self.duration_ms, "result": self.result, "error": self.error,
            "worker": self.worker, "cancel_requested": self.cancel_requested,
            "depends_on": sorted(d.depends_on_id for d in self.dependencies), "schedule_id": self.schedule_id,
        }
        if with_events:
            d["events"] = [e.to_dict() for e in self.events]
        return d


class JobEvent(Base):
    __tablename__ = "job_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    kind: Mapped[str] = mapped_column(String(24))
    message: Mapped[str] = mapped_column(Text, default="")
    job: Mapped[Job] = relationship(back_populates="events")

    def to_dict(self) -> dict:
        return {"at": iso(self.at), "kind": self.kind, "message": self.message}


class JobDep(Base):
    """One edge of a job chain: `job_id` may only start after `depends_on_id` has succeeded."""
    __tablename__ = "job_deps"
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    depends_on_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True, index=True)


class Schedule(Base):
    """A recurring job template. A scheduler loop turns it into ordinary jobs when `next_run_at` passes."""
    __tablename__ = "schedules"
    __table_args__ = (Index("ix_schedules_due", "enabled", "next_run_at"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    priority: Mapped[int] = mapped_column(Integer, default=5)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    kind: Mapped[str] = mapped_column(String(10))                      # "interval" | "cron"
    interval_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cron: Mapped[str | None] = mapped_column(String(64), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    allow_overlap: Mapped[bool] = mapped_column(Boolean, default=False)
    next_run_at: Mapped[datetime] = mapped_column(DateTime)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_job_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    run_count: Mapped[int] = mapped_column(Integer, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "type": self.type, "payload": self.payload, "priority": self.priority,
            "max_attempts": self.max_attempts, "kind": self.kind, "interval_seconds": self.interval_seconds,
            "cron": self.cron, "enabled": self.enabled, "allow_overlap": self.allow_overlap,
            "next_run_at": iso(self.next_run_at), "last_run_at": iso(self.last_run_at), "last_job_id": self.last_job_id,
            "run_count": self.run_count, "skipped_count": self.skipped_count, "created_at": iso(self.created_at),
        }

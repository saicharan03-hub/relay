"""The queue engine: an asyncio worker pool on top of a database-backed queue.

Guarantees (see docs/ARCHITECTURE.md):
  * at-least-once delivery  - a job is only marked finished after its handler returns; crashes make it run again
  * no double claiming      - one atomic UPDATE ... RETURNING claims a job
  * priority + delay        - highest priority first, never before `run_at`
  * retries                 - exponential backoff with full jitter, then the dead-letter queue
  * crash recovery          - heartbeats + a reaper return orphaned jobs to the queue
  * fencing                 - a zombie worker can not overwrite a job that was already reclaimed
  * chains                  - a job waits for its dependencies; finishing a job promotes or cancels its dependents
  * schedules               - a scheduler loop turns due recurring templates into jobs, exactly once
  * many processes          - on PostgreSQL the claim uses FOR UPDATE SKIP LOCKED and processes talk via NOTIFY
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
import uuid
from datetime import timedelta

from sqlalchemy import select, update

from .config import Settings
from .db import utcnow
from .events import record
from .handlers import REGISTRY, JobCancelled, JobContext
from .hub import Hub
from .models import CLAIMABLE, FINAL, Job
from .scheduler import fire_due
from .workflow import on_finished

log = logging.getLogger("relay.engine")


def backoff_delay(attempt: int, base: float, cap: float, rng=random.random) -> float:
    """Exponential backoff with FULL jitter: random between 0 and min(cap, base * 2^(attempt-1)).

    Jitter stops a burst of failures from retrying at the same instant (the thundering herd)."""
    return rng() * min(cap, base * (2 ** max(0, attempt - 1)))


class WorkerPool:
    def __init__(self, settings: Settings, session_factory, hub: Hub):
        self.s, self.sf, self.hub = settings, session_factory, hub
        self._tasks: list[asyncio.Task] = []
        self._wake: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self.busy = 0
        self.processed = 0
        self.started_at = time.time()
        self.instance = uuid.uuid4().hex[:6]               # names this process; worker ids are "<instance>-w1", ...
        self.bridge = None                                 # PgBridge on PostgreSQL, else None
        self.is_postgres = settings.database_url.startswith("postgres")

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._wake = asyncio.Event()
        self.hub.bind_loop(self._loop)
        if not self.is_postgres:
            # one process owns a SQLite file, so on boot every "running" job is certainly orphaned: recover instantly.
            # With PostgreSQL other processes may be alive and running jobs, so we wait for the heartbeat timeout.
            await asyncio.to_thread(self.reap, True)
        for i in range(self.s.workers):
            self._tasks.append(asyncio.create_task(self._worker(f"{self.instance}-w{i + 1}")))
        self._tasks.append(asyncio.create_task(self._reaper()))
        self._tasks.append(asyncio.create_task(self._scheduler()))
        log.info("worker pool started with %d workers", self.s.workers)

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    def wake(self) -> None:
        """Called after an enqueue. Thread-safe, because API handlers run in a thread pool."""
        self.wake_local()
        if self.bridge:
            self.bridge.send_wake()                        # idle workers in OTHER processes wake up too

    def wake_local(self) -> None:
        if self._loop and self._wake:
            self._loop.call_soon_threadsafe(self._wake.set)

    # ------------------------------------------------------------------ publishing
    def publish(self, job: Job) -> None:
        self.hub.publish(job.user_id, {"type": "job", "job": job.to_dict()})
        if self.bridge:
            self.bridge.send_event(job.user_id, job.id)

    def publish_remote(self, user_id: str, job_id: str) -> None:
        """A job changed in another process: read it and push it to this process's WebSocket clients."""
        if not self.hub.has_subscribers(user_id):
            return
        with self.sf() as db:
            job = db.get(Job, job_id)
            if job is not None:
                self.hub.publish(user_id, {"type": "job", "job": job.to_dict()})

    # ------------------------------------------------------------------ claiming
    def claim(self, worker_id: str):
        """Atomically take the best runnable job. No two workers can ever take the same one.

        SQLite: one `UPDATE ... WHERE id = (SELECT ...) RETURNING id` statement (writers are serialised anyway).
        PostgreSQL: `SELECT ... FOR UPDATE SKIP LOCKED` - rows another worker has locked are skipped instead of
        waited for, so many workers in many processes pull from the same queue without blocking each other."""
        now = utcnow()
        runnable = (Job.status.in_(CLAIMABLE), Job.run_at <= now)
        order = (Job.priority.desc(), Job.run_at.asc(), Job.created_at.asc())
        with self.sf() as db:
            if self.is_postgres:
                job = db.execute(select(Job).where(*runnable).order_by(*order).limit(1)
                                 .with_for_update(skip_locked=True)).scalars().first()
                if job is None:
                    return None
                job.status, job.attempts, job.started_at, job.heartbeat_at, job.worker = (
                    "running", job.attempts + 1, now, now, worker_id)
            else:
                best = select(Job.id).where(*runnable).order_by(*order).limit(1).scalar_subquery()
                row = db.execute(
                    update(Job).where(Job.id == best, Job.status.in_(CLAIMABLE))
                    .values(status="running", attempts=Job.attempts + 1, started_at=now, heartbeat_at=now, worker=worker_id)
                    .returning(Job.id)
                    .execution_options(synchronize_session=False)
                ).first()
                if row is None:
                    return None
                job = db.get(Job, row[0])
            record(db, job, "started", f"attempt {job.attempts}/{job.max_attempts} on {worker_id}")
            db.commit()
            db.refresh(job)
            return job

    # ------------------------------------------------------------------ worker loop
    async def _worker(self, worker_id: str) -> None:
        assert self._wake is not None
        while True:
            try:
                job = await asyncio.to_thread(self.claim, worker_id)
                if job is None:
                    try:
                        await asyncio.wait_for(self._wake.wait(), timeout=self.s.poll_interval)
                    except asyncio.TimeoutError:
                        pass
                    self._wake.clear()
                    continue
                self.busy += 1
                try:
                    await self._execute(job, worker_id)
                finally:
                    self.busy -= 1
                    self.processed += 1
            except asyncio.CancelledError:
                raise
            except Exception:                       # a bug must never kill a worker
                log.exception("worker %s crashed on an iteration", worker_id)
                await asyncio.sleep(0.5)

    async def _execute(self, job: Job, worker_id: str) -> None:
        self.publish(job)
        ctx = JobContext()
        ctx.attempt = job.attempts
        job_id, attempt = job.id, job.attempts
        hb = asyncio.create_task(self._heartbeat(job_id, ctx))
        t0 = time.perf_counter()
        outcome: tuple[str, object]
        try:
            spec = REGISTRY[job.type]
            payload = spec.model(**job.payload)
            result = await asyncio.wait_for(asyncio.to_thread(spec.fn, payload, ctx), timeout=self.s.job_timeout)
            outcome = ("ok", result)
        except asyncio.TimeoutError:
            ctx.stop()
            outcome = ("err", f"TimeoutError: attempt exceeded {self.s.job_timeout:g}s")
        except JobCancelled:
            outcome = ("cancelled", None)
        except Exception as e:
            outcome = ("err", f"{type(e).__name__}: {e}")
        finally:
            hb.cancel()
        duration_ms = (time.perf_counter() - t0) * 1000
        finished = await asyncio.to_thread(self.finish, job_id, worker_id, attempt, outcome, duration_ms)
        if finished is not None:
            self.publish(finished)

    async def _heartbeat(self, job_id: str, ctx: JobContext) -> None:
        """Proves the worker is alive, and doubles as the channel that delivers cancel requests."""
        while True:
            await asyncio.sleep(self.s.heartbeat_interval)
            cancel = await asyncio.to_thread(self._beat, job_id)
            if cancel:
                ctx.stop()

    def _beat(self, job_id: str) -> bool:
        with self.sf() as db:
            db.execute(update(Job).where(Job.id == job_id, Job.status == "running").values(heartbeat_at=utcnow()))
            flag = db.execute(select(Job.cancel_requested).where(Job.id == job_id)).scalar()
            db.commit()
            return bool(flag)

    # ------------------------------------------------------------------ finishing (state machine)
    def finish(self, job_id: str, worker_id: str, attempt: int, outcome, duration_ms: float):
        kind, value = outcome
        now = utcnow()
        with self.sf() as db:
            job = db.get(Job, job_id)
            # fencing: if the reaper already reclaimed this attempt, a late result must be ignored
            if job is None or job.status != "running" or job.worker != worker_id or job.attempts != attempt:
                return None
            job.duration_ms = round(duration_ms, 2)
            job.finished_at = now
            if job.cancel_requested or kind == "cancelled":
                job.status = "cancelled"
                record(db, job, "cancelled", "stopped on request")
            elif kind == "ok":
                job.status, job.result, job.error = "succeeded", value, None
                record(db, job, "succeeded", f"finished in {duration_ms:.0f} ms")
            else:
                job.error = str(value)
                self._fail(db, job, now)
            others = on_finished(db, job) if job.status in FINAL else []   # unlock or cancel chained jobs, same transaction
            db.commit()
            db.refresh(job)
        for other in others:
            self.publish(other)
        return job

    def _fail(self, db, job: Job, now) -> None:
        if job.attempts >= job.max_attempts:
            job.status = "dead"
            record(db, job, "dead", f"{job.error} (attempts exhausted, moved to the dead-letter queue)")
        else:
            delay = backoff_delay(job.attempts, self.s.backoff_base, self.s.backoff_cap)
            job.status = "retrying"
            job.finished_at = None
            job.run_at = now + timedelta(seconds=delay)
            record(db, job, "retry", f"{job.error}; retry in {delay:.1f}s")

    # ------------------------------------------------------------------ crash recovery
    async def _reaper(self) -> None:
        while True:
            await asyncio.sleep(max(1.0, self.s.visibility_timeout / 3))
            try:
                await asyncio.to_thread(self.reap, False)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("reaper failed")

    def reap(self, everything: bool = False) -> int:
        """Return jobs whose worker stopped heartbeating to the queue (or the dead-letter queue)."""
        now = utcnow()
        cutoff = now if everything else now - timedelta(seconds=self.s.visibility_timeout)
        count = 0
        with self.sf() as db:
            # SKIP LOCKED: if two reapers run at once (several processes), each takes a different share
            stmt = select(Job).where(Job.status == "running", Job.heartbeat_at < cutoff)
            stale = db.execute(stmt.with_for_update(skip_locked=True) if self.is_postgres else stmt).scalars().unique().all()
            touched: list[Job] = []
            for job in stale:
                job.error = "worker stopped responding"
                self._fail(db, job, now)
                record(db, job, "reaped", "reclaimed from a worker that stopped heartbeating")
                if job.status in FINAL:
                    touched += on_finished(db, job)
                count += 1
            db.commit()
            for job in [*stale, *touched]:
                self.publish(job)
        if count:
            log.warning("reaped %d orphaned job(s)", count)
        return count

    # ------------------------------------------------------------------ recurring jobs
    async def _scheduler(self) -> None:
        while True:
            await asyncio.sleep(self.s.scheduler_interval)
            try:
                fired = await asyncio.to_thread(fire_due, self.sf)
                for job in fired:
                    self.publish(job)
                if fired:
                    self.wake()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("scheduler tick failed")

    def stats(self) -> dict:
        return {"workers": self.s.workers, "busy": self.busy, "processed": self.processed,
                "uptime_s": round(time.time() - self.started_at, 1), "instance": self.instance,
                "database": "postgresql" if self.is_postgres else "sqlite", "embedded": bool(self._tasks)}

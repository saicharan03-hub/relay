"""Aggregations for the dashboard. Computed with SQL where it is cheap, in Python for percentiles."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from .db import iso, utcnow
from .models import STATUSES, Job


def percentile(sorted_values: list[float], q: float) -> float | None:
    """Linear-interpolated percentile of an already sorted list."""
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = (len(sorted_values) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def compute(db, user_id: str, minutes: int = 30) -> dict:
    now = utcnow()
    counts = {s: 0 for s in STATUSES}
    for status, n in db.execute(select(Job.status, func.count()).where(Job.user_id == user_id).group_by(Job.status)):
        counts[status] = n

    since = now - timedelta(minutes=minutes)
    rows = db.execute(select(Job.status, Job.finished_at, Job.duration_ms)
                      .where(Job.user_id == user_id, Job.finished_at.is_not(None), Job.finished_at >= since)).all()

    # one bucket per minute, oldest first, empty minutes included so the chart has no gaps
    start = now.replace(second=0, microsecond=0) - timedelta(minutes=minutes - 1)
    buckets = [{"t": iso(start + timedelta(minutes=i)), "succeeded": 0, "failed": 0} for i in range(minutes)]
    durations: list[float] = []
    ok = bad = 0
    for status, finished, dur in rows:
        idx = int((finished.replace(second=0, microsecond=0) - start).total_seconds() // 60)
        if 0 <= idx < minutes:
            if status == "succeeded":
                buckets[idx]["succeeded"] += 1
            elif status == "dead":
                buckets[idx]["failed"] += 1
        if status == "succeeded":
            ok += 1
            if dur is not None:
                durations.append(dur)
        elif status == "dead":
            bad += 1
    durations.sort()
    finished_total = ok + bad
    return {
        "counts": counts,
        "queue_depth": counts["queued"] + counts["retrying"],
        "running": counts["running"],
        "total": sum(counts.values()),
        "success_rate": round(ok / finished_total * 100, 1) if finished_total else None,
        "latency_ms": {q: (round(v, 1) if (v := percentile(durations, p)) is not None else None)
                       for q, p in (("p50", 0.5), ("p95", 0.95), ("p99", 0.99))},
        "throughput_per_min": round((ok + bad) / minutes, 2),
        "series": buckets,
        "window_minutes": minutes,
    }

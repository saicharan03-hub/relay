"""Load test: starts a real Relay server (and optional worker processes), submits N jobs over HTTP, and reports
what the queue actually achieved.

  python scripts/loadtest.py                                  # SQLite, 1 process, 8 workers, 2000 no-op jobs
  python scripts/loadtest.py --jobs 5000 --workers 16
  python scripts/loadtest.py --db postgresql+psycopg://user:pw@localhost/relay --worker-processes 3 --workers 4

Numbers reported
  enqueue      requests/second and latency percentiles of POST /api/jobs, measured by the client
  end-to-end   jobs finished per second from the first submission to the last completion
  queue wait   created -> started, per job (how long a job sat in the queue), percentiles
Use `--work-ms 50` to make each job sleep 50 ms and see how throughput scales with workers instead of overhead.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parents[1]


def pct(values: list[float], q: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, int(round((len(s) - 1) * q)))] if s else float("nan")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def parse_ts(v: str) -> float:
    return datetime.fromisoformat(v.rstrip("Z")).timestamp()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jobs", type=int, default=2000)
    ap.add_argument("--concurrency", type=int, default=32, help="parallel HTTP clients submitting jobs")
    ap.add_argument("--workers", type=int, default=8, help="workers per process")
    ap.add_argument("--worker-processes", type=int, default=0, help="extra worker-only processes (PostgreSQL only)")
    ap.add_argument("--db", default="sqlite", help="'sqlite' or a SQLAlchemy PostgreSQL URL")
    ap.add_argument("--work-ms", type=int, default=0, help="0 = no-op jobs, otherwise each job sleeps this long")
    ap.add_argument("--out", help="write the result as JSON to this file")
    a = ap.parse_args()

    tmp = tempfile.TemporaryDirectory()
    url = f"sqlite:///{tmp.name}/load.db" if a.db == "sqlite" else a.db
    pg = url.startswith("postgres")
    if a.worker_processes and not pg:
        sys.exit("--worker-processes needs --db <postgresql url>")
    port = free_port()
    env = {**os.environ, "RELAY_DATABASE_URL": url, "RELAY_SECRET_KEY": "loadtest-secret-key-at-least-32-bytes!!",
           "RELAY_RATE_CAPACITY": "1000000000", "RELAY_RATE_REFILL": "1000000000", "RELAY_POLL_INTERVAL": "0.2",
           "RELAY_WORKERS": str(a.workers), "RELAY_STATIC_DIR": "/nonexistent", "PYTHONPATH": str(BACKEND)}
    procs: list[subprocess.Popen] = []
    try:
        if pg:
            from sqlalchemy import text
            sys.path.insert(0, str(BACKEND))
            from app.db import make_engine
            e = make_engine(url)
            with e.begin() as c:
                c.execute(text("DROP SCHEMA public CASCADE"))
                c.execute(text("CREATE SCHEMA public"))
            e.dispose()
        api_env = {**env, "RELAY_START_WORKERS": "0" if a.worker_processes else "1"}
        procs.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:get_app", "--factory", "--port", str(port),
                                       "--log-level", "warning"], cwd=BACKEND, env=api_env))
        base = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                if httpx.get(base + "/api/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.2)
        for _ in range(a.worker_processes):
            procs.append(subprocess.Popen([sys.executable, "-m", "app.worker"], cwd=BACKEND, env=env,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        time.sleep(1.5)

        token = httpx.post(base + "/api/auth/register", json={"email": "load@test.dev", "password": "password123"}).json()["token"]
        headers = {"Authorization": "Bearer " + token}
        body = {"type": "noop"} if a.work_ms == 0 else {"type": "sleep", "payload": {"seconds": a.work_ms / 1000}}

        latencies: list[float] = []

        def submit(_):
            with httpx.Client(headers=headers, timeout=30) as c:
                out = []
                for _ in range(per_client):
                    t0 = time.perf_counter()
                    r = c.post(base + "/api/jobs", json=body)
                    r.raise_for_status()
                    out.append((time.perf_counter() - t0) * 1000)
                return out

        per_client = a.jobs // a.concurrency
        total = per_client * a.concurrency
        t_start = time.perf_counter()
        with ThreadPoolExecutor(a.concurrency) as pool:
            for lat in pool.map(submit, range(a.concurrency)):
                latencies += lat
        enqueue_s = time.perf_counter() - t_start

        with httpx.Client(headers=headers, timeout=30) as c:
            while True:
                m = c.get(base + "/api/metrics").json()["counts"]
                if m["succeeded"] >= total:
                    break
                if m["dead"] or m["cancelled"]:
                    sys.exit(f"unexpected failures: {m}")
                time.sleep(0.25)
            done_s = time.perf_counter() - t_start
            jobs, cursor = [], None
            while True:
                page = c.get(base + "/api/jobs", params={"limit": 100, **({"cursor": cursor} if cursor else {})}).json()
                jobs += page["items"]
                cursor = page["next_cursor"]
                if not cursor:
                    break

        waits = [(parse_ts(j["started_at"]) - parse_ts(j["created_at"])) * 1000 for j in jobs]
        result = {
            "database": "postgresql" if pg else "sqlite", "jobs": total, "workers_total": a.workers * max(1, a.worker_processes),
            "worker_processes": a.worker_processes or 1, "work_ms": a.work_ms, "client_concurrency": a.concurrency,
            "enqueue_per_sec": round(total / enqueue_s), "enqueue_ms": {q: round(pct(latencies, p), 1) for q, p in (("p50", .5), ("p95", .95), ("p99", .99))},
            "end_to_end_jobs_per_sec": round(total / done_s, 1), "total_seconds": round(done_s, 2),
            "queue_wait_ms": {q: round(pct(waits, p), 1) for q, p in (("p50", .5), ("p95", .95), ("p99", .99))},
            "attempts_max": max(j["attempts"] for j in jobs),
        }
        print(json.dumps(result, indent=2))
        if a.out:
            Path(a.out).write_text(json.dumps(result, indent=2))
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
        tmp.cleanup()


if __name__ == "__main__":
    main()

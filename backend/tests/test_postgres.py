"""Run only when RELAY_TEST_PG_URL points at a PostgreSQL database (the whole suite also runs on it, see conftest)."""
import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import make_engine, make_session_factory
from app.engine import WorkerPool
from app.hub import Hub
from app.main import create_app
from app.models import Job
from conftest import PG_URL, make_settings

pytestmark = pytest.mark.skipif(not PG_URL, reason="needs RELAY_TEST_PG_URL")


def register(c, email="a@test.dev"):
    return {"Authorization": "Bearer " + c.post("/api/auth/register", json={"email": email, "password": "password123"}).json()["token"]}


def test_skip_locked_never_hands_the_same_job_to_two_workers(tmpdir_):
    with TestClient(create_app(make_settings(tmpdir_, start_workers=False))) as c:
        auth = register(c)
        ids = {c.post("/api/jobs", headers=auth, json={"type": "noop"}).json()["id"] for _ in range(60)}
        pool: WorkerPool = c.app.state.pool
        claimed, lock = [], threading.Lock()
        barrier = threading.Barrier(12)

        def worker(n):
            barrier.wait()
            while (job := pool.claim(f"t{n}")) is not None:
                with lock:
                    claimed.append(job.id)

        ts = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert len(claimed) == 60 and set(claimed) == ids            # every job claimed, none twice


def test_two_worker_processes_share_one_queue_and_one_api_sees_both(tmpdir_):
    """API process (no workers) + two separate worker pools, each with its own Hub, all on one database."""
    api = create_app(make_settings(tmpdir_, start_workers=False))
    with TestClient(api) as c:
        auth = register(c)
        engine = make_engine(PG_URL)
        pools = []
        from app.bridge import make_bridge
        for _ in range(2):
            p = WorkerPool(make_settings(tmpdir_, workers=3), make_session_factory(engine), Hub())
            b = make_bridge(p.s, engine, p)
            b.start()
            pools.append((p, b))
        import asyncio

        async def run_workers():
            for p, _ in pools:
                await p.start()
            end = time.time() + 20
            while time.time() < end:
                with api.state.session_factory() as db:
                    left = db.execute(select(Job).where(Job.status != "succeeded")).scalars().all()
                if not left:
                    break
                await asyncio.sleep(0.1)
            for p, _ in pools:
                await p.stop()

        ids = [c.post("/api/jobs", headers=auth, json={"type": "sleep", "payload": {"seconds": 0.05}}).json()["id"] for _ in range(40)]
        asyncio.run(run_workers())
        for _, b in pools:
            b.stop()
        with api.state.session_factory() as db:
            rows = db.execute(select(Job)).scalars().all()
        assert len(rows) == 40 and all(j.status == "succeeded" and j.attempts == 1 for j in rows)   # exactly once each
        assert len({j.worker.split("-")[0] for j in rows}) == 2                                          # both processes took part
        engine.dispose()


def test_notify_carries_job_events_from_a_worker_process_to_the_api_websocket(tmpdir_):
    api = create_app(make_settings(tmpdir_, start_workers=False))
    with TestClient(api) as c:
        auth = register(c)
        token = auth["Authorization"].split()[1]
        engine = make_engine(PG_URL)
        import asyncio
        from app.bridge import make_bridge

        pool = WorkerPool(make_settings(tmpdir_, workers=1), make_session_factory(engine), Hub())
        bridge = make_bridge(pool.s, engine, pool)
        bridge.start()
        with c.websocket_connect(f"/ws?token={token}") as ws:
            assert ws.receive_json()["type"] == "hello"
            time.sleep(0.5)                                                     # let the LISTEN connections settle
            job = c.post("/api/jobs", headers=auth, json={"type": "noop"}).json()
            stop = threading.Event()

            def worker_proc():
                async def go():
                    await pool.start()
                    while not stop.is_set():
                        await asyncio.sleep(0.05)
                    await pool.stop()
                asyncio.run(go())

            t = threading.Thread(target=worker_proc)
            t.start()
            seen = set()
            end = time.time() + 10
            while time.time() < end and "succeeded" not in seen:
                msg = ws.receive_json()
                if msg.get("type") == "job" and msg["job"]["id"] == job["id"]:
                    seen.add(msg["job"]["status"])
            stop.set()
            t.join()
        bridge.stop()
        engine.dispose()
        assert "succeeded" in seen

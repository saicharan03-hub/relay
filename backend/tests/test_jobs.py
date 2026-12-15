import time

from conftest import wait_for


def submit(client, auth, type_="sleep", payload=None, **kw):
    r = client.post("/api/jobs", json={"type": type_, "payload": payload or {"seconds": 0}, **kw}, headers=auth)
    assert r.status_code in (200, 201), r.text
    return r.json()


def test_job_runs_to_success_with_timeline(client, auth):
    job = submit(client, auth, "word_stats", {"text": "a b a"})
    done = wait_for(client, auth, job["id"], {"succeeded"})
    assert done["result"] == {"words": 3, "unique": 2, "top": [{"word": "a", "count": 2}, {"word": "b", "count": 1}]}
    assert [e["kind"] for e in done["events"]] == ["queued", "started", "succeeded"]
    assert done["duration_ms"] is not None and done["attempts"] == 1


def test_payload_validation_and_unknown_type(client, auth):
    r = client.post("/api/jobs", json={"type": "sleep", "payload": {"seconds": 999}}, headers=auth)
    assert r.status_code == 422 and r.json()["detail"][0]["field"] == "seconds"
    assert client.post("/api/jobs", json={"type": "nope", "payload": {}}, headers=auth).status_code == 422


def test_idempotency_key_returns_same_job(client, auth):
    h = {**auth, "Idempotency-Key": "order-42"}
    a = client.post("/api/jobs", json={"type": "sleep", "payload": {"seconds": 0}}, headers=h)
    b = client.post("/api/jobs", json={"type": "sleep", "payload": {"seconds": 0}}, headers=h)
    assert a.status_code == 201 and b.status_code == 200
    assert a.json()["id"] == b.json()["id"] and b.headers["idempotent-replay"] == "true"
    assert client.get("/api/jobs", headers=auth).json()["items"].__len__() == 1


def test_retry_with_backoff_then_dead_letter(client, auth):
    job = submit(client, auth, "flaky", {"fail_rate": 1, "work_seconds": 0}, max_attempts=3)
    dead = wait_for(client, auth, job["id"], {"dead"})
    assert dead["attempts"] == 3
    kinds = [e["kind"] for e in dead["events"]]
    assert kinds.count("retry") == 2 and kinds[-1] == "dead"
    assert "simulated transient failure" in dead["error"]


def test_retry_dead_job_by_hand(client, auth):
    job = submit(client, auth, "flaky", {"fail_rate": 1, "work_seconds": 0}, max_attempts=1)
    wait_for(client, auth, job["id"], {"dead"})
    r = client.post(f"/api/jobs/{job['id']}/retry", headers=auth)
    assert r.status_code == 200 and r.json()["status"] == "queued" and r.json()["attempts"] == 0
    wait_for(client, auth, job["id"], {"dead"})
    assert client.post(f"/api/jobs/{job['id']}/retry", headers=auth).status_code == 200
    ok = submit(client, auth, "sleep", {"seconds": 0})
    wait_for(client, auth, ok["id"], {"succeeded"})
    assert client.post(f"/api/jobs/{ok['id']}/retry", headers=auth).status_code == 409


def test_cancel_queued_and_running(client, auth):
    delayed = submit(client, auth, "sleep", {"seconds": 1}, delay_seconds=60)
    c = client.post(f"/api/jobs/{delayed['id']}/cancel", headers=auth)
    assert c.json()["status"] == "cancelled"
    running = submit(client, auth, "sleep", {"seconds": 15})
    wait_for(client, auth, running["id"], {"running"})
    client.post(f"/api/jobs/{running['id']}/cancel", headers=auth)
    done = wait_for(client, auth, running["id"], {"cancelled"}, timeout=6)
    assert done["status"] == "cancelled"
    assert client.post(f"/api/jobs/{running['id']}/cancel", headers=auth).status_code == 409


def test_higher_priority_runs_first(tmpdir_):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from conftest import make_settings
    # one worker, and the worker is busy with a blocker, so ordering is decided purely by the claim query
    with TestClient(create_app(make_settings(tmpdir_, workers=1))) as c:
        tok = c.post("/api/auth/register", json={"email": "p@test.dev", "password": "password123"}).json()["token"]
        h = {"Authorization": "Bearer " + tok}
        blocker = submit(c, h, "sleep", {"seconds": 0.6})
        wait_for(c, h, blocker["id"], {"running"})
        low = submit(c, h, "sleep", {"seconds": 0}, priority=1)
        mid = submit(c, h, "sleep", {"seconds": 0}, priority=5)
        high = submit(c, h, "sleep", {"seconds": 0}, priority=10)
        starts = {}
        for name, j in (("low", low), ("mid", mid), ("high", high)):
            starts[name] = wait_for(c, h, j["id"], {"succeeded"})["started_at"]
        assert starts["high"] < starts["mid"] < starts["low"]


def test_pagination_filters_and_search(client, auth):
    ids = [submit(client, auth, "word_stats", {"text": f"w{i}"})["id"] for i in range(7)]
    submit(client, auth, "sleep")
    first = client.get("/api/jobs?limit=3&type=word_stats", headers=auth).json()
    assert len(first["items"]) == 3 and first["next_cursor"]
    second = client.get(f"/api/jobs?limit=3&type=word_stats&cursor={first['next_cursor']}", headers=auth).json()
    third = client.get(f"/api/jobs?limit=3&type=word_stats&cursor={second['next_cursor']}", headers=auth).json()
    seen = [j["id"] for p in (first, second, third) for j in p["items"]]
    assert sorted(seen) == sorted(ids) and third["next_cursor"] is None       # no duplicates, no gaps
    assert client.get("/api/jobs?status=bogus", headers=auth).status_code == 422
    assert client.get("/api/jobs?cursor=%%%", headers=auth).status_code == 400


def test_rate_limit(tmpdir_):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from conftest import make_settings
    with TestClient(create_app(make_settings(tmpdir_, rate_capacity=3, rate_refill_per_sec=0.01, start_workers=False))) as c:
        tok = c.post("/api/auth/register", json={"email": "r@test.dev", "password": "password123"}).json()["token"]
        h = {"Authorization": "Bearer " + tok}
        codes = [c.post("/api/jobs", json={"type": "sleep", "payload": {"seconds": 0}}, headers=h) for _ in range(5)]
        assert [r.status_code for r in codes] == [201, 201, 201, 429, 429]
        assert int(codes[3].headers["retry-after"]) >= 1


def test_metrics_shape(client, auth):
    job = submit(client, auth, "word_stats", {"text": "x"})
    wait_for(client, auth, job["id"], {"succeeded"})
    m = client.get("/api/metrics", headers=auth).json()
    assert m["counts"]["succeeded"] == 1 and m["success_rate"] == 100.0
    assert len(m["series"]) == 30 and m["latency_ms"]["p50"] is not None and m["pool"]["workers"] == 2


def test_clear_finished(client, auth):
    j = submit(client, auth, "word_stats", {"text": "x"})
    wait_for(client, auth, j["id"], {"succeeded"})
    assert client.delete("/api/jobs", headers=auth).json()["deleted"] == 1
    assert client.get("/api/jobs", headers=auth).json()["items"] == []


def test_crash_recovery_reaps_orphans(tmpdir_):
    """Simulate a process that died mid-job: a 'running' row nobody is heartbeating must be recovered on boot."""
    from fastapi.testclient import TestClient
    from sqlalchemy import update
    from app.db import utcnow
    from app.main import create_app
    from app.models import Job
    from conftest import make_settings
    s = make_settings(tmpdir_, start_workers=False)
    app = create_app(s)
    with TestClient(app) as c:
        tok = c.post("/api/auth/register", json={"email": "c@test.dev", "password": "password123"}).json()["token"]
        h = {"Authorization": "Bearer " + tok}
        job = submit(c, h, "sleep", {"seconds": 0})
        with app.state.session_factory() as db:
            db.execute(update(Job).where(Job.id == job["id"]).values(status="running", attempts=1, worker="w9", heartbeat_at=utcnow()))
            db.commit()
        assert app.state.pool.reap(everything=True) == 1
        after = c.get(f"/api/jobs/{job['id']}", headers=h).json()
        assert after["status"] == "retrying" and "reaped" in [e["kind"] for e in after["events"]]


def test_zombie_result_is_fenced_off(tmpdir_):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from conftest import make_settings
    app = create_app(make_settings(tmpdir_, start_workers=False))
    with TestClient(app) as c:
        tok = c.post("/api/auth/register", json={"email": "z@test.dev", "password": "password123"}).json()["token"]
        h = {"Authorization": "Bearer " + tok}
        job = submit(c, h, "sleep", {"seconds": 0})
        pool = app.state.pool
        claimed = pool.claim("w1")
        assert claimed is not None and claimed.id == job["id"]
        assert pool.claim("w2") is None                                   # nobody can double-claim
        assert pool.finish(job["id"], "w2", 1, ("ok", {}), 1.0) is None   # wrong worker: ignored
        assert pool.finish(job["id"], "w1", 1, ("ok", {"x": 1}), 1.0).status == "succeeded"

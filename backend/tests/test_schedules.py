import threading
from datetime import timedelta

from sqlalchemy import select, update

from app.db import utcnow
from app.models import Job, Schedule
from app.scheduler import fire_due
from conftest import make_settings, wait_for
from app.main import create_app
from fastapi.testclient import TestClient


def make(client, auth, **kw):
    body = {"name": "tick", "type": "noop", "payload": {}, "interval_seconds": 60, **kw}
    r = client.post("/api/schedules", headers=auth, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def make_due(app, schedule_id, seconds_ago=1):
    with app.state.session_factory() as db:
        db.execute(update(Schedule).where(Schedule.id == schedule_id).values(next_run_at=utcnow() - timedelta(seconds=seconds_ago)))
        db.commit()


def jobs_of(app, schedule_id):
    with app.state.session_factory() as db:
        return db.execute(select(Job).where(Job.schedule_id == schedule_id)).scalars().all()


def test_create_validates_input(client, auth):
    bad = [{"interval_seconds": 1}, {"interval_seconds": None, "cron": None}, {"interval_seconds": 60, "cron": "* * * * *"},
           {"interval_seconds": None, "cron": "99 * * * *"}, {"type": "nope"}, {"payload": {"x": 1}, "type": "sleep", "interval_seconds": 60, "name": "n"}]
    for b in bad[:5]:
        body = {"name": "x", "type": "noop", "payload": {}, "interval_seconds": 60, **b}
        assert client.post("/api/schedules", headers=auth, json=body).status_code == 422, b
    s = make(client, auth)
    assert s["kind"] == "interval" and s["enabled"] and s["run_count"] == 0


def test_due_schedule_fires_once_and_moves_forward(client, auth):
    app = client.app
    s = make(client, auth, interval_seconds=60)
    make_due(app, s["id"])
    fired = fire_due(app.state.session_factory)
    assert len(fired) == 1 and fired[0].schedule_id == s["id"]
    got = client.get("/api/schedules", headers=auth).json()["items"][0]
    assert got["run_count"] == 1 and got["last_job_id"] == fired[0].id and got["next_run_at"] > got["last_run_at"]
    assert fire_due(app.state.session_factory) == []                       # not due again yet
    wait_for(client, auth, fired[0].id, {"succeeded"})


def test_not_due_and_disabled_schedules_do_not_fire(client, auth):
    app = client.app
    s = make(client, auth)
    assert fire_due(app.state.session_factory) == []
    client.patch(f"/api/schedules/{s['id']}", headers=auth, json={"enabled": False})
    make_due(app, s["id"])
    assert fire_due(app.state.session_factory) == []
    r = client.patch(f"/api/schedules/{s['id']}", headers=auth, json={"enabled": True}).json()
    assert r["next_run_at"] > s["created_at"]                                # resumed from "now", no catch-up


def test_many_processes_firing_the_same_slot_create_exactly_one_job(tmpdir_):
    with TestClient(create_app(make_settings(tmpdir_, start_workers=False))) as c:
        auth = {"Authorization": "Bearer " + c.post("/api/auth/register", json={"email": "a@test.dev", "password": "password123"}).json()["token"]}
        s = make(c, auth)
        make_due(c.app, s["id"])
        results: list[int] = []
        barrier = threading.Barrier(6)

        def go():
            barrier.wait()
            results.append(len(fire_due(c.app.state.session_factory)))

        threads = [threading.Thread(target=go) for _ in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert sum(results) == 1
        assert len(jobs_of(c.app, s["id"])) == 1


def test_missed_runs_are_skipped_not_replayed(client, auth):
    app = client.app
    s = make(client, auth, interval_seconds=10)
    make_due(app, s["id"], seconds_ago=3600)                                 # "the server was down for an hour"
    assert len(fire_due(app.state.session_factory)) == 1                    # one catch-up run, not 360
    assert fire_due(app.state.session_factory) == []
    got = client.get("/api/schedules", headers=auth).json()["items"][0]
    assert got["next_run_at"] > iso_now_minus(2)


def iso_now_minus(sec):
    from app.db import iso
    return iso(utcnow() - timedelta(seconds=sec))


def test_overlap_is_skipped_by_default_but_can_be_allowed(tmpdir_):
    with TestClient(create_app(make_settings(tmpdir_, start_workers=False))) as c:    # no workers: the first run stays queued
        auth = {"Authorization": "Bearer " + c.post("/api/auth/register", json={"email": "a@test.dev", "password": "password123"}).json()["token"]}
        strict, loose = make(c, auth, name="strict"), make(c, auth, name="loose", allow_overlap=True)
        for _ in range(2):
            make_due(c.app, strict["id"]); make_due(c.app, loose["id"])
            fire_due(c.app.state.session_factory)
        assert len(jobs_of(c.app, strict["id"])) == 1
        assert len(jobs_of(c.app, loose["id"])) == 2
        assert [x for x in c.get("/api/schedules", headers=auth).json()["items"] if x["id"] == strict["id"]][0]["skipped_count"] == 1


def test_cron_schedule_and_preview(client, auth):
    s = make(client, auth, interval_seconds=None, cron="*/5 * * * *")
    assert s["kind"] == "cron" and s["next_run_at"].endswith("Z")
    p = client.get("/api/schedules/preview", headers=auth, params={"cron": "0 9 * * 1-5", "count": 3}).json()["next"]
    assert len(p) == 3 and p == sorted(p)
    assert client.get("/api/schedules/preview", headers=auth, params={"cron": "nope"}).status_code == 422


def test_run_now_ownership_delete_and_limit(client, auth):
    s = make(client, auth)
    job = client.post(f"/api/schedules/{s['id']}/run", headers=auth).json()
    assert job["schedule_id"] == s["id"]
    wait_for(client, auth, job["id"], {"succeeded"})
    other = {"Authorization": "Bearer " + client.post("/api/auth/register", json={"email": "b@test.dev", "password": "password123"}).json()["token"]}
    assert client.delete(f"/api/schedules/{s['id']}", headers=other).status_code == 404
    assert client.delete(f"/api/schedules/{s['id']}", headers=auth).status_code == 200
    assert client.get(f"/api/jobs/{job['id']}", headers=auth).json()["schedule_id"] is None   # the job outlives its schedule
    for i in range(20):
        make(client, auth, name=f"s{i}")
    assert client.post("/api/schedules", headers=auth, json={"name": "x", "type": "noop", "interval_seconds": 60}).status_code == 409


def test_scheduler_loop_runs_inside_the_app(tmpdir_):
    with TestClient(create_app(make_settings(tmpdir_, scheduler_interval=0.1))) as c:
        auth = {"Authorization": "Bearer " + c.post("/api/auth/register", json={"email": "a@test.dev", "password": "password123"}).json()["token"]}
        s = make(c, auth)
        make_due(c.app, s["id"])
        import time
        end = time.time() + 5
        while time.time() < end and not jobs_of(c.app, s["id"]):
            time.sleep(0.05)
        jobs = jobs_of(c.app, s["id"])
        assert len(jobs) == 1
        wait_for(c, auth, jobs[0].id, {"succeeded"})

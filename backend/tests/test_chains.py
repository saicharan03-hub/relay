from conftest import wait_for


def submit(client, auth, type_="sleep", payload=None, **kw):
    r = client.post("/api/jobs", headers=auth, json={"type": type_, "payload": payload or {"seconds": 0}, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_dependent_waits_then_runs_after_upstream_succeeds(client, auth):
    a = submit(client, auth, "sleep", {"seconds": 0.4})
    b = submit(client, auth, "sleep", {"seconds": 0}, depends_on=[a["id"]])
    assert b["status"] == "waiting" and b["depends_on"] == [a["id"]]
    done_a = wait_for(client, auth, a["id"], {"succeeded"})
    done_b = wait_for(client, auth, b["id"], {"succeeded"})
    assert done_b["started_at"] >= done_a["finished_at"]                 # b really started after a finished
    kinds = [e["kind"] for e in done_b["events"]]
    assert kinds[:2] == ["waiting", "queued"]


def test_dependency_that_already_succeeded_starts_immediately(client, auth):
    a = submit(client, auth)
    wait_for(client, auth, a["id"], {"succeeded"})
    b = submit(client, auth, depends_on=[a["id"]])
    assert b["status"] == "queued"


def test_diamond_waits_for_every_parent(client, auth):
    fetch = submit(client, auth)
    slow = submit(client, auth, "sleep", {"seconds": 0.6}, depends_on=[fetch["id"]])
    fast = submit(client, auth, "sleep", {"seconds": 0}, depends_on=[fetch["id"]])
    report = submit(client, auth, depends_on=[slow["id"], fast["id"]])
    wait_for(client, auth, fast["id"], {"succeeded"})
    assert client.get(f"/api/jobs/{report['id']}", headers=auth).json()["status"] == "waiting"   # slow is still running
    done = wait_for(client, auth, report["id"], {"succeeded"})
    assert done["started_at"] >= wait_for(client, auth, slow["id"], {"succeeded"})["finished_at"]


def test_failed_upstream_cancels_the_whole_downstream_chain(client, auth):
    a = submit(client, auth, "flaky", {"fail_rate": 1, "work_seconds": 0.5}, max_attempts=1)   # still running while b, c are added
    b = submit(client, auth, depends_on=[a["id"]])
    c = submit(client, auth, depends_on=[b["id"]])
    wait_for(client, auth, a["id"], {"dead"})
    for j in (b, c):
        done = wait_for(client, auth, j["id"], {"cancelled"})
        assert "upstream" in done["error"]


def test_cancelling_a_waiting_job_cancels_what_waits_on_it(client, auth):
    a = submit(client, auth, "sleep", {"seconds": 3})
    b = submit(client, auth, depends_on=[a["id"]])
    c = submit(client, auth, depends_on=[b["id"]])
    assert client.post(f"/api/jobs/{b['id']}/cancel", headers=auth).json()["status"] == "cancelled"
    assert client.get(f"/api/jobs/{c['id']}", headers=auth).json()["status"] == "cancelled"
    client.post(f"/api/jobs/{a['id']}/cancel", headers=auth)


def test_cannot_depend_on_unknown_foreign_or_dead_jobs(client, auth):
    assert client.post("/api/jobs", headers=auth, json={"type": "noop", "depends_on": ["nope"]}).status_code == 422
    other = client.post("/api/auth/register", json={"email": "b@test.dev", "password": "password123"}).json()["token"]
    theirs = client.post("/api/jobs", headers={"Authorization": "Bearer " + other}, json={"type": "noop"}).json()
    assert client.post("/api/jobs", headers=auth, json={"type": "noop", "depends_on": [theirs["id"]]}).status_code == 422
    dead = submit(client, auth, "flaky", {"fail_rate": 1, "work_seconds": 0}, max_attempts=1)
    wait_for(client, auth, dead["id"], {"dead"})
    assert client.post("/api/jobs", headers=auth, json={"type": "noop", "depends_on": [dead["id"]]}).status_code == 409


def test_too_many_dependencies_rejected(client, auth):
    r = client.post("/api/jobs", headers=auth, json={"type": "noop", "depends_on": [f"x{i}" for i in range(11)]})
    assert r.status_code == 422


def test_retry_needs_a_healthy_upstream(client, auth):
    a = submit(client, auth, "flaky", {"fail_rate": 1, "work_seconds": 0.4}, max_attempts=1)
    b = submit(client, auth, depends_on=[a["id"]])
    wait_for(client, auth, b["id"], {"cancelled"})
    assert client.post(f"/api/jobs/{b['id']}/retry", headers=auth).status_code == 409   # a is still dead
    assert client.post(f"/api/jobs/{a['id']}/retry", headers=auth).status_code == 200   # retrying the upstream is allowed


def test_pipeline_demo_runs_to_completion(client, auth):
    r = client.post("/api/demo/pipeline", headers=auth)
    assert r.status_code == 201
    fetch, crunch, mine, report = r.json()["ids"]
    assert client.get(f"/api/jobs/{report}", headers=auth).json()["depends_on"] == sorted([crunch, mine])
    wait_for(client, auth, report, {"succeeded"}, timeout=30)

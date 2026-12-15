from conftest import wait_for


def test_websocket_streams_job_updates(client, auth):
    token = auth["Authorization"].split()[1]
    with client.websocket_connect(f"/ws?token={token}") as ws:
        assert ws.receive_json()["type"] == "hello"
        job = client.post("/api/jobs", json={"type": "word_stats", "payload": {"text": "hi"}}, headers=auth).json()
        seen = set()
        for _ in range(10):
            msg = ws.receive_json()
            if msg["type"] == "job" and msg["job"]["id"] == job["id"]:
                seen.add(msg["job"]["status"])
                if "succeeded" in seen:
                    break
        assert {"queued", "succeeded"} <= seen


def test_websocket_rejects_bad_token(client):
    import pytest
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws?token=bad") as ws:
            ws.receive_json()


def test_health_and_security_headers(client):
    r = client.get("/api/health")
    assert r.json()["status"] == "ok"
    assert r.headers["x-content-type-options"] == "nosniff" and "x-request-time-ms" in r.headers


def test_burst_creates_mixed_jobs(client, auth):
    r = client.post("/api/demo/burst", json={"count": 6}, headers=auth)
    assert r.status_code == 201 and r.json()["created"] == 6
    ids = r.json()["ids"]
    for i in ids:
        wait_for(client, auth, i, {"succeeded", "dead"}, timeout=40)

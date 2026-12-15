import os
import sys
import tempfile

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


PG_URL = os.environ.get("RELAY_TEST_PG_URL")        # e.g. postgresql+psycopg://postgres@127.0.0.1:55432/relay


def make_settings(tmp, **kw):
    base = dict(database_url=PG_URL or f"sqlite:///{tmp}/t.db", secret_key="test-secret-key-that-is-at-least-32-bytes-long", workers=2, poll_interval=0.05,
                heartbeat_interval=0.2, visibility_timeout=1.0, backoff_base=0.05, backoff_cap=0.2,
                job_timeout=5.0, rate_capacity=1000, rate_refill_per_sec=1000, static_dir="/nonexistent")
    base.update(kw)
    return Settings(**base)


@pytest.fixture()
def tmpdir_():
    with tempfile.TemporaryDirectory() as d:
        if PG_URL:                                    # the same suite runs on PostgreSQL: start every test from empty tables
            from sqlalchemy import text
            from app.db import Base, make_engine
            e = make_engine(PG_URL)
            with e.begin() as conn:
                conn.execute(text("DROP SCHEMA public CASCADE"))
                conn.execute(text("CREATE SCHEMA public"))
            e.dispose()
        yield d


@pytest.fixture()
def client(tmpdir_):
    with TestClient(create_app(make_settings(tmpdir_))) as c:
        yield c


@pytest.fixture()
def auth(client):
    r = client.post("/api/auth/register", json={"email": "a@test.dev", "password": "password123"})
    assert r.status_code == 201, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def wait_for(client, auth, job_id, statuses, timeout=8.0):
    import time
    end = time.time() + timeout
    while time.time() < end:
        j = client.get(f"/api/jobs/{job_id}", headers=auth).json()
        if j["status"] in statuses:
            return j
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} stuck at {j['status']}")

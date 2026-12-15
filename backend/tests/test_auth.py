from app.security import hash_password, verify_password


def test_register_login_me(client):
    r = client.post("/api/auth/register", json={"email": "Bob@Test.dev", "password": "password123"})
    assert r.status_code == 201
    r2 = client.post("/api/auth/login", json={"email": "bob@test.dev", "password": "password123"})
    assert r2.status_code == 200
    me = client.get("/api/auth/me", headers={"Authorization": "Bearer " + r2.json()["token"]})
    assert me.json()["email"] == "bob@test.dev"           # emails are normalised


def test_duplicate_and_bad_password(client):
    body = {"email": "x@test.dev", "password": "password123"}
    assert client.post("/api/auth/register", json=body).status_code == 201
    assert client.post("/api/auth/register", json=body).status_code == 409
    assert client.post("/api/auth/login", json={**body, "password": "wrong-password"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "nobody@test.dev", "password": "password123"}).status_code == 401


def test_protected_routes_need_token(client):
    assert client.get("/api/jobs").status_code == 401
    assert client.get("/api/jobs", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_validation(client):
    assert client.post("/api/auth/register", json={"email": "not-an-email", "password": "password123"}).status_code == 422
    assert client.post("/api/auth/register", json={"email": "a@b.co", "password": "short"}).status_code == 422


def test_hash_is_salted_and_verifies():
    a, b = hash_password("secret-pass"), hash_password("secret-pass")
    assert a != b and verify_password("secret-pass", a) and not verify_password("other", a)
    assert not verify_password("x", "garbage")


def test_users_cannot_see_each_others_jobs(client, auth):
    job = client.post("/api/jobs", json={"type": "sleep", "payload": {"seconds": 0}}, headers=auth).json()
    other = client.post("/api/auth/register", json={"email": "b@test.dev", "password": "password123"}).json()["token"]
    h2 = {"Authorization": "Bearer " + other}
    assert client.get(f"/api/jobs/{job['id']}", headers=h2).status_code == 404
    assert client.get("/api/jobs", headers=h2).json()["items"] == []

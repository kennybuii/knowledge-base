"""
TC-AUTH: API key enforcement.

Spec: "All endpoints require X-API-Key header"
      "POST /auth — validate API key; returns 200 or 403"
"""


def test_valid_key_returns_200(client, auth):
    r = client.post("/auth", headers=auth)
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_invalid_key_returns_403(client, bad_auth):
    r = client.post("/auth", headers=bad_auth)
    assert r.status_code == 403


def test_missing_key_returns_4xx(client):
    # FastAPI's APIKeyHeader(auto_error=True) returns 401 when the header is
    # absent entirely (vs 403 when the header is present but wrong).
    r = client.post("/auth")
    assert r.status_code in (401, 403)


# Spot-check enforcement across each endpoint family
def test_facts_get_requires_key(client, bad_auth):
    assert client.get("/facts", headers=bad_auth).status_code == 403


def test_facts_post_requires_key(client, bad_auth):
    payload = {"content": "x", "project": "p", "type": "operational"}
    assert client.post("/facts", json=payload, headers=bad_auth).status_code == 403


def test_facts_patch_requires_key(client, bad_auth):
    assert client.patch("/facts/some-id", json={"status": "rejected"}, headers=bad_auth).status_code == 403


def test_facts_search_requires_key(client, bad_auth):
    assert client.get("/facts/search?q=test", headers=bad_auth).status_code == 403


def test_facts_pending_requires_key(client, bad_auth):
    assert client.get("/facts/pending", headers=bad_auth).status_code == 403


def test_facts_pending_approve_requires_key(client, bad_auth):
    assert client.post("/facts/pending/approve", headers=bad_auth).status_code == 403


def test_facts_delete_requires_key(client, bad_auth):
    assert client.delete("/facts/some-id", headers=bad_auth).status_code == 403


def test_projects_get_requires_key(client, bad_auth):
    assert client.get("/projects", headers=bad_auth).status_code == 403


def test_projects_summary_get_requires_key(client, bad_auth):
    assert client.get("/projects/p/summary", headers=bad_auth).status_code == 403


def test_projects_summary_post_requires_key(client, bad_auth):
    assert client.post("/projects/p/summary", json={"summary": "s", "fact_count": 0}, headers=bad_auth).status_code == 403


def test_projects_facts_delete_requires_key(client, bad_auth):
    assert client.delete("/projects/p/facts", headers=bad_auth).status_code == 403


def test_analyses_post_requires_key(client, bad_auth):
    assert client.post("/analyses", json={"source": "f.txt", "project": "p"}, headers=bad_auth).status_code == 403


def test_analyses_get_requires_key(client, bad_auth):
    assert client.get("/analyses", headers=bad_auth).status_code == 403


def test_analyses_get_by_id_requires_key(client, bad_auth):
    assert client.get("/analyses/some-id", headers=bad_auth).status_code == 403

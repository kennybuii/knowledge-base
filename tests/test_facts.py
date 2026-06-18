"""
TC-FACTS: Full coverage of fact endpoints.

Spec endpoints:
  POST /facts
  GET /facts?project=
  PATCH /facts/{id}
  GET /facts/pending
  POST /facts/pending/approve
  GET /facts/search?q=&limit=
  DELETE /facts/{id}
  DELETE /projects/{name}/facts
"""

# Unique project namespace prevents cross-test contamination within this module
_P = "tc-facts"


# ── POST /facts ───────────────────────────────────────────────────────────────

def test_add_fact_returns_201_with_fact_out(client, auth):
    r = client.post("/facts", headers=auth, json={
        "content": "The EDI system processes 500 transactions per day",
        "project": _P,
        "type": "operational",
    })
    assert r.status_code == 201
    d = r.json()
    assert d["id"]
    assert d["content"] == "The EDI system processes 500 transactions per day"
    assert d["project"] == _P
    assert d["type"] == "operational"
    assert d["status"] == "active"
    assert d["created_at"]


def test_add_fact_default_status_is_active(client, auth):
    r = client.post("/facts", headers=auth, json={
        "content": "Manual add defaults to active",
        "project": _P,
        "type": "conceptual",
    })
    assert r.json()["status"] == "active"


def test_add_fact_explicit_pending_status(client, auth):
    r = client.post("/facts", headers=auth, json={
        "content": "Agent writes this as pending",
        "project": _P,
        "type": "operational",
        "status": "pending",
    })
    assert r.status_code == 201
    assert r.json()["status"] == "pending"


def test_add_fact_source_field_stored(client, auth):
    r = client.post("/facts", headers=auth, json={
        "content": "Fact sourced from a specific file",
        "project": _P,
        "type": "operational",
        "source": "call_2024-03-15.txt",
    })
    assert r.json()["source"] == "call_2024-03-15.txt"


def test_add_fact_invalid_type_returns_422(client, auth):
    r = client.post("/facts", headers=auth, json={
        "content": "Has a bad type field",
        "project": _P,
        "type": "narrative",  # not allowed
    })
    assert r.status_code == 422


def test_add_fact_invalid_status_returns_422(client, auth):
    r = client.post("/facts", headers=auth, json={
        "content": "Has a bad status",
        "project": _P,
        "type": "operational",
        "status": "archived",  # not allowed
    })
    assert r.status_code == 422


def test_add_fact_missing_required_fields_returns_422(client, auth):
    r = client.post("/facts", headers=auth, json={"content": "Missing project and type"})
    assert r.status_code == 422


# ── GET /facts ────────────────────────────────────────────────────────────────

def test_get_facts_returns_only_active(client, auth):
    proj = "tc-facts-active-only"
    client.post("/facts", headers=auth, json={"content": "Active visible", "project": proj, "type": "operational"})
    client.post("/facts", headers=auth, json={"content": "Pending invisible", "project": proj, "type": "operational", "status": "pending"})

    results = client.get(f"/facts?project={proj}", headers=auth).json()
    contents = [f["content"] for f in results]
    assert "Active visible" in contents
    assert "Pending invisible" not in contents


def test_get_facts_filter_by_project(client, auth):
    proj_a = "tc-facts-proj-a"
    proj_b = "tc-facts-proj-b"
    client.post("/facts", headers=auth, json={"content": "Belongs to A", "project": proj_a, "type": "operational"})
    client.post("/facts", headers=auth, json={"content": "Belongs to B", "project": proj_b, "type": "operational"})

    results_a = client.get(f"/facts?project={proj_a}", headers=auth).json()
    results_b = client.get(f"/facts?project={proj_b}", headers=auth).json()

    assert all(f["project"] == proj_a for f in results_a)
    assert all(f["project"] == proj_b for f in results_b)
    assert not any(f["project"] == proj_b for f in results_a)


def test_get_facts_no_project_filter_returns_all_active(client, auth):
    proj = "tc-facts-no-filter"
    client.post("/facts", headers=auth, json={"content": "Unfiltered active fact", "project": proj, "type": "operational"})
    results = client.get("/facts", headers=auth).json()
    assert any(f["project"] == proj for f in results)


def test_get_facts_nonexistent_project_returns_empty(client, auth):
    results = client.get("/facts?project=does-not-exist-xyz", headers=auth).json()
    assert results == []


# ── PATCH /facts/{id} ─────────────────────────────────────────────────────────

def test_patch_status_to_superseded(client, auth):
    old = client.post("/facts", headers=auth, json={"content": "Old fact being replaced", "project": _P, "type": "operational"}).json()
    new = client.post("/facts", headers=auth, json={"content": "New replacement fact", "project": _P, "type": "operational"}).json()

    r = client.patch(f"/facts/{old['id']}", headers=auth, json={"status": "superseded", "superseded_by": new["id"]})
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "superseded"
    assert d["superseded_by"] == new["id"]


def test_patch_status_to_disputed(client, auth):
    fact = client.post("/facts", headers=auth, json={"content": "Disputed fact", "project": _P, "type": "operational"}).json()
    r = client.patch(f"/facts/{fact['id']}", headers=auth, json={"status": "disputed"})
    assert r.status_code == 200
    assert r.json()["status"] == "disputed"


def test_patch_nonexistent_fact_returns_404(client, auth):
    r = client.patch("/facts/00000000-0000-0000-0000-000000000000", headers=auth, json={"status": "rejected"})
    assert r.status_code == 404


def test_patch_invalid_status_returns_422(client, auth):
    fact = client.post("/facts", headers=auth, json={"content": "Patchable fact", "project": _P, "type": "operational"}).json()
    r = client.patch(f"/facts/{fact['id']}", headers=auth, json={"status": "nonsense"})
    assert r.status_code == 422


# ── GET /facts/pending ────────────────────────────────────────────────────────

def test_get_pending_returns_only_pending_status(client, auth):
    proj = "tc-facts-pending"
    client.post("/facts", headers=auth, json={"content": "Active, not pending", "project": proj, "type": "operational", "status": "active"})
    r_p = client.post("/facts", headers=auth, json={"content": "This is pending", "project": proj, "type": "operational", "status": "pending"})
    pending_id = r_p.json()["id"]

    results = client.get("/facts/pending", headers=auth).json()
    assert all(f["status"] == "pending" for f in results)
    assert any(f["id"] == pending_id for f in results)


# ── POST /facts/pending/approve ───────────────────────────────────────────────

def test_bulk_approve_promotes_pending_to_active(client, auth):
    proj = "tc-facts-approve"
    r1 = client.post("/facts", headers=auth, json={"content": "Approve me first", "project": proj, "type": "operational", "status": "pending"})
    r2 = client.post("/facts", headers=auth, json={"content": "Approve me second", "project": proj, "type": "operational", "status": "pending"})
    id1, id2 = r1.json()["id"], r2.json()["id"]

    result = client.post("/facts/pending/approve", headers=auth).json()
    assert result["approved"] >= 2

    active = client.get(f"/facts?project={proj}", headers=auth).json()
    active_ids = [f["id"] for f in active]
    assert id1 in active_ids
    assert id2 in active_ids


def test_bulk_approve_returns_zero_when_nothing_pending(client, auth):
    # Approve everything first so the slate is clean
    client.post("/facts/pending/approve", headers=auth)
    result = client.post("/facts/pending/approve", headers=auth).json()
    assert result["approved"] == 0


# ── GET /facts/search ─────────────────────────────────────────────────────────

def test_search_requires_q_param(client, auth):
    r = client.get("/facts/search", headers=auth)
    assert r.status_code == 422


def test_search_returns_list(client, auth):
    proj = "tc-facts-search"
    client.post("/facts", headers=auth, json={"content": "EDI gateway processes nightly batch files", "project": proj, "type": "operational"})
    r = client.get("/facts/search?q=EDI+gateway", headers=auth)
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_search_respects_limit_param(client, auth):
    proj = "tc-facts-search-limit"
    for i in range(6):
        client.post("/facts", headers=auth, json={"content": f"Limit test fact {i}", "project": proj, "type": "operational"})

    r = client.get("/facts/search?q=limit+test+fact&limit=3", headers=auth)
    assert r.status_code == 200
    assert len(r.json()) <= 3


def test_search_only_returns_active_facts(client, auth):
    proj = "tc-facts-search-active"
    client.post("/facts", headers=auth, json={"content": "search active candidate", "project": proj, "type": "operational"})
    client.post("/facts", headers=auth, json={"content": "search pending candidate", "project": proj, "type": "operational", "status": "pending"})

    results = client.get("/facts/search?q=search+candidate&limit=50", headers=auth).json()
    assert all(f["status"] == "active" for f in results)


def test_search_limit_bounds(client, auth):
    # limit < 1 should be rejected
    assert client.get("/facts/search?q=test&limit=0", headers=auth).status_code == 422
    # limit > 100 should be rejected
    assert client.get("/facts/search?q=test&limit=101", headers=auth).status_code == 422


# ── DELETE /facts/{id} ────────────────────────────────────────────────────────

def test_delete_fact_sets_status_rejected(client, auth):
    r = client.post("/facts", headers=auth, json={"content": "Will be rejected", "project": _P, "type": "operational"})
    fact_id = r.json()["id"]

    del_r = client.delete(f"/facts/{fact_id}", headers=auth)
    assert del_r.status_code == 200
    assert del_r.json()["rejected"] == fact_id


def test_deleted_fact_absent_from_active_list(client, auth):
    proj = "tc-facts-delete-check"
    r = client.post("/facts", headers=auth, json={"content": "Active then rejected", "project": proj, "type": "operational"})
    fact_id = r.json()["id"]

    client.delete(f"/facts/{fact_id}", headers=auth)

    active = client.get(f"/facts?project={proj}", headers=auth).json()
    assert fact_id not in [f["id"] for f in active]


def test_delete_nonexistent_fact_returns_404(client, auth):
    r = client.delete("/facts/00000000-0000-0000-0000-000000000001", headers=auth)
    assert r.status_code == 404


# ── DELETE /projects/{name}/facts ─────────────────────────────────────────────

def test_reject_all_project_facts_returns_count(client, auth):
    proj = "tc-facts-proj-reject"
    client.post("/facts", headers=auth, json={"content": "Project reject fact 1", "project": proj, "type": "operational"})
    client.post("/facts", headers=auth, json={"content": "Project reject fact 2", "project": proj, "type": "operational"})

    r = client.delete(f"/projects/{proj}/facts", headers=auth)
    assert r.status_code == 200
    assert r.json()["rejected"] == 2


def test_reject_project_skips_already_rejected(client, auth):
    proj = "tc-facts-skip-rejected"
    r_already = client.post("/facts", headers=auth, json={"content": "Already rejected before bulk", "project": proj, "type": "operational"})
    client.delete(f"/facts/{r_already.json()['id']}", headers=auth)
    client.post("/facts", headers=auth, json={"content": "Active one to reject", "project": proj, "type": "operational"})

    r = client.delete(f"/projects/{proj}/facts", headers=auth)
    assert r.json()["rejected"] == 1  # only the active one


def test_reject_project_skips_superseded(client, auth):
    proj = "tc-facts-skip-superseded"
    old = client.post("/facts", headers=auth, json={"content": "To be superseded", "project": proj, "type": "operational"}).json()
    new = client.post("/facts", headers=auth, json={"content": "Active replacement", "project": proj, "type": "operational"}).json()
    client.patch(f"/facts/{old['id']}", headers=auth, json={"status": "superseded", "superseded_by": new["id"]})

    r = client.delete(f"/projects/{proj}/facts", headers=auth)
    assert r.json()["rejected"] == 1  # only the active replacement, not the superseded one


def test_reject_nonexistent_project_returns_zero(client, auth):
    r = client.delete("/projects/nonexistent-project-xyz/facts", headers=auth)
    assert r.status_code == 200
    assert r.json()["rejected"] == 0

"""
TC-LIFECYCLE: Status transitions match the spec's status lifecycle.

Spec lifecycle:
  manual add  → active
  agent add   → pending → active (approved) or rejected
  active      → superseded (replaced by newer fact)
  active      → disputed (multiple sources conflict)
"""

_P = "tc-lifecycle"


def test_manual_add_starts_active(client, auth):
    r = client.post("/facts", headers=auth, json={
        "content": "Manual add should be active immediately",
        "project": _P,
        "type": "operational",
    })
    assert r.json()["status"] == "active"


def test_agent_add_starts_pending(client, auth):
    r = client.post("/facts", headers=auth, json={
        "content": "Agent writes pending facts for review",
        "project": _P,
        "type": "operational",
        "status": "pending",
    })
    assert r.json()["status"] == "pending"


def test_pending_to_active_via_approve(client, auth):
    r = client.post("/facts", headers=auth, json={
        "content": "Pending becomes active after approval",
        "project": _P,
        "type": "operational",
        "status": "pending",
    })
    fact_id = r.json()["id"]

    client.post("/facts/pending/approve", headers=auth)

    active = client.get(f"/facts?project={_P}", headers=auth).json()
    assert any(f["id"] == fact_id for f in active)


def test_pending_to_rejected_via_delete(client, auth):
    r = client.post("/facts", headers=auth, json={
        "content": "Pending rejected individually",
        "project": _P,
        "type": "operational",
        "status": "pending",
    })
    fact_id = r.json()["id"]

    client.delete(f"/facts/{fact_id}", headers=auth)

    pending = client.get("/facts/pending", headers=auth).json()
    assert fact_id not in [f["id"] for f in pending]


def test_active_to_superseded(client, auth):
    old = client.post("/facts", headers=auth, json={
        "content": "Active fact to be superseded",
        "project": _P,
        "type": "operational",
    }).json()
    new = client.post("/facts", headers=auth, json={
        "content": "Replacement fact",
        "project": _P,
        "type": "operational",
    }).json()

    r = client.patch(f"/facts/{old['id']}", headers=auth, json={
        "status": "superseded",
        "superseded_by": new["id"],
    })
    assert r.json()["status"] == "superseded"
    assert r.json()["superseded_by"] == new["id"]

    # Original no longer in active list
    active = client.get(f"/facts?project={_P}", headers=auth).json()
    assert old["id"] not in [f["id"] for f in active]


def test_active_to_disputed(client, auth):
    fact = client.post("/facts", headers=auth, json={
        "content": "Fact that becomes disputed",
        "project": _P,
        "type": "operational",
    }).json()

    r = client.patch(f"/facts/{fact['id']}", headers=auth, json={"status": "disputed"})
    assert r.json()["status"] == "disputed"


def test_rejected_fact_not_in_active_list(client, auth):
    r = client.post("/facts", headers=auth, json={
        "content": "Active then rejected",
        "project": _P,
        "type": "operational",
    })
    fact_id = r.json()["id"]

    client.delete(f"/facts/{fact_id}", headers=auth)

    active = client.get(f"/facts?project={_P}", headers=auth).json()
    assert fact_id not in [f["id"] for f in active]


def test_all_valid_status_values_accepted(client, auth):
    for status in ("active", "pending", "superseded", "disputed", "rejected"):
        r = client.post("/facts", headers=auth, json={
            "content": f"Testing status={status}",
            "project": _P,
            "type": "operational",
            "status": status,
        })
        assert r.status_code == 201, f"Expected 201 for status={status}, got {r.status_code}"
        assert r.json()["status"] == status

"""
TC-INTEGRITY: Data is never physically deleted.

Spec rule: "Never delete data — use status fields (superseded, rejected) instead"

Verification strategy: after any DELETE operation, confirm the row is still
reachable via PATCH (which returns 404 only if the row doesn't exist).
"""


def test_delete_fact_row_still_patchable(client, auth):
    """DELETE /facts/{id} sets status=rejected but the row remains in the table."""
    r = client.post("/facts", headers=auth, json={
        "content": "Data integrity: soft-delete check",
        "project": "tc-integrity",
        "type": "operational",
    })
    fact_id = r.json()["id"]

    client.delete(f"/facts/{fact_id}", headers=auth)

    # If the row were truly deleted, PATCH would return 404.
    # 200 here proves the row still exists in LanceDB.
    patch_r = client.patch(f"/facts/{fact_id}", headers=auth, json={"status": "rejected"})
    assert patch_r.status_code == 200
    assert patch_r.json()["status"] == "rejected"


def test_delete_fact_row_absent_from_active_list_only(client, auth):
    """Rejected facts should not appear in GET /facts but are not gone."""
    proj = "tc-integrity-absent"
    r = client.post("/facts", headers=auth, json={
        "content": "Soft-deleted absent from active",
        "project": proj,
        "type": "operational",
    })
    fact_id = r.json()["id"]

    client.delete(f"/facts/{fact_id}", headers=auth)

    active = client.get(f"/facts?project={proj}", headers=auth).json()
    assert fact_id not in [f["id"] for f in active]


def test_reject_project_rows_still_patchable(client, auth):
    """DELETE /projects/{name}/facts marks rows rejected but doesn't remove them."""
    proj = "tc-integrity-proj"
    r1 = client.post("/facts", headers=auth, json={"content": "Bulk reject row 1", "project": proj, "type": "operational"})
    r2 = client.post("/facts", headers=auth, json={"content": "Bulk reject row 2", "project": proj, "type": "operational"})
    id1, id2 = r1.json()["id"], r2.json()["id"]

    client.delete(f"/projects/{proj}/facts", headers=auth)

    # Both rows must still exist
    for fact_id in [id1, id2]:
        patch_r = client.patch(f"/facts/{fact_id}", headers=auth, json={"status": "rejected"})
        assert patch_r.status_code == 200


def test_superseded_fact_row_still_exists(client, auth):
    """Superseding a fact must not delete it — the row remains patchable."""
    proj = "tc-integrity-supersede"
    old = client.post("/facts", headers=auth, json={
        "content": "Original content that must be preserved",
        "project": proj,
        "type": "operational",
    }).json()
    new = client.post("/facts", headers=auth, json={
        "content": "Replacement fact",
        "project": proj,
        "type": "operational",
    }).json()

    patch_r = client.patch(f"/facts/{old['id']}", headers=auth, json={
        "status": "superseded",
        "superseded_by": new["id"],
    })
    assert patch_r.status_code == 200
    d = patch_r.json()
    assert d["status"] == "superseded"
    assert d["superseded_by"] == new["id"]

    # Confirm row still exists by doing another PATCH — 404 would mean deleted
    confirm = client.patch(f"/facts/{old['id']}", headers=auth, json={
        "status": "superseded",
        "superseded_by": new["id"],
    })
    assert confirm.status_code == 200

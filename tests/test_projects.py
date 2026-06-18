"""
TC-PROJ: Project listing, fact counts, and summaries.

Spec endpoints:
  GET /projects
  GET /projects/{name}/summary
  POST /projects/{name}/summary
"""


def test_get_projects_includes_known_project(client, auth):
    proj = "tc-proj-listing"
    client.post("/facts", headers=auth, json={"content": "Fact ensures project exists", "project": proj, "type": "operational"})

    r = client.get("/projects", headers=auth)
    assert r.status_code == 200
    names = [p["project"] for p in r.json()]
    assert proj in names


def test_get_projects_correct_active_and_pending_counts(client, auth):
    proj = "tc-proj-counts"
    client.post("/facts", headers=auth, json={"content": "Active count A", "project": proj, "type": "operational"})
    client.post("/facts", headers=auth, json={"content": "Active count B", "project": proj, "type": "operational"})
    client.post("/facts", headers=auth, json={"content": "Pending count", "project": proj, "type": "operational", "status": "pending"})

    projects = client.get("/projects", headers=auth).json()
    p = next(x for x in projects if x["project"] == proj)
    assert p["active"] == 2
    assert p["pending"] == 1
    assert p["disputed"] == 0


def test_get_projects_rejected_facts_not_counted(client, auth):
    proj = "tc-proj-rejected-count"
    client.post("/facts", headers=auth, json={"content": "Active stays", "project": proj, "type": "operational"})
    r = client.post("/facts", headers=auth, json={"content": "Gets rejected", "project": proj, "type": "operational"})
    client.delete(f"/facts/{r.json()['id']}", headers=auth)

    projects = client.get("/projects", headers=auth).json()
    p = next(x for x in projects if x["project"] == proj)
    assert p["active"] == 1


def test_get_projects_superseded_facts_not_counted(client, auth):
    proj = "tc-proj-superseded-count"
    old = client.post("/facts", headers=auth, json={"content": "Will be superseded", "project": proj, "type": "operational"}).json()
    new = client.post("/facts", headers=auth, json={"content": "The replacement", "project": proj, "type": "operational"}).json()
    client.patch(f"/facts/{old['id']}", headers=auth, json={"status": "superseded", "superseded_by": new["id"]})

    projects = client.get("/projects", headers=auth).json()
    p = next(x for x in projects if x["project"] == proj)
    assert p["active"] == 1  # only the replacement


def test_get_projects_disputed_facts_counted(client, auth):
    proj = "tc-proj-disputed-count"
    fact = client.post("/facts", headers=auth, json={"content": "Becomes disputed", "project": proj, "type": "operational"}).json()
    client.patch(f"/facts/{fact['id']}", headers=auth, json={"status": "disputed"})

    projects = client.get("/projects", headers=auth).json()
    p = next(x for x in projects if x["project"] == proj)
    assert p["disputed"] == 1
    assert p["active"] == 0


def test_get_projects_sorted_alphabetically(client, auth):
    for proj in ["zebra-proj", "alpha-proj", "mango-proj"]:
        client.post("/facts", headers=auth, json={"content": f"Fact in {proj}", "project": proj, "type": "operational"})

    projects = client.get("/projects", headers=auth).json()
    names = [p["project"] for p in projects]
    assert names == sorted(names)


def test_get_projects_response_schema(client, auth):
    proj = "tc-proj-schema"
    client.post("/facts", headers=auth, json={"content": "Schema check fact", "project": proj, "type": "operational"})

    projects = client.get("/projects", headers=auth).json()
    p = next(x for x in projects if x["project"] == proj)
    assert set(p.keys()) == {"project", "active", "pending", "disputed"}


# ── GET /projects/{name}/summary ──────────────────────────────────────────────

def test_get_summary_returns_latest(client, auth):
    proj = "tc-proj-summary-latest"
    client.post(f"/projects/{proj}/summary", headers=auth, json={"summary": "Older summary", "fact_count": 1})
    client.post(f"/projects/{proj}/summary", headers=auth, json={"summary": "Newest summary", "fact_count": 3})

    r = client.get(f"/projects/{proj}/summary", headers=auth)
    assert r.status_code == 200
    assert r.json()["summary"] == "Newest summary"


def test_get_summary_no_summaries_returns_404(client, auth):
    r = client.get("/projects/never-had-a-summary-xyz/summary", headers=auth)
    assert r.status_code == 404


# ── POST /projects/{name}/summary ─────────────────────────────────────────────

def test_create_summary_returns_201(client, auth):
    proj = "tc-proj-summary-create"
    r = client.post(f"/projects/{proj}/summary", headers=auth, json={
        "summary": "Comprehensive summary paragraph here.",
        "fact_count": 7,
    })
    assert r.status_code == 201
    d = r.json()
    assert d["id"]
    assert d["project"] == proj
    assert d["summary"] == "Comprehensive summary paragraph here."
    assert d["fact_count"] == 7
    assert d["created_at"]


def test_create_summary_missing_fields_returns_422(client, auth):
    r = client.post("/projects/p/summary", headers=auth, json={"summary": "No fact_count"})
    assert r.status_code == 422

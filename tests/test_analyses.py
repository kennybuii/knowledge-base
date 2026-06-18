"""
TC-ANALYSES: Call analysis CRUD.

Spec endpoints:
  POST /analyses
  GET /analyses?project=
  GET /analyses/{id}

Spec data model: source, project, call_date, participants (JSON array),
  problem_statement, root_causes (JSON array), key_decisions (JSON array),
  action_items (JSON array of dicts), quality_score, created_at
"""

_FULL_PAYLOAD = {
    "source": "call_2024-03-15.txt",
    "project": "tc-analyses",
    "call_date": "2024-03-15",
    "participants": ["Alice", "Bob"],
    "problem_statement": "EDI system outage during peak hours caused shipment delays.",
    "root_causes": ["Network timeout", "Missing retry logic in the adapter"],
    "key_decisions": ["Add exponential backoff", "Schedule post-mortem for Friday"],
    "action_items": [
        {"who": "Alice", "what": "Implement retry logic", "by_when": "2024-03-22"},
        {"who": "Bob", "what": "Draft post-mortem agenda", "by_when": "2024-03-18"},
    ],
    "quality_score": 0.85,
}


# ── POST /analyses ────────────────────────────────────────────────────────────

def test_create_analysis_returns_201(client, auth):
    r = client.post("/analyses", headers=auth, json=_FULL_PAYLOAD)
    assert r.status_code == 201


def test_create_analysis_response_fields(client, auth):
    r = client.post("/analyses", headers=auth, json=_FULL_PAYLOAD)
    d = r.json()
    assert d["id"]
    assert d["source"] == "call_2024-03-15.txt"
    assert d["project"] == "tc-analyses"
    assert d["call_date"] == "2024-03-15"
    assert d["quality_score"] == 0.85
    assert d["created_at"]


def test_create_analysis_list_fields_are_deserialized(client, auth):
    r = client.post("/analyses", headers=auth, json=_FULL_PAYLOAD)
    d = r.json()
    assert isinstance(d["participants"], list)
    assert "Alice" in d["participants"]
    assert isinstance(d["root_causes"], list)
    assert isinstance(d["key_decisions"], list)
    assert isinstance(d["action_items"], list)
    assert d["action_items"][0]["who"] == "Alice"


def test_create_analysis_minimal_payload(client, auth):
    r = client.post("/analyses", headers=auth, json={
        "source": "minimal.txt",
        "project": "tc-analyses-min",
    })
    assert r.status_code == 201
    d = r.json()
    assert d["participants"] == []
    assert d["root_causes"] == []
    assert d["key_decisions"] == []
    assert d["action_items"] == []
    assert d["quality_score"] == 0.0
    assert d["call_date"] == ""
    assert d["problem_statement"] == ""


def test_create_analysis_missing_source_returns_422(client, auth):
    r = client.post("/analyses", headers=auth, json={"project": "p"})
    assert r.status_code == 422


def test_create_analysis_missing_project_returns_422(client, auth):
    r = client.post("/analyses", headers=auth, json={"source": "f.txt"})
    assert r.status_code == 422


# ── GET /analyses ─────────────────────────────────────────────────────────────

def test_list_analyses_returns_list(client, auth):
    r = client.get("/analyses", headers=auth)
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_list_analyses_sorted_newest_first(client, auth):
    proj = "tc-analyses-sort"
    for i in range(3):
        client.post("/analyses", headers=auth, json={"source": f"call_{i}.txt", "project": proj})

    results = client.get(f"/analyses?project={proj}", headers=auth).json()
    assert len(results) == 3
    dates = [a["created_at"] for a in results]
    assert dates == sorted(dates, reverse=True)


def test_list_analyses_filter_by_project(client, auth):
    proj_a = "tc-analyses-filter-a"
    proj_b = "tc-analyses-filter-b"
    client.post("/analyses", headers=auth, json={"source": "a.txt", "project": proj_a})
    client.post("/analyses", headers=auth, json={"source": "b.txt", "project": proj_b})

    results = client.get(f"/analyses?project={proj_a}", headers=auth).json()
    assert all(a["project"] == proj_a for a in results)
    assert not any(a["project"] == proj_b for a in results)


# ── GET /analyses/{id} ────────────────────────────────────────────────────────

def test_get_analysis_by_id(client, auth):
    r = client.post("/analyses", headers=auth, json=_FULL_PAYLOAD)
    analysis_id = r.json()["id"]

    r2 = client.get(f"/analyses/{analysis_id}", headers=auth)
    assert r2.status_code == 200
    assert r2.json()["id"] == analysis_id
    assert r2.json()["source"] == "call_2024-03-15.txt"


def test_get_analysis_nonexistent_returns_404(client, auth):
    r = client.get("/analyses/00000000-0000-0000-0000-000000000999", headers=auth)
    assert r.status_code == 404

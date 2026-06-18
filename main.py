import json
import os
import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

import lancedb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Security
from fastapi.security.api_key import APIKeyHeader
from pydantic import BaseModel, Field
from sentence_transformers import SentenceTransformer

load_dotenv()

API_KEY = os.environ["API_KEY"]
LANCEDB_PATH = os.getenv("LANCEDB_PATH", "./lancedb_data")

app = FastAPI(title="Knowledge Base API")
model = SentenceTransformer("all-MiniLM-L6-v2")
VECTOR_DIM = 384

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=True)


def require_api_key(key: str = Security(api_key_header)):
    if key != API_KEY:
        raise HTTPException(status_code=403, detail="Invalid API key")
    return key


db = lancedb.connect(LANCEDB_PATH)

SCHEMA = pa.schema([
    pa.field("id", pa.string()),
    pa.field("content", pa.string()),
    pa.field("project", pa.string()),
    pa.field("type", pa.string()),
    pa.field("source", pa.string()),
    pa.field("created_at", pa.string()),
    pa.field("status", pa.string()),
    pa.field("superseded_by", pa.string()),
    pa.field("vector", pa.list_(pa.float32(), VECTOR_DIM)),
])

if "facts" not in db.table_names():
    table = db.create_table("facts", schema=SCHEMA)
else:
    table = db.open_table("facts")

SUMMARIES_SCHEMA = pa.schema([
    pa.field("id", pa.string()),
    pa.field("project", pa.string()),
    pa.field("summary", pa.string()),
    pa.field("fact_count", pa.int64()),
    pa.field("created_at", pa.string()),
])

if "summaries" not in db.table_names():
    summaries_table = db.create_table("summaries", schema=SUMMARIES_SCHEMA)
else:
    summaries_table = db.open_table("summaries")

ANALYSES_SCHEMA = pa.schema([
    pa.field("id", pa.string()),
    pa.field("source", pa.string()),
    pa.field("project", pa.string()),
    pa.field("call_date", pa.string()),
    pa.field("participants", pa.string()),
    pa.field("problem_statement", pa.string()),
    pa.field("root_causes", pa.string()),
    pa.field("key_decisions", pa.string()),
    pa.field("action_items", pa.string()),
    pa.field("quality_score", pa.float64()),
    pa.field("created_at", pa.string()),
])

if "call_analyses" not in db.table_names():
    analyses_table = db.create_table("call_analyses", schema=ANALYSES_SCHEMA)
else:
    analyses_table = db.open_table("call_analyses")


FactType = Literal["operational", "conceptual"]
FactStatus = Literal["active", "pending", "superseded", "disputed", "rejected"]


class FactIn(BaseModel):
    content: str
    project: str
    type: FactType
    source: str = ""
    status: FactStatus = "active"


class StatusPatch(BaseModel):
    status: FactStatus
    superseded_by: Optional[str] = None


class FactOut(BaseModel):
    id: str
    content: str
    project: str
    type: str
    source: str
    created_at: str
    status: str
    superseded_by: str


class SummaryIn(BaseModel):
    summary: str
    fact_count: int


class SummaryOut(BaseModel):
    id: str
    project: str
    summary: str
    fact_count: int
    created_at: str


class ProjectOut(BaseModel):
    project: str
    active: int
    pending: int
    disputed: int


class AnalysisIn(BaseModel):
    source: str
    project: str
    call_date: str = ""
    participants: list[str] = []
    problem_statement: str = ""
    root_causes: list[str] = []
    key_decisions: list[str] = []
    action_items: list[dict] = []
    quality_score: float = 0.0


class AnalysisOut(BaseModel):
    id: str
    source: str
    project: str
    call_date: str
    participants: list
    problem_statement: str
    root_causes: list
    key_decisions: list
    action_items: list
    quality_score: float
    created_at: str


def _row_to_fact(row: dict) -> FactOut:
    return FactOut(
        id=row["id"],
        content=row["content"],
        project=row["project"],
        type=row["type"],
        source=row["source"] or "",
        created_at=row["created_at"],
        status=row["status"],
        superseded_by=row.get("superseded_by") or "",
    )


def _row_to_analysis(row: dict) -> AnalysisOut:
    return AnalysisOut(
        id=row["id"],
        source=row["source"],
        project=row["project"],
        call_date=row.get("call_date") or "",
        participants=json.loads(row.get("participants") or "[]"),
        problem_statement=row.get("problem_statement") or "",
        root_causes=json.loads(row.get("root_causes") or "[]"),
        key_decisions=json.loads(row.get("key_decisions") or "[]"),
        action_items=json.loads(row.get("action_items") or "[]"),
        quality_score=float(row.get("quality_score") or 0.0),
        created_at=row["created_at"],
    )


def _embed(text: str) -> list[float]:
    vec = model.encode(text, normalize_embeddings=True)
    return vec.astype(np.float32).tolist()


@app.post("/facts", response_model=FactOut, status_code=201, dependencies=[Depends(require_api_key)])
def add_fact(fact: FactIn):
    fact_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    vector = _embed(fact.content)
    row = {
        "id": fact_id,
        "content": fact.content,
        "project": fact.project,
        "type": fact.type,
        "source": fact.source,
        "created_at": now,
        "status": fact.status,
        "superseded_by": "",
        "vector": vector,
    }
    table.add([row])
    return _row_to_fact(row)


@app.get("/facts", response_model=list[FactOut], dependencies=[Depends(require_api_key)])
def list_facts(project: Optional[str] = Query(None)):
    tbl = table.to_arrow()
    mask = pc.equal(tbl["status"], "active")
    if project:
        mask = pc.and_(mask, pc.equal(tbl["project"], project))
    return [_row_to_fact(r) for r in tbl.filter(mask).to_pylist()]


@app.patch("/facts/{fact_id}", response_model=FactOut, dependencies=[Depends(require_api_key)])
def update_status(fact_id: str, patch: StatusPatch):
    tbl = table.to_arrow()
    matches = tbl.filter(pc.equal(tbl["id"], fact_id))
    if len(matches) == 0:
        raise HTTPException(status_code=404, detail="Fact not found")

    superseded_by = patch.superseded_by or ""
    table.update(
        where=f"id = '{fact_id}'",
        values={"status": patch.status, "superseded_by": superseded_by},
    )

    updated = table.to_arrow()
    row = updated.filter(pc.equal(updated["id"], fact_id)).to_pylist()[0]
    return _row_to_fact(row)


@app.get("/facts/search", response_model=list[FactOut], dependencies=[Depends(require_api_key)])
def search_facts(q: str = Query(..., min_length=1), limit: int = Query(10, ge=1, le=100)):
    vector = _embed(q)
    results = (
        table.search(vector)
        .where("status = 'active'")
        .limit(limit)
        .to_arrow()
    )
    return [_row_to_fact(r) for r in results.to_pylist()]


@app.get("/facts/pending", response_model=list[FactOut], dependencies=[Depends(require_api_key)])
def list_pending_facts():
    tbl = table.to_arrow()
    mask = pc.equal(tbl["status"], "pending")
    return [_row_to_fact(r) for r in tbl.filter(mask).to_pylist()]


@app.post("/facts/pending/approve", dependencies=[Depends(require_api_key)])
def approve_all_pending():
    tbl = table.to_arrow()
    pending = tbl.filter(pc.equal(tbl["status"], "pending")).to_pylist()
    if not pending:
        return {"approved": 0}
    for row in pending:
        table.update(where=f"id = '{row['id']}'", values={"status": "active"})
    return {"approved": len(pending)}


@app.delete("/facts/{fact_id}", dependencies=[Depends(require_api_key)])
def reject_fact(fact_id: str):
    tbl = table.to_arrow()
    if len(tbl.filter(pc.equal(tbl["id"], fact_id))) == 0:
        raise HTTPException(status_code=404, detail="Fact not found")
    table.update(where=f"id = '{fact_id}'", values={"status": "rejected"})
    return {"rejected": fact_id}


@app.delete("/projects/{name}/facts", dependencies=[Depends(require_api_key)])
def reject_project_facts(name: str):
    tbl = table.to_arrow()
    rows = tbl.filter(pc.equal(tbl["project"], name)).to_pylist()
    active = [r for r in rows if r["status"] not in ("rejected", "superseded")]
    if not active:
        return {"rejected": 0}
    for row in active:
        table.update(where=f"id = '{row['id']}'", values={"status": "rejected"})
    return {"rejected": len(active)}


@app.get("/projects", response_model=list[ProjectOut], dependencies=[Depends(require_api_key)])
def list_projects():
    tbl = table.to_arrow()
    projects: dict[str, dict] = {}
    for row in tbl.to_pylist():
        p = row["project"]
        s = row["status"]
        if p not in projects:
            projects[p] = {"project": p, "active": 0, "pending": 0, "disputed": 0}
        if s in ("active", "pending", "disputed"):
            projects[p][s] += 1
    return sorted(projects.values(), key=lambda x: x["project"])


@app.get("/projects/{name}/summary", response_model=SummaryOut, dependencies=[Depends(require_api_key)])
def get_project_summary(name: str):
    tbl = summaries_table.to_arrow()
    rows = tbl.filter(pc.equal(tbl["project"], name)).to_pylist()
    if not rows:
        raise HTTPException(status_code=404, detail="No summary found for project")
    rows.sort(key=lambda r: r["created_at"], reverse=True)
    return rows[0]


@app.post("/projects/{name}/summary", response_model=SummaryOut, status_code=201, dependencies=[Depends(require_api_key)])
def create_project_summary(name: str, body: SummaryIn):
    row = {
        "id": str(uuid.uuid4()),
        "project": name,
        "summary": body.summary,
        "fact_count": body.fact_count,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    summaries_table.add([row])
    return row


@app.post("/analyses", response_model=AnalysisOut, status_code=201, dependencies=[Depends(require_api_key)])
def create_analysis(body: AnalysisIn):
    row = {
        "id": str(uuid.uuid4()),
        "source": body.source,
        "project": body.project,
        "call_date": body.call_date,
        "participants": json.dumps(body.participants),
        "problem_statement": body.problem_statement,
        "root_causes": json.dumps(body.root_causes),
        "key_decisions": json.dumps(body.key_decisions),
        "action_items": json.dumps(body.action_items),
        "quality_score": body.quality_score,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    analyses_table.add([row])
    return _row_to_analysis(row)


@app.get("/analyses", response_model=list[AnalysisOut], dependencies=[Depends(require_api_key)])
def list_analyses(project: Optional[str] = Query(None)):
    tbl = analyses_table.to_arrow()
    if project:
        tbl = tbl.filter(pc.equal(tbl["project"], project))
    rows = sorted(tbl.to_pylist(), key=lambda r: r["created_at"], reverse=True)
    return [_row_to_analysis(r) for r in rows]


@app.get("/analyses/{analysis_id}", response_model=AnalysisOut, dependencies=[Depends(require_api_key)])
def get_analysis(analysis_id: str):
    tbl = analyses_table.to_arrow()
    rows = tbl.filter(pc.equal(tbl["id"], analysis_id)).to_pylist()
    if not rows:
        raise HTTPException(status_code=404, detail="Analysis not found")
    return _row_to_analysis(rows[0])


@app.post("/auth", dependencies=[Depends(require_api_key)])
def auth():
    return {"status": "ok"}

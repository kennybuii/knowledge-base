# Knowledge Base — Project Spec

## Overview

A personal semantic knowledge base that extracts, stores, and maintains facts from transcripts and conversations. Facts are versioned — when something believed to be true turns out to be wrong, the old fact is superseded and a new one written in its place. The system learns over time rather than just accumulating notes.

Accessible from any personal device over a private Tailscale network. No public hosting, no cloud database, no ongoing cost beyond Claude API usage.

---

## Architecture

```
You drop transcript into ~/knowledge-base/transcripts/
        ↓
watcher.py detects new file (always running via launchd)
        ↓
audit_agent.py (called by watcher, not persistent)
├── normalize transcript using correction dictionary
├── quality gate — reject if too poor
├── extract: problem statement, root causes, decisions, action items
├── atomicity check — split compound facts into single facts
├── contradiction pre-check against active facts
└── returns: cleaned transcript + structured analysis + candidate facts
        ↓
agent.py (called by watcher only if audit passes)
├── receives candidate facts from auditor (not raw transcript)
├── reconciliation — dedup, classify (new/confirming/contradicting/disputed)
└── writes non-confirming facts as pending
        ↓
watcher.py moves transcript to transcripts/processed/
        ↓
browser UI — you review and approve pending facts
        ↓
approved facts become active and queryable
```

### Always running (launchd)
- **uvicorn** — API server on port 8000
- **watcher.py** — monitors transcripts/ for new files

### On-demand (called by watcher)
- **audit_agent.py** — runs when a new transcript lands
- **agent.py** — runs after audit passes
- **cli.py** — manual paste mode, called by you

---

## Stack

| Layer | Technology | Notes |
|---|---|---|
| Language | Python 3.14 | Homebrew-managed, not system Python |
| Web framework | FastAPI | Auto docs at `/docs` |
| Server | Uvicorn | Persistent via launchd |
| Vector database | LanceDB 0.33.0 | Embedded, `./lancedb_data/` |
| Embedding model | sentence-transformers `all-MiniLM-L6-v2` | Local, 384-dim, no API calls |
| Agent model | Anthropic `claude-sonnet-4-6` | Audit, extraction, reconciliation, summarization |
| Config | python-dotenv | Loads `.env` at startup |
| Folder watching | watchdog | Monitors `./transcripts/` |
| Process management | launchd | Keeps uvicorn and watcher persistent |

---

## Environment variables (`.env`)

```
API_KEY=                  # X-API-Key header required on all endpoints
LANCEDB_PATH=./lancedb_data
ANTHROPIC_API_KEY=        # All Claude API calls
KB_API_URL=http://127.0.0.1:8000
```

`.env` is never committed to version control.

---

## Data model

### Facts table (`facts`)

| Field | Type | Notes |
|---|---|---|
| `id` | string | UUID, auto-generated |
| `content` | string | Single atomic fact in plain text |
| `project` | string | e.g. `rivian`, `pw`, `general` |
| `type` | string | `operational` or `conceptual` |
| `source` | string | Transcript filename or `manual` |
| `created_at` | string | ISO 8601 UTC |
| `status` | string | `active`, `pending`, `superseded`, `disputed`, `rejected` |
| `superseded_by` | string | ID of replacement fact, empty if none |
| `vector` | float32[384] | MiniLM embedding of `content` |

**Status lifecycle:**
```
manual add  → active
agent add   → pending → active (approved) or rejected
active      → superseded (replaced by newer fact)
active      → disputed (multiple sources conflict)
```

### Summaries table (`summaries`)

| Field | Type | Notes |
|---|---|---|
| `id` | string | UUID |
| `project` | string | Project this summary covers |
| `summary` | string | Claude-generated prose paragraph |
| `fact_count` | int | Active facts at time of generation |
| `created_at` | string | ISO 8601 UTC |

### Call analyses table (`call_analyses`)

| Field | Type | Notes |
|---|---|---|
| `id` | string | UUID |
| `source` | string | Original transcript filename |
| `project` | string | |
| `call_date` | string | Extracted or inferred from filename |
| `participants` | string | JSON array of names |
| `problem_statement` | string | What the call was actually about |
| `root_causes` | string | JSON array of identified root causes |
| `key_decisions` | string | JSON array of decisions made |
| `action_items` | string | JSON array — who, what, by when |
| `quality_score` | float | 0.0-1.0, auditor confidence in transcript quality |
| `created_at` | string | ISO 8601 UTC |

### Correction dictionary (`corrections.json`)

Flat JSON file at `~/knowledge-base/corrections.json`. Maps misheard words to correct domain terms. Loaded by audit_agent.py on every run. Add to this over time as you catch new mishearings.

```json
{
  "ramirez": "Rymis",
  "edw": "EDI",
  "rtec": "RTC",
  "delfor": "Delfor",
  "koushick": "Koushik"
}
```

---

## API endpoints

All endpoints require `X-API-Key` header.

### Facts
- `POST /facts` — add a fact; defaults to `active` for manual adds, `pending` for agent adds
- `GET /facts?project=` — list active facts, filterable by project
- `PATCH /facts/{id}` — update status and/or superseded_by
- `GET /facts/pending` — list all facts with status `pending`
- `POST /facts/pending/approve` — bulk approve all pending facts (sets all to `active`)
- `GET /facts/search?q=&limit=` — semantic search over active facts
- `DELETE /facts/{id}` — reject a single fact (sets status to `rejected`; data never deleted)
- `DELETE /projects/{name}/facts` — reject all non-rejected facts for a project

### Projects
- `GET /projects` — list all projects with fact counts (active, pending, disputed)
- `GET /projects/{name}/summary` — return latest saved summary for a project
- `POST /projects/{name}/summary` — save a new summary (used by agent)

### Call analyses
- `POST /analyses` — save a call analysis (used by audit_agent after structured analysis step)
- `GET /analyses?project=` — list call analyses, filterable by project, sorted newest first
- `GET /analyses/{id}` — get a specific call analysis

### Auth
- `POST /auth` — validate API key; returns 200 or 403

---

## File structure

```
knowledge-base/
├── main.py                        # FastAPI app — all API endpoints
├── agents/
│   ├── __init__.py
│   ├── audit_agent.py             # Transcript audit and normalization
│   ├── agent.py                   # Fact extraction, reconciliation, summarization
│   ├── watcher.py                 # Folder watcher — calls audit then agent
│   └── cli.py                     # Manual paste mode (two blank lines to submit)
├── corrections.json               # Domain correction dictionary
├── static/
│   └── index.html                 # Browser UI
├── transcripts/
│   ├── processed/                 # Watcher moves files here after processing
│   └── rejected/                  # Auditor moves files here if quality too low
├── lancedb_data/                  # LanceDB database
├── logs/
│   ├── api.log
│   ├── api.error.log
│   ├── watcher.log
│   └── watcher.error.log
├── tests/                         # pytest suite — see Testing section
│   ├── conftest.py
│   ├── test_auth.py
│   ├── test_facts.py
│   ├── test_projects.py
│   ├── test_analyses.py
│   ├── test_status_lifecycle.py
│   ├── test_data_integrity.py
│   ├── test_agent.py
│   ├── test_audit_agent.py
│   └── test_watcher.py
├── pytest.ini
├── .env                           # Secrets — never committed
├── CLAUDE.md                      # Claude Code session instructions
├── SPEC.md                        # This file
├── CHANGELOG.md                   # Append-only change history
└── README.md                      # How to run the project
```

---

## Audit agent logic (`agents/audit_agent.py`)

**Input:** raw transcript text + source filename
**Output:** `AuditResult` object or rejection

### Step 1 — Normalization
Load `corrections.json`. Apply all corrections (case-insensitive, whole-word match, longest term first) to raw transcript text before any further processing.

Then redact likely PII/secrets (SSN, credit card, phone, email, AWS access key, generic API key) from the corrected text before it is sent to Claude or persisted anywhere. Redacted spans are replaced with `[REDACTED:<TYPE>]`. Redaction counts by type are carried on `AuditResult.redactions` regardless of pass/fail outcome.

### Step 2 — Quality gate
Call Claude to assess transcript quality. If quality score < 0.3, move transcript to `transcripts/rejected/`, log reason, return early. No facts written.

### Step 3 — Structured analysis
Call Claude to extract:
- Problem statement (what the call was about)
- Root causes (underlying reasons, not symptoms)
- Key decisions made (confirmed, not just discussed)
- Action items (who, what, by when)
- Participants
- Quality score (0.0-1.0)

Save result to `call_analyses` table.

### Step 4 — Candidate fact extraction
Call Claude to extract atomic facts from cleaned transcript. Enforces:
- One fact per entry — no compound facts
- Concrete and specific — no vague statements
- Confirmed findings only — not opinions or estimates

### Step 5 — Contradiction pre-check
For each candidate fact, call `GET /facts/search` to find similar active facts. Flag contradictions before anything is written. Pass contradiction context to agent.py.

### Return
`AuditResult(passed=True, cleaned_transcript, analysis, candidate_facts, contradictions, redactions)`
or
`AuditResult(passed=False, reason, redactions)`

---

## Agent logic (`agents/agent.py`)

**Input:** `AuditResult` from audit_agent (not raw transcript)

### Step 1 — Reconciliation
For each candidate fact from the auditor:
- Already has contradiction context from audit pre-check
- Classify: new, confirming, contradicting, disputed
- Confirming facts are skipped
- All others written as `pending`

### Step 2 — Summarization
Call Claude to generate prose summary of current project knowledge. Save to `summaries` table.

### Step 3 — Notify
Log session summary to terminal. Pending facts await review in browser UI.

---

## Watcher logic (`agents/watcher.py`)

1. Detect new `.txt` or `.md` file in `./transcripts/`
2. Call `audit_agent.process(text, source)`
3. If audit fails → move file to `transcripts/rejected/`, log reason, stop
4. If audit passes → call `agent.process(audit_result)`
5. Move file to `transcripts/processed/`

### Logging

All of `watcher.py`, `agent.py`, and `audit_agent.py` log via `logging.getLogger(__name__)` rather than `print()`. The root format (`%(asctime)s [%(levelname)s] %(message)s`) is set once via `logging.basicConfig` in `watcher.py`'s `main()` (the persistent launchd entry point) and `cli.py`'s `main()` (the manual entry point), since `agent.py`'s `_reconcile_and_write` is shared by both. launchd pipes raw stdout/stderr to `logs/watcher.log` / `logs/watcher.error.log` with no added formatting — the timestamp comes entirely from the logging format string, not from launchd.

---

## Browser UI (`static/index.html`)

Single-page app served by FastAPI. Requires API key on load via `POST /auth`.

### Project Overview (default view)
- Sidebar: all projects with active fact count
- On project select:
  - Latest Claude-generated summary paragraph
  - Fact counts: active / pending / disputed
  - Recent facts (last 10)
  - Recent changes (superseded facts with replacements)
  - Recent call analyses (problem statement, root causes, decisions, actions)

### Pending Approvals (tab)
- All facts with `status: pending`
- Each card: content, project, type, source, classification badge
- If contradicting: existing fact shown side by side
- Actions: Approve → `active`, Reject → `rejected`
- Bulk approve all `new` facts

### Design
- Dark background, monospace font for fact content
- Classification colours: new (neutral), contradicting (amber), disputed (red)
- Clean and minimal

---

## Testing

`pytest.ini` at project root configures `testpaths = tests`, `python_files = test_*.py`.

`tests/conftest.py` sets `API_KEY`, `ANTHROPIC_API_KEY`, and `LANCEDB_PATH` (pointed at a temp directory via `tempfile.mkdtemp`) before `main.py` is imported, so the suite never touches `./lancedb_data/`. Exposes session-scoped `client` (FastAPI `TestClient`), `auth`, and `bad_auth` fixtures.

| File | Covers |
|---|---|
| `tests/test_auth.py` | API key validation; `X-API-Key` enforcement on every endpoint |
| `tests/test_facts.py` | `POST/GET/PATCH/DELETE /facts`, pending list, bulk approve, search, project rejection |
| `tests/test_projects.py` | `GET /projects` counts and schema, project summary get/create |
| `tests/test_analyses.py` | `POST/GET /analyses`, filtering, 404/422 handling |
| `tests/test_status_lifecycle.py` | Full fact status lifecycle (active/pending/superseded/disputed/rejected) |
| `tests/test_data_integrity.py` | Confirms rows are never deleted — status-field transitions only |
| `tests/test_agent.py` | `agents/agent.py` reconciliation and `_reconcile_and_write()` helper |
| `tests/test_audit_agent.py` | `agents/audit_agent.py` correction normalization, JSON extraction, quality gate, `AuditResult` |
| `tests/test_watcher.py` | `agents/watcher.py` file-type filtering, empty-file skip, audit pass/fail paths |

Run with `python3.14 -m pytest`. 123 tests as of 2026-06-18.

---

## Security

- All API endpoints require `X-API-Key` header
- Browser UI validates key via `POST /auth` on load
- Served over Tailscale private network only
- No public internet exposure, no open inbound ports
- `.env` never committed to version control

---

## Remote access

Tailscale creates a private WireGuard mesh between the Mac Mini and laptop. The Mac Mini runs FastAPI persistently via launchd. The laptop reaches it via Tailscale hostname. No public URL, no hosting, no open ports.

---

## Implementation status

| Component | Status | Version | Notes |
|---|---|---|---|
| Project setup (venv, dependencies) | ✅ Complete | 0.1.0 | Python 3.14, M4 Mac Mini |
| Fact store schema (LanceDB) | ✅ Complete | 0.1.0 | PyArrow-native, no pandas |
| Core API (POST/GET/PATCH/search) | ✅ Complete | 0.1.0 | API key auth |
| Agent — fact extraction | ✅ Complete | 0.2.0 | claude-sonnet-4-6, returns JSON array |
| Agent — reconciliation | ✅ Complete | 0.2.0 | Claude classifies new/confirming/contradicting/disputed |
| Agent — summarization | ✅ Complete | 0.2.0 | Per-project prose summary saved to summaries table |
| Folder watcher (watcher.py) | ✅ Complete | 0.2.0 | watchdog, moves processed files to transcripts/processed/ |
| CLI paste mode (cli.py) | ✅ Complete | 0.2.0 | Two blank lines to submit |
| New API endpoints (pending, projects, auth) | ✅ Complete | 0.2.0 | GET /facts/pending, GET /projects, GET+POST /projects/{name}/summary, POST /auth |
| Bulk approve + delete endpoints | ✅ Complete | 0.2.0 | POST /facts/pending/approve, DELETE /facts/{id}, DELETE /projects/{name}/facts |
| launchd persistent services | ✅ Complete | 0.2.1 | com.kb.api + com.kb.watcher, kb-start/stop/status aliases |
| Audit agent (audit_agent.py) | ✅ Complete | 0.3.0 | Quality gate, normalization, structured analysis, candidate facts, contradiction pre-check |
| Correction dictionary (corrections.json) | ✅ Complete | Unreleased | Case-insensitive, whole-word match, longest-term-first; loaded on every audit run |
| PII/secret redaction (audit_agent.py) | ✅ Complete | Unreleased | Redacts SSN, credit card, phone, email, AWS key, generic API key before any LLM call or persistence; counts on AuditResult.redactions |
| Call analyses table + endpoints | ✅ Complete | 0.3.0 | POST/GET /analyses, GET /analyses/{id} |
| Watcher updated to call audit first | ✅ Complete | 0.3.0 | Rejected files → transcripts/rejected/ |
| Agent updated to receive AuditResult | ✅ Complete | 0.3.0 | process_audit_result(); process_transcript() kept for CLI |
| Browser UI | ⬜ Not started | 0.4.0 | |
| Tailscale setup | ⬜ Not started | 0.5.0 | |
| Test suite (pytest) | ✅ Complete | Unreleased | 135 tests across 9 files; covers auth, facts, projects, analyses, status lifecycle, data integrity, agent, audit_agent (incl. word-boundary corrections + PII redaction), watcher |

---

## Out of scope (for now)

- Multi-user support
- Webhook intake (Teams, Slack, email)
- Mobile-optimized UI
- Tailscale HTTPS certificate
- Public hosting of any kind

---

## Open questions

- Quality score threshold — 0.3 is a starting point, needs tuning against real transcripts
- Whether summaries should be regenerated on every agent run or on demand
- Correction dictionary format — flat JSON for now, may need categories later
# Changelog

All notable changes to this project are documented here.
Format: [Keep a Changelog](https://keepachangelog.com)
Versioning: [Semantic Versioning](https://semver.org)

---

## [0.3.3] -2026-06-18

### Changed
- `agents/watcher.py`, `agents/agent.py`: replaced raw `print()` calls with `logging.getLogger(__name__)` so all pipeline output goes through the same logging config.
- `agents/watcher.py`: `logging.basicConfig` format changed from `"%(message)s"` to `"%(asctime)s [%(levelname)s] %(message)s"` — log lines in `logs/watcher.log` now carry a timestamp and level.
- `agents/cli.py`: added the same `logging.basicConfig` call, since `agent.py`'s `_reconcile_and_write` is shared between the watcher and CLI entry points — without it, CLI runs would silently drop all `logger.info` output.

## [0.3.2] - 2026-06-18

### Fixed
- `agents/audit_agent.py` `_apply_corrections`: matched without word boundaries, so a correction term could corrupt substrings inside unrelated words (e.g. "iron" inside "ironman"). Now requires whole-word matches and applies longest terms first so multi-word corrections aren't shadowed by shorter ones.

### Added
- `agents/audit_agent.py` `_redact_pii`: redacts SSNs, credit card numbers, phone numbers, emails, AWS access keys, and generic API keys from transcripts before any Claude API call or persistence. Runs as part of Step 1 (Normalization), right after corrections. Redaction counts are carried on the new `AuditResult.redactions` field.
- `tests/test_audit_agent.py`: 12 new tests covering word-boundary-safe corrections, longest-term-first priority, `_redact_pii` per PII type, and an end-to-end check that PII never reaches the LLM prompt via `process()`.

## [0.3.1] - 2026-06-18

### Added
- Test suite: `pytest.ini` + `tests/` — 123 tests across 9 files
  - `tests/conftest.py`: session-scoped `client`/`auth`/`bad_auth` fixtures; sets `API_KEY`, `ANTHROPIC_API_KEY`, `LANCEDB_PATH` (temp dir via `tempfile.mkdtemp`) before `main.py` is imported, so tests never touch `./lancedb_data/`
  - `test_auth.py`: API key validation, `X-API-Key` enforcement on every endpoint
  - `test_facts.py`: `POST/GET/PATCH/DELETE /facts`, pending list, bulk approve, search, project rejection
  - `test_projects.py`: `GET /projects` counts and schema, project summary get/create
  - `test_analyses.py`: `POST/GET /analyses`, filtering, 404/422 handling
  - `test_status_lifecycle.py`: full fact status lifecycle (active/pending/superseded/disputed/rejected)
  - `test_data_integrity.py`: confirms rows are never deleted — status-field transitions only
  - `test_agent.py`: `agents/agent.py` reconciliation and `_reconcile_and_write()` helper
  - `test_audit_agent.py`: `agents/audit_agent.py` correction normalization, JSON extraction, quality gate, `AuditResult`
  - `test_watcher.py`: `agents/watcher.py` file-type filtering, empty-file skip, audit pass/fail paths

### Planned
- Browser UI: project overview and pending approvals (v0.4.0)
- Tailscale remote access (v0.5.0)

---

## [0.3.0] - 2026-06-18

### Added
- `agents/audit_agent.py`: full audit pipeline called by watcher before agent.py
  - Step 1: Loads `corrections.json` and applies case-insensitive substitutions to raw transcript
  - Step 2: Quality gate via Claude — rejects transcript if score < 0.3, moves to `transcripts/rejected/`
  - Step 3: Structured analysis via Claude — extracts problem statement, root causes, key decisions, action items, participants, quality score; saves to `call_analyses` table via `POST /analyses`
  - Step 4: Candidate fact extraction — atomic facts only, no compound statements; stricter prompt than agent extraction
  - Step 5: Contradiction pre-check — fetches similar active facts for each candidate via `GET /facts/search`; passes pre-fetched context to agent to avoid duplicate API calls
  - Returns `AuditResult` dataclass (passed, source, cleaned_transcript, analysis, candidate_facts, contradictions)
  - Python `logging` module throughout; logs wired to stdout via `logging.basicConfig` in watcher
- `corrections.json`: domain correction dictionary at project root; initial entries for Rymis, EDI, RTC, Delfor, Koushik and common name variants
- `agents/agent.py`: new `process_audit_result(audit_result)` entry point
  - Uses `audit_result.candidate_facts` instead of re-extracting from raw transcript
  - Uses `audit_result.contradictions` (pre-fetched similar facts) — skips duplicate search calls during reconciliation
  - Extracted shared `_reconcile_and_write()` helper used by both entry points
  - `process_transcript()` retained unchanged for CLI (`cli.py`) compatibility
- `agents/watcher.py`: updated pipeline — audit first, then agent
  - Failed audits → file moved to `transcripts/rejected/`, reason logged, processing stops
  - Passed audits → `process_audit_result(audit_result)` called
  - `transcripts/rejected/` directory created on startup
  - `logging.basicConfig` configured so audit_agent log output goes to `watcher.log`
- `call_analyses` LanceDB table: id, source, project, call_date, participants, problem_statement, root_causes, key_decisions, action_items, quality_score, created_at
- `POST /analyses` — save a call analysis (audit_agent writes here after structured analysis)
- `GET /analyses?project=` — list analyses, filterable by project, sorted newest first
- `GET /analyses/{id}` — fetch a specific analysis by ID

### Changed
- Versioning: browser UI moved to 0.4.0, Tailscale to 0.5.0 (0.3.0 now covers audit layer)

---

## [0.2.0] - 2026-06-17

### Added
- `agent.py`: full agent pipeline — fact extraction, reconciliation, and summarization via claude-sonnet-4-6
  - Extraction: Claude extracts concrete, atomic facts from transcript text as JSON
  - Reconciliation: searches existing active facts, uses Claude to classify each as new/confirming/contradicting/disputed; confirming facts are not written; all others written as `pending`
  - Disputed existing facts are patched to `disputed` status when a contradiction is found
  - Summarization: generates per-project prose summary saved to `summaries` table after each run
- `watcher.py`: watchdog-based folder watcher for `./transcripts/`; moves processed files to `./transcripts/processed/`
- `cli.py`: manual paste mode; accepts multiline input (two blank lines to submit) and calls agent
- `POST /facts` extended with optional `status` field (defaults to `"active"`; agent passes `"pending"`)
- New fact statuses: `pending` (agent-added, awaiting review) and `rejected` (declined in UI)
- `GET /facts/pending` — list all pending facts
- `GET /projects` — list projects with active/pending/disputed counts
- `GET /projects/{name}/summary` — return latest saved summary for a project
- `POST /projects/{name}/summary` — write a new project summary (used by agent)
- `POST /auth` — validate API key; returns 200 or 403; for browser UI
- `summaries` LanceDB table: id, project, summary, fact_count, created_at
- `transcripts/` and `transcripts/processed/` directories
- `.env` now includes `ANTHROPIC_API_KEY` and `KB_API_URL` variables

### Technical notes
- Similarity threshold for reconciliation is delegated to Claude rather than a raw distance cutoff (tunable in future)
- Agent requires running FastAPI server (`KB_API_URL`) — all writes go through the API per architecture rules

---

## [0.1.0] - 2026-06-17

### Added
- Project setup: Python 3.14 (Homebrew), virtual environment at `~/knowledge-base/.venv`
- LanceDB embedded vector database at `./lancedb_data/`
- Fact schema: id, content, project, type, source, created_at, status, superseded_by, vector
- Status lifecycle: active, pending, superseded, disputed, rejected
- sentence-transformers `all-MiniLM-L6-v2` for local 384-dim embeddings (no API calls)
- FastAPI application (`main.py`) with Uvicorn server
- API key authentication via `X-API-Key` header on all endpoints
- `POST /facts` — add a fact manually (defaults to active)
- `GET /facts?project=` — list active facts, filterable by project
- `PATCH /facts/{id}` — update fact status and superseded_by
- `GET /facts/search?q=&limit=` — semantic search over active facts
- python-dotenv for secret management via `.env`
- README.md documenting the full tech stack

### Technical notes
- PyArrow-native data access throughout — pandas not installed or required
- LanceDB creates `./lancedb_data/` automatically on first server run
- Embedding model cached at `~/.cache/huggingface/hub/` after first run
- Mac Mini M4, Apple Silicon (arm64), Homebrew at `/opt/homebrew/`
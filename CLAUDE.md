# CLAUDE.md

Instructions for Claude Code. Read this at the start of every session.

---

## Always do first

- Read `SPEC.md` before making any changes
- Check the implementation status table to understand what is done and what is next
- Read `CHANGELOG.md` to understand what has changed recently

## Always do last

- Update the implementation status table in `SPEC.md` (mark completed items ✅)
- Append completed work to `CHANGELOG.md` under `[Unreleased]`
- If a requirement changed during implementation, update `SPEC.md` to reflect the new truth
- Once a bug fix, feature, or change is successfully deployed and validated against the test suite (`python3.14 -m pytest` passes), attempt to push the change to git
  - Push to the `dev` branch only — never push to `main` unless explicitly instructed
  - Before staging, review the diff for secrets, API keys, tokens, PII, or other sensitive data; flag any concern to the user instead of pushing
  - Never add `.env`, `lancedb_data/`, `logs/`, `transcripts/`, `corrections.json`, or other data/credential paths to git — confirm they're covered by `.gitignore`

## Rules

- `SPEC.md` is the source of truth — if code and spec conflict, flag it before proceeding
- Never modify existing API endpoints without updating `SPEC.md` first
- Never delete data — use status fields (`superseded`, `rejected`) instead
- All secrets via `.env` — never hardcode keys or paths
- Virtual environment is at `.venv` — always use `python3.14`
- LanceDB data is at `./lancedb_data/` — never write directly to it, always go through the API
- PyArrow only — pandas is not installed and should not be added
- After adding a new feature or modifying existing behavior, update the corresponding test cases in `tests/`

## Project context

- Mac Mini M4, Apple Silicon (arm64)
- Homebrew Python at `/opt/homebrew/bin/python3.14`
- Uvicorn runs on port 8000
- LanceDB is embedded — no server process, just files on disk
- Embedding model: `all-MiniLM-L6-v2`, 384 dimensions, cached at `~/.cache/huggingface/`

## Service management

Two launchd agents in `~/Library/LaunchAgents/` keep the app running persistently:

- `com.kb.api.plist` — runs the FastAPI server via uvicorn (`main:app` on port 8000)
- `com.kb.watcher.plist` — runs `agents/watcher.py`, the background agent that monitors for new facts to process

Both have `RunAtLoad` and `KeepAlive` (start on login, auto-restart on crash).

Shell aliases in `~/.zshrc`:
- `kb-start` — bootstrap both services
- `kb-stop` — bootout both services
- `kb-status` — show running status via `launchctl list | grep com.kb`

Service logs are at `./logs/`: `api.log`, `api.error.log`, `watcher.log`, `watcher.error.log`

**Important:** Do not manually launch `uvicorn` or `watcher.py` directly. The services are always managed via launchd. Before running anything, check if the services are already running with `kb-status`. If any code changes are made, restart with `kb-stop && kb-start`, then immediately run the test suite (`python3.14 -m pytest`) to validate nothing broke.

## Versioning

- `0.1.x` — bug fixes to the fact store
- `0.2.0` — agent layer complete
- `0.3.0` — browser UI complete
- `0.4.0` — Tailscale and persistent service

Any time a change goes beyond what `SPEC.md` currently defines, increment the patch version by `0.0.1`. If `SPEC.md` doesn't already describe that change, update it to bring the change into scope as part of the same work.
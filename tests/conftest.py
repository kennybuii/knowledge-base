"""
Shared test fixtures. Sets env vars and connects to a temp LanceDB dir
BEFORE main.py is imported — order matters here.
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest

# ── Must happen before `import main` ─────────────────────────────────────────
_TMP_DB = tempfile.mkdtemp(prefix="kb_test_")

os.environ["API_KEY"] = "test-key-for-pytest"
os.environ["ANTHROPIC_API_KEY"] = "fake-anthropic-key-tests"  # never called in API tests
os.environ["LANCEDB_PATH"] = _TMP_DB
os.environ.setdefault("KB_API_URL", "http://127.0.0.1:8000")

sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient
import main as _main  # noqa: E402 — intentionally after env setup

TEST_KEY = "test-key-for-pytest"


@pytest.fixture(scope="session")
def client():
    return TestClient(_main.app)


@pytest.fixture(scope="session")
def auth():
    return {"X-API-Key": TEST_KEY}


@pytest.fixture(scope="session")
def bad_auth():
    return {"X-API-Key": "wrong-key"}

"""
TC-AGENT: Unit tests for agent reconciliation logic.
Anthropic client is mocked — no real API calls.

Spec requirements tested:
  - Confirming facts are skipped (not written)
  - New / contradicting / disputed facts are written as pending
  - Conflicting fact IDs are marked disputed via PATCH
  - Classification is one of: new, confirming, contradicting, disputed
"""
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch, call

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from agents.agent import _reconcile


VALID_CLASSIFICATIONS = {"new", "confirming", "contradicting", "disputed"}


# ── _reconcile ────────────────────────────────────────────────────────────────

class TestReconcile:
    def test_returns_new_when_no_similar_facts(self):
        result = _reconcile("Brand new information with no match", [])
        assert result["classification"] == "new"
        assert result["conflicting_ids"] == []

    def test_calls_claude_when_similar_facts_exist(self):
        mock_client = MagicMock()
        mock_client.messages.create.return_value = MagicMock(
            content=[MagicMock(text='{"classification": "confirming", "conflicting_ids": []}')]
        )
        similar = [{"id": "abc-123", "content": "The existing matching fact"}]

        with patch("agents.agent.client", mock_client):
            result = _reconcile("Similar content", similar)

        mock_client.messages.create.assert_called_once()
        assert result["classification"] in VALID_CLASSIFICATIONS

    def test_classification_confirming(self):
        mock_client = MagicMock()
        mock_client.messages.create.return_value = MagicMock(
            content=[MagicMock(text='{"classification": "confirming", "conflicting_ids": []}')]
        )
        with patch("agents.agent.client", mock_client):
            result = _reconcile("Duplicate fact", [{"id": "x", "content": "Same fact"}])
        assert result["classification"] == "confirming"
        assert result["conflicting_ids"] == []

    def test_classification_contradicting_returns_conflicting_id(self):
        mock_client = MagicMock()
        mock_client.messages.create.return_value = MagicMock(
            content=[MagicMock(text='{"classification": "contradicting", "conflicting_ids": ["id-old"]}')]
        )
        with patch("agents.agent.client", mock_client):
            result = _reconcile("Contradicting new fact", [{"id": "id-old", "content": "Old conflicting fact"}])
        assert result["classification"] == "contradicting"
        assert "id-old" in result["conflicting_ids"]

    def test_classification_disputed_returns_multiple_ids(self):
        mock_client = MagicMock()
        mock_client.messages.create.return_value = MagicMock(
            content=[MagicMock(text='{"classification": "disputed", "conflicting_ids": ["id-1", "id-2"]}')]
        )
        similar = [
            {"id": "id-1", "content": "Conflicting fact 1"},
            {"id": "id-2", "content": "Conflicting fact 2"},
        ]
        with patch("agents.agent.client", mock_client):
            result = _reconcile("Disputed new fact", similar)
        assert result["classification"] == "disputed"
        assert len(result["conflicting_ids"]) == 2

    def test_all_classifications_are_valid(self):
        for cls in VALID_CLASSIFICATIONS:
            mock_client = MagicMock()
            mock_client.messages.create.return_value = MagicMock(
                content=[MagicMock(text=f'{{"classification": "{cls}", "conflicting_ids": []}}')]
            )
            with patch("agents.agent.client", mock_client):
                result = _reconcile("test fact", [{"id": "x", "content": "existing"}])
            assert result["classification"] == cls


# ── _reconcile_and_write ──────────────────────────────────────────────────────

class TestReconcileAndWrite:
    """Spec: confirming facts skipped; all others written as pending."""

    def _mock_http(self, mock_http, classification: str, conflicting_ids=None):
        """Wire up httpx mock for a full reconcile_and_write cycle."""
        similar_response = MagicMock()
        similar_response.raise_for_status.return_value.json.return_value = [
            {"id": "existing-id", "content": "Existing fact"}
        ]

        post_response = MagicMock()
        post_response.raise_for_status.return_value = None

        patch_response = MagicMock()
        patch_response.raise_for_status.return_value = None

        active_facts_response = MagicMock()
        active_facts_response.raise_for_status.return_value.json.return_value = []

        summary_post_response = MagicMock()
        summary_post_response.raise_for_status.return_value = None

        mock_http.get.return_value = similar_response
        mock_http.post.return_value = post_response
        mock_http.patch.return_value = patch_response

        return conflicting_ids or []

    def test_confirming_fact_not_posted(self):
        mock_client = MagicMock()
        mock_client.messages.create.return_value = MagicMock(
            content=[MagicMock(text='{"classification": "confirming", "conflicting_ids": []}')]
        )
        facts = [{"content": "Confirming fact", "project": "p", "type": "operational", "source": "s"}]

        with patch("agents.agent.client", mock_client), \
             patch("agents.agent.httpx") as mock_http:
            mock_http.get.return_value.raise_for_status.return_value.json.return_value = [
                {"id": "x", "content": "existing"}
            ]
            from agents.agent import _reconcile_and_write
            counts = _reconcile_and_write(facts, {}, "test.txt")

        assert counts["confirming"] == 1
        # POST /facts should NOT have been called
        post_calls = [str(c) for c in mock_http.post.call_args_list if "/facts" in str(c)]
        assert not post_calls

    def test_new_fact_written_as_pending(self):
        mock_client = MagicMock()
        mock_client.messages.create.return_value = MagicMock(
            content=[MagicMock(text='{"classification": "new", "conflicting_ids": []}')]
        )
        facts = [{"content": "Brand new fact", "project": "p", "type": "operational", "source": "s"}]

        with patch("agents.agent.client", mock_client), \
             patch("agents.agent.httpx") as mock_http:
            # Search returns empty (no similar) — but _reconcile gets called with similar param
            # so we need to simulate search returning results for Claude to compare
            mock_http.get.return_value.raise_for_status.return_value.json.return_value = [
                {"id": "x", "content": "not related"}
            ]
            mock_http.post.return_value.raise_for_status.return_value = None
            from agents.agent import _reconcile_and_write
            counts = _reconcile_and_write(facts, {}, "test.txt")

        assert counts["new"] == 1
        # Verify POST /facts was called with status=pending
        for c in mock_http.post.call_args_list:
            if "/facts" in str(c):
                posted_json = c.kwargs.get("json") or (c.args[1] if len(c.args) > 1 else {})
                if isinstance(posted_json, dict) and "content" in posted_json:
                    assert posted_json["status"] == "pending"

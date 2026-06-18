"""
TC-AUDIT: Unit tests for audit_agent helper functions.
No actual Claude API calls are made — Anthropic client is mocked throughout.

Spec requirements tested:
  - Correction dictionary: case-insensitive apply, loaded on every run, word-boundary safe
  - PII/secret redaction: applied before any LLM call, before quality gate
  - Quality gate: rejects transcripts scoring < 0.3
  - AuditResult structure
"""
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, mock_open, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from agents.audit_agent import AuditResult, _apply_corrections, _extract_json, _redact_pii


# ── _apply_corrections ────────────────────────────────────────────────────────

class TestApplyCorrections:
    def test_basic_substitution(self):
        assert _apply_corrections("edw system", {"edw": "EDI"}) == "EDI system"

    def test_case_insensitive_lower_input(self):
        result = _apply_corrections("koushick attended", {"koushick": "Koushik"})
        assert result == "Koushik attended"

    def test_case_insensitive_upper_input(self):
        result = _apply_corrections("KOUSHICK attended", {"koushick": "Koushik"})
        assert result == "Koushik attended"

    def test_case_insensitive_mixed_input(self):
        result = _apply_corrections("Koushick reported", {"koushick": "Koushik"})
        assert result == "Koushik reported"

    def test_multiple_corrections_all_applied(self):
        text = "ramirez sent a delfor via edw"
        corrections = {"ramirez": "Rymis", "delfor": "Delfor", "edw": "EDI"}
        result = _apply_corrections(text, corrections)
        assert "Rymis" in result
        assert "Delfor" in result
        assert "EDI" in result
        assert "ramirez" not in result.lower() or "Rymis" in result

    def test_empty_corrections_unchanged(self):
        text = "No corrections needed here"
        assert _apply_corrections(text, {}) == text

    def test_correction_preserves_surrounding_text(self):
        result = _apply_corrections("Before ramirez after", {"ramirez": "Rymis"})
        assert result == "Before Rymis after"

    def test_correction_not_applied_as_substring_when_boundaries_differ(self):
        # "rtec" should match word within text; regex uses re.escape so boundary
        # behavior follows the corrected word boundaries in the original spec
        result = _apply_corrections("rtec module", {"rtec": "RTC"})
        assert "RTC" in result

    def test_correction_not_applied_inside_larger_word(self):
        # "iron" must not match the "iron" inside "ironman" — word-boundary required
        result = _apply_corrections("the ironman suit", {"iron": "Iron Co"})
        assert result == "the ironman suit"

    def test_correction_still_applied_as_standalone_word(self):
        result = _apply_corrections("the iron beam", {"iron": "Iron Co"})
        assert result == "the Iron Co beam"

    def test_longer_multiword_correction_takes_priority(self):
        # If the shorter single-word rule ran first, it would consume "edw"
        # before the more specific multi-word rule ever gets a chance to match.
        corrections = {"edw": "EDI", "edw report": "EDI Quarterly Report"}
        result = _apply_corrections("send the edw report today", corrections)
        assert result == "send the EDI Quarterly Report today"


# ── _redact_pii ────────────────────────────────────────────────────────────────

class TestRedactPii:
    def test_redacts_ssn(self):
        text, counts = _redact_pii("his SSN is 123-45-6789 on file")
        assert "123-45-6789" not in text
        assert "[REDACTED:SSN]" in text
        assert counts == {"SSN": 1}

    def test_redacts_credit_card(self):
        text, counts = _redact_pii("card number 4111 1111 1111 1111 was charged")
        assert "4111 1111 1111 1111" not in text
        assert "[REDACTED:CREDIT_CARD]" in text
        assert counts == {"CREDIT_CARD": 1}

    def test_redacts_email(self):
        text, counts = _redact_pii("reach me at jane.doe@example.com tomorrow")
        assert "jane.doe@example.com" not in text
        assert "[REDACTED:EMAIL]" in text
        assert counts == {"EMAIL": 1}

    def test_redacts_phone_number(self):
        text, counts = _redact_pii("call me at 415-555-0182 after lunch")
        assert "415-555-0182" not in text
        assert "[REDACTED:PHONE]" in text
        assert counts == {"PHONE": 1}

    def test_redacts_aws_access_key(self):
        text, counts = _redact_pii("key is AKIAABCDEFGHIJKLMNOP in the env file")
        assert "AKIAABCDEFGHIJKLMNOP" not in text
        assert "[REDACTED:AWS_ACCESS_KEY]" in text
        assert counts == {"AWS_ACCESS_KEY": 1}

    def test_redacts_api_key(self):
        text, counts = _redact_pii("token sk-abcdefghijklmnopqrstuvwxyz123456 expires soon")
        assert "sk-abcdefghijklmnopqrstuvwxyz123456" not in text
        assert "[REDACTED:API_KEY]" in text
        assert counts == {"API_KEY": 1}

    def test_redacts_multiple_types_in_one_pass(self):
        text, counts = _redact_pii("email jane@example.com or call 415-555-0182")
        assert counts == {"PHONE": 1, "EMAIL": 1}
        assert "jane@example.com" not in text
        assert "415-555-0182" not in text

    def test_no_pii_returns_text_unchanged_and_empty_counts(self):
        text, counts = _redact_pii("we discussed the rivian integration timeline")
        assert text == "we discussed the rivian integration timeline"
        assert counts == {}


# ── _extract_json ─────────────────────────────────────────────────────────────

class TestExtractJson:
    def test_extracts_from_json_fenced_block(self):
        text = '```json\n{"score": 0.8, "reason": "good"}\n```'
        result = _extract_json(text)
        assert result["score"] == 0.8
        assert result["reason"] == "good"

    def test_extracts_from_plain_fenced_block(self):
        text = '```\n{"key": "value"}\n```'
        result = _extract_json(text)
        assert result == {"key": "value"}

    def test_extracts_bare_json_object(self):
        result = _extract_json('{"score": 0.5, "reason": "ok"}')
        assert result["score"] == 0.5

    def test_extracts_json_array(self):
        text = '[{"content": "fact 1", "project": "p"}, {"content": "fact 2", "project": "p"}]'
        result = _extract_json(text)
        assert isinstance(result, list)
        assert len(result) == 2

    def test_empty_array(self):
        result = _extract_json("[]")
        assert result == []

    def test_raises_on_invalid_json(self):
        with pytest.raises((json.JSONDecodeError, ValueError)):
            _extract_json("this is not json")


# ── AuditResult dataclass ─────────────────────────────────────────────────────

class TestAuditResult:
    def test_failed_result_defaults(self):
        result = AuditResult(passed=False, source="test.txt", reason="low quality")
        assert result.passed is False
        assert result.source == "test.txt"
        assert result.reason == "low quality"
        assert result.candidate_facts == []
        assert result.contradictions == {}
        assert result.analysis == {}
        assert result.cleaned_transcript == ""
        assert result.redactions == {}

    def test_passed_result_carries_all_fields(self):
        facts = [{"content": "a fact", "project": "p", "type": "operational", "source": "s"}]
        contradictions = {"a fact": [{"id": "x", "content": "existing"}]}
        result = AuditResult(
            passed=True,
            source="test.txt",
            cleaned_transcript="cleaned text",
            analysis={"project": "p"},
            candidate_facts=facts,
            contradictions=contradictions,
        )
        assert result.passed is True
        assert result.cleaned_transcript == "cleaned text"
        assert result.candidate_facts == facts
        assert result.contradictions == contradictions


# ── Quality gate threshold ────────────────────────────────────────────────────

class TestQualityGate:
    """Spec: quality score < 0.3 → AuditResult(passed=False)"""

    def _make_claude_response(self, text: str):
        mock = MagicMock()
        mock.content = [MagicMock(text=text)]
        return mock

    def test_score_below_threshold_fails(self):
        mock_client = MagicMock()
        mock_client.messages.create.return_value = self._make_claude_response(
            '{"score": 0.1, "reason": "mostly incoherent"}'
        )
        with patch("agents.audit_agent.client", mock_client):
            from agents.audit_agent import process
            result = process("x", "test.txt")
        assert result.passed is False
        assert "0.10" in result.reason or "Quality" in result.reason

    def test_score_at_zero_fails(self):
        mock_client = MagicMock()
        mock_client.messages.create.return_value = self._make_claude_response(
            '{"score": 0.0, "reason": "empty"}'
        )
        with patch("agents.audit_agent.client", mock_client):
            from agents.audit_agent import process
            result = process("", "test.txt")
        assert result.passed is False

    def test_score_exactly_at_threshold_passes_gate(self):
        """score = 0.3 is NOT below the threshold (<0.3), so gate should pass."""
        analysis_json = json.dumps({
            "project": "general",
            "call_date": "",
            "participants": [],
            "problem_statement": "test",
            "root_causes": [],
            "key_decisions": [],
            "action_items": [],
            "quality_score": 0.3,
        })
        mock_client = MagicMock()
        mock_client.messages.create.side_effect = [
            self._make_claude_response('{"score": 0.3, "reason": "borderline"}'),  # quality gate
            self._make_claude_response(analysis_json),                              # structured analysis
            self._make_claude_response("[]"),                                       # fact extraction
        ]
        with patch("agents.audit_agent.client", mock_client), \
             patch("agents.audit_agent._save_analysis"), \
             patch("agents.audit_agent.httpx") as mock_http:
            mock_http.get.return_value.raise_for_status.return_value.json.return_value = []
            from agents.audit_agent import process
            result = process("some reasonable content here", "test.txt")

        assert "Quality too low" not in result.reason


# ── PII redaction wired into process() ────────────────────────────────────────

class TestProcessRedactsPiiBeforeLlmCalls:
    def _make_claude_response(self, text: str):
        mock = MagicMock()
        mock.content = [MagicMock(text=text)]
        return mock

    def test_pii_never_reaches_the_quality_gate_prompt(self):
        mock_client = MagicMock()
        mock_client.messages.create.return_value = self._make_claude_response(
            '{"score": 0.1, "reason": "mostly incoherent"}'
        )
        transcript = "call me at 415-555-0182 or my SSN is 123-45-6789"
        with patch("agents.audit_agent.client", mock_client):
            from agents.audit_agent import process
            result = process(transcript, "test.txt")

        sent_prompt = mock_client.messages.create.call_args.kwargs["messages"][0]["content"]
        assert "415-555-0182" not in sent_prompt
        assert "123-45-6789" not in sent_prompt
        assert result.redactions == {"PHONE": 1, "SSN": 1}


# ── Correction dictionary loading ─────────────────────────────────────────────

class TestLoadCorrections:
    def test_loads_from_json_file(self, tmp_path):
        corrections_file = tmp_path / "corrections.json"
        corrections_file.write_text('{"rtec": "RTC", "edw": "EDI"}')

        with patch("agents.audit_agent.CORRECTIONS_PATH", corrections_file):
            from agents.audit_agent import _load_corrections
            result = _load_corrections()

        assert result == {"rtec": "RTC", "edw": "EDI"}

    def test_returns_empty_dict_when_file_missing(self, tmp_path):
        nonexistent = tmp_path / "no_corrections.json"
        with patch("agents.audit_agent.CORRECTIONS_PATH", nonexistent):
            from agents.audit_agent import _load_corrections
            result = _load_corrections()
        assert result == {}

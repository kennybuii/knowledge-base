import dataclasses
import json
import logging
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import httpx
from anthropic import Anthropic
from dotenv import find_dotenv, load_dotenv

load_dotenv(find_dotenv())

logger = logging.getLogger(__name__)

KB_API_URL = os.getenv("KB_API_URL", "http://127.0.0.1:8000")
KB_API_KEY = os.environ["API_KEY"]
client = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

_HEADERS = {"X-API-Key": KB_API_KEY}
_TIMEOUT = 60
_QUALITY_THRESHOLD = 0.3
CORRECTIONS_PATH = Path(__file__).parent.parent / "corrections.json"

# Patterns checked in order; more specific formats (keys, SSNs) before looser
# ones (phone numbers) so a single span can't be partially matched by both.
_PII_PATTERNS = {
    "AWS_ACCESS_KEY": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "API_KEY": re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9]{20,}\b"),
    "SSN": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "CREDIT_CARD": re.compile(r"\b(?:\d{4}[ -]?){3}\d{4}\b|\b3[47]\d{2}[ -]?\d{6}[ -]?\d{5}\b"),
    "PHONE": re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b"),
    "EMAIL": re.compile(r"\b[\w.+-]+@[\w-]+\.[A-Za-z]{2,}\b"),
}


@dataclasses.dataclass
class AuditResult:
    passed: bool
    source: str = ""
    reason: str = ""
    cleaned_transcript: str = ""
    analysis: dict = dataclasses.field(default_factory=dict)
    candidate_facts: list = dataclasses.field(default_factory=list)
    contradictions: dict = dataclasses.field(default_factory=dict)
    redactions: dict = dataclasses.field(default_factory=dict)


def _load_corrections() -> dict:
    if not CORRECTIONS_PATH.exists():
        return {}
    with open(CORRECTIONS_PATH, encoding="utf-8") as f:
        return json.load(f)


def _apply_corrections(text: str, corrections: dict) -> str:
    # Longest-term-first so a correction can't be partially shadowed by a
    # shorter one that happens to be a substring of it.
    for wrong, right in sorted(corrections.items(), key=lambda kv: len(kv[0]), reverse=True):
        text = re.sub(rf"\b{re.escape(wrong)}\b", right, text, flags=re.IGNORECASE)
    return text


def _redact_pii(text: str) -> tuple[str, dict[str, int]]:
    """Strip likely PII/secrets before the transcript is sent to the LLM or persisted."""
    counts: dict[str, int] = {}
    for label, pattern in _PII_PATTERNS.items():
        text, n = pattern.subn(f"[REDACTED:{label}]", text)
        if n:
            counts[label] = n
    return text, counts


def _extract_json(text: str):
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if match:
        text = match.group(1)
    return json.loads(text.strip())


def _quality_gate(transcript: str) -> dict:
    prompt = f"""Assess the quality of this transcript for fact extraction.

Rate 0.0-1.0:
- 1.0: clear, complete, specific business discussion with named participants
- 0.5: partially intelligible, some useful content
- 0.3: mostly incoherent, very short, or little extractable content
- 0.0: empty, corrupt, or completely unintelligible

Return JSON only:
{{"score": 0.0, "reason": "brief explanation"}}

Transcript:
{transcript[:3000]}"""

    msg = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=256,
        messages=[{"role": "user", "content": prompt}],
    )
    return _extract_json(msg.content[0].text)


def _structured_analysis(transcript: str, source: str) -> dict:
    date_hint = ""
    m = re.search(r"(\d{4}[-_]\d{2}[-_]\d{2}|\d{4}\d{2}\d{2})", source)
    if m:
        raw = m.group(0).replace("_", "-")
        date_hint = f"Filename suggests date: {raw}. "

    prompt = f"""Analyze this transcript and extract structured information.

Source: {source}
{date_hint}
Return JSON only:
{{
  "project": "lowercase slug e.g. rivian, pw, general",
  "call_date": "YYYY-MM-DD or empty string",
  "participants": ["name1", "name2"],
  "problem_statement": "1-2 sentences: what was this call actually about?",
  "root_causes": ["root cause 1", "root cause 2"],
  "key_decisions": ["decision 1"],
  "action_items": [{{"who": "name", "what": "task", "by_when": "date or empty"}}],
  "quality_score": 0.0
}}

Transcript:
{transcript}"""

    msg = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=2048,
        messages=[{"role": "user", "content": prompt}],
    )
    return _extract_json(msg.content[0].text)


def _extract_candidate_facts(transcript: str, source: str) -> list[dict]:
    prompt = f"""Extract concrete, atomic facts from this transcript.

Source: {source}

Rules:
- ONE fact per entry — if you'd use "and" or a comma to join two ideas, split them
- Concrete and specific — names, systems, numbers, behaviors; no vague summaries
- Confirmed findings only — not opinions, estimates, or speculation
- No action items, no meeting meta-commentary
- project: lowercase slug (e.g. "rivian", "general")
- type: "operational" (how things work) or "conceptual" (definitions, relationships)

Return a JSON array only:
[{{"content": "...", "project": "...", "type": "...", "source": "{source}"}}]

Transcript:
{transcript}"""

    msg = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=4096,
        messages=[{"role": "user", "content": prompt}],
    )
    return _extract_json(msg.content[0].text)


def _contradiction_precheck(candidate_facts: list[dict]) -> dict:
    """Returns dict mapping fact content -> list of similar active facts."""
    result = {}
    for fact in candidate_facts:
        try:
            similar = httpx.get(
                f"{KB_API_URL}/facts/search",
                params={"q": fact["content"], "limit": 5},
                headers=_HEADERS,
                timeout=_TIMEOUT,
            ).raise_for_status().json()
            if similar:
                result[fact["content"]] = similar
        except Exception as e:
            logger.warning(f"Pre-check search failed: {e}")
    return result


def _save_analysis(analysis: dict, source: str, quality_score: float) -> None:
    payload = {
        "source": source,
        "project": analysis.get("project", "general"),
        "call_date": analysis.get("call_date", ""),
        "participants": analysis.get("participants", []),
        "problem_statement": analysis.get("problem_statement", ""),
        "root_causes": analysis.get("root_causes", []),
        "key_decisions": analysis.get("key_decisions", []),
        "action_items": analysis.get("action_items", []),
        "quality_score": quality_score,
    }
    try:
        httpx.post(
            f"{KB_API_URL}/analyses",
            json=payload,
            headers=_HEADERS,
            timeout=_TIMEOUT,
        ).raise_for_status()
    except Exception as e:
        logger.error(f"Failed to save analysis: {e}")


def process(transcript: str, source: str) -> AuditResult:
    logger.info(f"[audit] Transcript received: {source} ({len(transcript)} chars)")

    # Step 1: Normalize
    corrections = _load_corrections()
    cleaned = _apply_corrections(transcript, corrections)
    logger.info(f"[audit] Loaded {len(corrections)} correction rules")

    cleaned, redactions = _redact_pii(cleaned)
    if redactions:
        logger.warning(f"[audit] Redacted PII/secrets before further processing: {redactions}")

    # Step 2: Quality gate
    try:
        quality = _quality_gate(cleaned)
        score = float(quality.get("score", 0))
        reason = quality.get("reason", "")
        logger.info(f"[audit] Quality score: {score:.2f} — {reason}")
    except Exception as e:
        logger.error(f"[audit] Quality gate error: {e}")
        return AuditResult(passed=False, source=source, reason=f"Quality gate error: {e}", redactions=redactions)

    if score < _QUALITY_THRESHOLD:
        logger.info(f"[audit] FAILED quality gate (score={score:.2f}): {reason}")
        return AuditResult(
            passed=False, source=source, reason=f"Quality too low ({score:.2f}): {reason}", redactions=redactions
        )

    # Step 3: Structured analysis
    try:
        analysis = _structured_analysis(cleaned, source)
        analysis["quality_score"] = score
        logger.info(
            f"[audit] Analysis complete — project={analysis.get('project')}, "
            f"participants={len(analysis.get('participants', []))}"
        )
        _save_analysis(analysis, source, score)
    except Exception as e:
        logger.error(f"[audit] Structured analysis error: {e}")
        return AuditResult(passed=False, source=source, reason=f"Analysis error: {e}", redactions=redactions)

    # Step 4: Candidate fact extraction
    try:
        candidate_facts = _extract_candidate_facts(cleaned, source)
        logger.info(f"[audit] Candidate facts extracted: {len(candidate_facts)}")
    except Exception as e:
        logger.error(f"[audit] Fact extraction error: {e}")
        return AuditResult(passed=False, source=source, reason=f"Extraction error: {e}", redactions=redactions)

    # Step 5: Contradiction pre-check
    try:
        contradictions = _contradiction_precheck(candidate_facts)
        logger.info(f"[audit] Contradictions found: {len(contradictions)}")
    except Exception as e:
        logger.error(f"[audit] Contradiction pre-check error: {e}")
        contradictions = {}

    return AuditResult(
        passed=True,
        source=source,
        cleaned_transcript=cleaned,
        analysis=analysis,
        candidate_facts=candidate_facts,
        contradictions=contradictions,
        redactions=redactions,
    )

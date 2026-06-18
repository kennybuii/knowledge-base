import json
import logging
import os
import re

import httpx
from anthropic import Anthropic
from dotenv import find_dotenv, load_dotenv

load_dotenv(find_dotenv())

logger = logging.getLogger(__name__)

KB_API_URL = os.getenv("KB_API_URL", "http://127.0.0.1:8000")
KB_API_KEY = os.environ["API_KEY"]
client = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

_HEADERS = {"X-API-Key": KB_API_KEY}
_TIMEOUT = 30


def _extract_json(text: str):
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if match:
        text = match.group(1)
    return json.loads(text.strip())


def _extract_facts(transcript: str, source: str) -> list[dict]:
    prompt = f"""Extract all concrete, specific, verifiable facts from this transcript.

Source: {source}

Rules:
- Concrete and specific: names, systems, numbers, behaviors — not vague summaries
- Atomic: one clear statement per fact
- project: lowercase slug (e.g. "rivian", "general")
- type: "operational" (how things work) or "conceptual" (definitions, relationships)
- Omit: opinions, inferences, action items, meeting meta-commentary
- Set "source" to the provided source name above

Return a JSON array only, no other text:
[{{"content": "...", "project": "...", "type": "...", "source": "..."}}]

Transcript:
{transcript}"""

    msg = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=4096,
        messages=[{"role": "user", "content": prompt}],
    )
    return _extract_json(msg.content[0].text)


def _reconcile(new_content: str, similar: list[dict]) -> dict:
    if not similar:
        return {"classification": "new", "conflicting_ids": []}

    existing = "\n".join(f"- ID {f['id']}: {f['content']}" for f in similar)
    prompt = f"""Classify this new fact against existing facts in the knowledge base.

New fact: "{new_content}"

Existing similar facts:
{existing}

Classify as:
- "new": genuinely new information not covered by any existing fact
- "confirming": essentially the same as an existing fact (same meaning)
- "contradicting": directly conflicts with exactly one existing fact
- "disputed": directly conflicts with multiple existing facts

Return JSON only:
{{"classification": "new|confirming|contradicting|disputed", "conflicting_ids": ["id1"]}}"""

    msg = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=256,
        messages=[{"role": "user", "content": prompt}],
    )
    return _extract_json(msg.content[0].text)


def _summarize(project: str, facts: list[dict]) -> str:
    facts_text = "\n".join(f"- {f['content']}" for f in facts)
    prompt = f"""Summarize current knowledge for project "{project}" in 3-5 sentences of prose.
Focus on what is known, not how it was learned. Be specific and concrete.

Facts ({len(facts)} total):
{facts_text}

Return only the summary paragraph."""

    msg = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=512,
        messages=[{"role": "user", "content": prompt}],
    )
    return msg.content[0].text.strip()


def _reconcile_and_write(facts: list[dict], prefetched_similar: dict, source: str) -> dict:
    """Core reconciliation loop shared by both entry points."""
    counts = {"new": 0, "confirming": 0, "contradicting": 0, "disputed": 0}
    projects_touched: set[str] = set()

    for fact in facts:
        # Use pre-fetched similar facts if available, else search now
        similar = prefetched_similar.get(fact["content"])
        if similar is None:
            similar = httpx.get(
                f"{KB_API_URL}/facts/search",
                params={"q": fact["content"], "limit": 5},
                headers=_HEADERS,
                timeout=_TIMEOUT,
            ).raise_for_status().json()

        result = _reconcile(fact["content"], similar)
        cls = result["classification"]
        counts[cls] = counts.get(cls, 0) + 1

        if cls == "confirming":
            logger.info(f"  [confirming] {fact['content'][:70]}")
            continue

        httpx.post(
            f"{KB_API_URL}/facts",
            json={
                "content": fact["content"],
                "project": fact["project"],
                "type": fact["type"],
                "source": fact.get("source", source),
                "status": "pending",
            },
            headers=_HEADERS,
            timeout=_TIMEOUT,
        ).raise_for_status()

        projects_touched.add(fact["project"])
        logger.info(f"  [{cls}] {fact['content'][:70]}")

        for conflict_id in result.get("conflicting_ids", []):
            httpx.patch(
                f"{KB_API_URL}/facts/{conflict_id}",
                json={"status": "disputed"},
                headers=_HEADERS,
                timeout=_TIMEOUT,
            ).raise_for_status()

    logger.info("[agent] Generating summaries...")
    for project in projects_touched:
        active_facts = httpx.get(
            f"{KB_API_URL}/facts",
            params={"project": project},
            headers=_HEADERS,
            timeout=_TIMEOUT,
        ).raise_for_status().json()

        if not active_facts:
            continue

        summary = _summarize(project, active_facts)
        httpx.post(
            f"{KB_API_URL}/projects/{project}/summary",
            json={"summary": summary, "fact_count": len(active_facts)},
            headers=_HEADERS,
            timeout=_TIMEOUT,
        ).raise_for_status()

    logger.info(
        f"[agent] Done. new={counts.get('new',0)} confirming={counts.get('confirming',0)}"
        f" contradicting={counts.get('contradicting',0)} disputed={counts.get('disputed',0)}"
    )
    logger.info(
        f"[agent] {counts.get('new',0) + counts.get('contradicting',0) + counts.get('disputed',0)}"
        f" fact(s) pending review."
    )
    return counts


def process_audit_result(audit_result) -> dict:
    """Entry point when called from watcher with a completed AuditResult."""
    source = audit_result.source
    logger.info(f"[agent] Processing: {source}")
    logger.info(f"[agent] {len(audit_result.candidate_facts)} candidate facts from auditor")
    logger.info("[agent] Reconciling...")
    return _reconcile_and_write(
        audit_result.candidate_facts,
        audit_result.contradictions,
        source,
    )


def process_transcript(transcript: str, source: str) -> dict:
    """Entry point for CLI / direct use — extracts facts then reconciles."""
    logger.info(f"[agent] Processing: {source}")
    logger.info("[agent] Extracting facts...")
    facts = _extract_facts(transcript, source)
    logger.info(f"[agent] {len(facts)} facts extracted")
    logger.info("[agent] Reconciling...")
    return _reconcile_and_write(facts, {}, source)

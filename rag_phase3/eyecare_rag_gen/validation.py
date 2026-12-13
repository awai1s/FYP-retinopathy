from __future__ import annotations
import json
import re
from typing import Any

CITATION_RE = re.compile(r"\[(E[1-9][0-9]*)\]")
URL_RE = re.compile(r"https?://", re.IGNORECASE)
ALLOWED_STATUSES = {"answered", "insufficient_evidence", "needs_clinician"}
REQUIRED_KEYS = {"status", "answer_markdown", "citations", "reason"}


class GroundingError(ValueError):
    pass


def build_response_schema(allowed_evidence_ids: set[str]) -> dict[str, Any]:
    """Build a strict provider schema whose citation enum is scoped to this request."""
    ids = sorted(allowed_evidence_ids)
    if not ids:
        raise GroundingError("Cannot build a generation schema without retrieved evidence IDs.")
    return {
        "type": "object",
        "properties": {
            "status": {"type": "string", "enum": sorted(ALLOWED_STATUSES)},
            "answer_markdown": {"type": "string"},
            "citations": {
                "type": "array",
                "items": {"type": "string", "enum": ids},
            },
            "reason": {"type": "string"},
        },
        "required": ["status", "answer_markdown", "citations", "reason"],
        "additionalProperties": False,
    }


def parse_model_payload(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise GroundingError("The model did not return valid JSON. No answer was released.") from exc
    if not isinstance(data, dict):
        raise GroundingError("The model response must be one JSON object.")
    return data


def validate_model_payload(raw: str, allowed_evidence_ids: set[str], *, require_paragraph_citations: bool = True, reject_urls: bool = True) -> dict[str, Any]:
    data = parse_model_payload(raw)
    if set(data.keys()) != REQUIRED_KEYS:
        raise GroundingError("The model response must contain exactly status, answer_markdown, citations, and reason.")
    status = data.get("status")
    if status not in ALLOWED_STATUSES:
        raise GroundingError("The model returned an unsupported answer status.")
    answer = data.get("answer_markdown", "")
    citations = data.get("citations", [])
    reason = data.get("reason", "")
    if not isinstance(answer, str) or not isinstance(citations, list) or not all(isinstance(x, str) for x in citations) or not isinstance(reason, str):
        raise GroundingError("The model returned an invalid answer/citations/reason structure.")
    if len(citations) != len(set(citations)):
        raise GroundingError("The model returned duplicate citation IDs.")
    citation_set = set(citations)
    markers = set(CITATION_RE.findall(answer))
    if citation_set - allowed_evidence_ids or markers - allowed_evidence_ids:
        raise GroundingError("The model cited evidence that was not supplied. No answer was released.")
    if status == "answered":
        if not answer.strip() or not citation_set or not markers:
            raise GroundingError("An answered response requires text and at least one valid evidence citation.")
        if citation_set != markers:
            raise GroundingError("The citation list and visible citation markers do not match.")
        if require_paragraph_citations:
            paragraphs = [p.strip() for p in re.split(r"\n\s*\n", answer.strip()) if p.strip()]
            bullet_re = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
            for paragraph in paragraphs:
                lines = [line.strip() for line in paragraph.splitlines() if line.strip()]
                bullet_lines = [line for line in lines if bullet_re.match(line)]
                if bullet_lines:
                    if any(not CITATION_RE.search(line) for line in bullet_lines):
                        raise GroundingError("At least one factual bullet has no evidence citation. No answer was released.")
                    non_bullet = [line for line in lines if not bullet_re.match(line)]
                    if any(not CITATION_RE.search(line) for line in non_bullet):
                        raise GroundingError("An answer introduction paragraph has no evidence citation. No answer was released.")
                elif not CITATION_RE.search(paragraph):
                    raise GroundingError("At least one answer paragraph has no evidence citation. No answer was released.")
        if reject_urls and URL_RE.search(answer):
            raise GroundingError("The model inserted a URL; source links must come from the verified metadata layer.")
    else:
        # The service returns its own fixed safety response for these statuses.
        if answer.strip() or markers or citation_set:
            raise GroundingError("Abstention responses must have empty answer text and an empty citations array.")
    return {
        "status": status,
        "answer_markdown": answer.strip(),
        "citations": sorted(citation_set),
        "reason": reason[:500],
    }

from __future__ import annotations
from datetime import date
from typing import Any

ALLOWED_CLINICAL_REVIEW_ROLES = {
    "ophthalmologist",
    "retina_specialist",
    "diabetologist",
    "endocrinologist",
    "licensed_physician",
    "clinical_governance_team",
}


def _valid_review_attestation(approval: dict[str, Any], fingerprint: str, known_sources: set[str]) -> tuple[bool, str]:
    if approval.get("review_complete") is not True:
        return False, "Clinical source review has not been marked complete."
    role = str(approval.get("reviewer_role", "")).strip().casefold()
    if role not in ALLOWED_CLINICAL_REVIEW_ROLES:
        return False, "Reviewer role is missing or is not an accepted clinical-review role."
    reviewed_on = str(approval.get("reviewed_on", "")).strip()
    try:
        reviewed_date = date.fromisoformat(reviewed_on)
    except ValueError:
        return False, "reviewed_on must be a valid YYYY-MM-DD date."
    if reviewed_date > date.today():
        return False, "Review date cannot be in the future."
    valid_until_text = str(approval.get("approval_valid_until", "")).strip()
    try:
        valid_until = date.fromisoformat(valid_until_text)
    except ValueError:
        return False, "approval_valid_until must be a valid YYYY-MM-DD date."
    if valid_until < date.today() or valid_until < reviewed_date:
        return False, "Clinical source approval has expired or ends before the review date."
    if approval.get("approved_corpus_fingerprint") != fingerprint:
        return False, "Approval fingerprint does not match the current Phase 2 corpus. Re-review after corpus changes."
    approved = approval.get("approved_source_ids")
    if not isinstance(approved, list) or not approved:
        return False, "No source IDs have been explicitly approved."
    unknown = set(map(str, approved)) - known_sources
    if unknown:
        return False, f"Approval file contains unknown source IDs: {sorted(unknown)}"
    return True, "Clinical review attestation is structurally valid; credentials and clinical judgment must still be verified outside this software."


def select_allowed_sources(
    *, source_register: dict[str, dict[str, Any]], approval: dict[str, Any],
    fingerprint: str, draft_mode: bool
) -> tuple[set[str], str]:
    known = set(source_register)
    if draft_mode:
        allowed_statuses = {"review_currentness_before_release"}
        blocked_statuses = {"clinical_review_required_before_release", "blocked", "retired"}
        selected = {
            source_id for source_id, meta in source_register.items()
            if meta.get("status") in allowed_statuses and meta.get("status") not in blocked_statuses
        }
        return selected, "DRAFT ONLY: currentness-review sources may be used for non-patient development tests; clinically flagged sources remain excluded."
    valid, message = _valid_review_attestation(approval, fingerprint, known)
    if not valid:
        return set(), "STRICT RELEASE BLOCKED: " + message
    approved = set(map(str, approval["approved_source_ids"]))
    return approved, "Strict source allowlist loaded. This software cannot verify the reviewer's identity or clinical competence."


def filter_and_diversify(results: list[dict[str, Any]], allowed_sources: set[str], *, max_chunks: int, max_per_source: int) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    source_counts: dict[str, int] = {}
    seen_text_hashes: set[str] = set()
    import hashlib
    for result in results:
        chunk = result["chunk"]
        source_id = str(chunk.get("source_id", ""))
        if source_id not in allowed_sources:
            continue
        digest = hashlib.sha256(str(chunk.get("text", "")).encode("utf-8")).hexdigest()
        if digest in seen_text_hashes:
            continue
        if source_counts.get(source_id, 0) >= max_per_source:
            continue
        seen_text_hashes.add(digest)
        source_counts[source_id] = source_counts.get(source_id, 0) + 1
        selected.append(result)
        if len(selected) >= max_chunks:
            break
    return selected

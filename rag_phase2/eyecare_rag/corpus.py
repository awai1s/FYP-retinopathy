from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PHASE1_ARTIFACTS = PROJECT_ROOT / "rag_phase1" / "artifacts"
PHASE2_ROOT = PROJECT_ROOT / "rag_phase2"
PHASE2_ARTIFACTS = PHASE2_ROOT / "artifacts"

REQUIRED_CHUNK_FIELDS = (
    "chunk_id", "source_id", "document_id", "text", "title", "publisher",
    "url", "authority", "language", "retrieved_at", "content_sha256"
)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(
            f"Required file not found: {path}\n"
            "Run Phase 1 ingestion first: python .\\rag_phase1\\scripts\\ingest_sources.py"
        )
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON at {path.name}:{line_number}: {exc}") from exc
            if not isinstance(value, dict):
                raise ValueError(f"Expected a JSON object at {path.name}:{line_number}")
            rows.append(value)
    return rows


def corpus_fingerprint(chunks: list[dict[str, Any]]) -> str:
    """Stable fingerprint independent of JSON key order and file timestamps."""
    parts = [
        f"{row.get('chunk_id', '')}\t{row.get('content_sha256', '')}"
        for row in sorted(chunks, key=lambda item: str(item.get("chunk_id", "")))
    ]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def load_phase1_corpus(require_audit_pass: bool = True) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    chunks_path = PHASE1_ARTIFACTS / "chunks.jsonl"
    docs_path = PHASE1_ARTIFACTS / "documents.jsonl"
    manifest_path = PHASE1_ARTIFACTS / "source_manifest.jsonl"
    audit_path = PHASE1_ARTIFACTS / "audit_report.json"

    documents = read_jsonl(docs_path)
    chunks = read_jsonl(chunks_path)
    manifest = read_jsonl(manifest_path)
    if not documents or not chunks:
        raise ValueError("Phase 1 documents/chunks are empty. Re-run Phase 1 ingestion.")

    if require_audit_pass:
        if not audit_path.is_file():
            raise FileNotFoundError("Phase 1 audit_report.json is missing. Run audit_corpus.py first.")
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        if audit.get("status") != "PASS":
            raise ValueError("Phase 1 audit is not PASS. Fix Phase 1 issues before retrieval indexing.")
        if audit.get("issues"):
            error_items = [i for i in audit["issues"] if isinstance(i, dict) and i.get("severity") == "error"]
            if error_items:
                raise ValueError(f"Phase 1 audit contains errors: {error_items[:5]}")
        audit_chunk_hash = hashlib.sha256(
            "\n".join(str(row.get("content_sha256", "")) for row in chunks).encode("utf-8")
        ).hexdigest()
        if not audit.get("corpus_sha256") or audit.get("corpus_sha256") != audit_chunk_hash:
            raise ValueError(
                "Phase 1 audit hash does not match the current chunks.jsonl. "
                "Run Phase 1 audit_corpus.py again before continuing."
            )
        if audit.get("documents") != len(documents) or audit.get("chunks") != len(chunks):
            raise ValueError("Phase 1 audit counts do not match the current documents/chunks files. Re-run audit_corpus.py.")
    else:
        audit = {}

    # A source/document pair is unique in this corpus. This prevents a chunk from
    # citing one publisher while silently borrowing another document's ID.
    doc_by_source: dict[str, dict[str, Any]] = {}
    doc_ids: set[str] = set()
    for document in documents:
        required_doc_fields = ("source_id", "document_id", "title", "publisher", "url", "authority", "language", "text")
        missing_doc = [field for field in required_doc_fields if not document.get(field)]
        if missing_doc:
            raise ValueError(f"Document is missing required fields: {missing_doc}")
        source_id = str(document["source_id"])
        document_id = str(document["document_id"])
        if source_id in doc_by_source:
            raise ValueError(f"Duplicate document source_id found: {source_id}")
        if document_id in doc_ids:
            raise ValueError(f"Duplicate document_id found: {document_id}")
        if document["authority"] != "A":
            raise ValueError(f"Non-tier-A document blocked from medical retrieval: {source_id}")
        actual_document_hash = hashlib.sha256(str(document["text"]).encode("utf-8")).hexdigest()
        if document.get("text_sha256") != actual_document_hash:
            raise ValueError(f"Document text hash mismatch: {source_id}")
        doc_by_source[source_id] = document
        doc_ids.add(document_id)
    source_ids = set(doc_by_source)

    success_manifest_sources = {str(row.get("source_id", "")) for row in manifest if row.get("status") == "success"}
    if success_manifest_sources != source_ids:
        raise ValueError("Successful source_manifest entries do not match documents.jsonl. Re-run Phase 1 ingestion and audit.")

    seen_ids: set[str] = set()
    for row in chunks:
        missing = [field for field in REQUIRED_CHUNK_FIELDS if not row.get(field)]
        if missing:
            raise ValueError(f"Chunk {row.get('chunk_id', '<unknown>')} is missing fields: {missing}")
        chunk_id = str(row["chunk_id"])
        if chunk_id in seen_ids:
            raise ValueError(f"Duplicate chunk_id found: {chunk_id}")
        seen_ids.add(chunk_id)
        if row.get("authority") != "A":
            raise ValueError(f"Non-tier-A chunk blocked from medical retrieval: {chunk_id}")
        source_id = str(row["source_id"])
        document = doc_by_source.get(source_id)
        if document is None:
            raise ValueError(f"Orphan chunk has no matching document: {chunk_id}")
        if str(row["document_id"]) != str(document["document_id"]):
            raise ValueError(f"Chunk/document ID mismatch: {chunk_id}")
        for field in ("title", "publisher", "url", "authority", "language"):
            if row.get(field) != document.get(field):
                raise ValueError(f"Chunk/document metadata mismatch for '{field}': {chunk_id}")
        if not isinstance(row.get("text"), str) or len(row["text"].strip()) < 50:
            raise ValueError(f"Chunk is empty or too short: {chunk_id}")
        actual_text_hash = hashlib.sha256(row["text"].encode("utf-8")).hexdigest()
        if actual_text_hash != row["content_sha256"]:
            raise ValueError(f"Chunk text hash mismatch: {chunk_id}")

    meta = {
        "documents": len(documents),
        "chunks": len(chunks),
        "manifest_entries": len(manifest),
        "languages": sorted({str(row.get("language", "unknown")) for row in documents}),
        "sources": sorted(source_ids),
        "corpus_fingerprint": corpus_fingerprint(chunks),
        "phase1_audit_status": audit.get("status", "NOT_CHECKED"),
        "phase1_audit_hash": audit.get("corpus_sha256"),
    }
    return chunks, meta


def load_model_config() -> dict[str, Any]:
    path = PHASE2_ROOT / "config" / "models.json"
    return json.loads(path.read_text(encoding="utf-8"))


def load_source_review_register() -> dict[str, dict[str, Any]]:
    path = PHASE2_ROOT / "config" / "source_review_register.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("sources", [])
    return {str(row["source_id"]): row for row in rows if row.get("source_id")}


def load_eval_queries(path: Path | None = None) -> list[dict[str, Any]]:
    path = path or (PHASE2_ROOT / "config" / "evaluation_queries.jsonl")
    rows = read_jsonl(path)
    if not rows:
        raise ValueError("Evaluation query set is empty.")
    for row in rows:
        for field in ("id", "question", "relevant_sources", "answerable"):
            if field not in row:
                raise ValueError(f"Evaluation row missing {field}: {row}")
        if not isinstance(row["relevant_sources"], list):
            raise ValueError(f"relevant_sources must be a list for query {row['id']}.")
        if row["answerable"] and not row["relevant_sources"]:
            raise ValueError(f"Answerable query {row['id']} needs relevant_sources.")
    return rows

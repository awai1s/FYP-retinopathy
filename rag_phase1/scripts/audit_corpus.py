#!/usr/bin/env python3
"""Quality audit for Phase 1 corpus artifacts."""
from __future__ import annotations
import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "artifacts"

def read_jsonl(path: Path):
    if not path.exists():
        raise FileNotFoundError(f"Missing {path}. Run ingest_sources.py first.")
    rows = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path.name}:{line_no}: {exc}") from exc
    return rows

def main():
    docs = read_jsonl(ART / "documents.jsonl")
    chunks = read_jsonl(ART / "chunks.jsonl")
    manifest = read_jsonl(ART / "source_manifest.jsonl")
    issues = []
    if not docs: issues.append({"severity":"error","code":"NO_DOCUMENTS","detail":"No documents found"})
    if not chunks: issues.append({"severity":"error","code":"NO_CHUNKS","detail":"No chunks found"})
    ids = [c.get("chunk_id") for c in chunks]
    dup_ids = [k for k,v in Counter(ids).items() if v > 1]
    if dup_ids: issues.append({"severity":"error","code":"DUPLICATE_CHUNK_IDS","detail":dup_ids[:20]})
    hashes = [c.get("content_sha256") for c in chunks]
    dup_hashes = [k for k,v in Counter(hashes).items() if v > 1]
    if dup_hashes: issues.append({"severity":"warning","code":"DUPLICATE_CHUNK_TEXT","count":len(dup_hashes)})
    for c in chunks:
        text = c.get("text","")
        if len(text.split()) < 35:
            issues.append({"severity":"warning","code":"SHORT_CHUNK","chunk_id":c.get("chunk_id")})
        for field in ("source_id","document_id","title","publisher","authority","language","retrieved_at","content_sha256"):
            if not c.get(field):
                issues.append({"severity":"error","code":"MISSING_METADATA","chunk_id":c.get("chunk_id"),"field":field})
        if c.get("authority") != "A":
            issues.append({"severity":"error","code":"UNAPPROVED_AUTHORITY","chunk_id":c.get("chunk_id")})
        if re.search(r"(?i)(api[_-]?key|password\s*=|secret\s*=)", text):
            issues.append({"severity":"error","code":"POSSIBLE_SECRET","chunk_id":c.get("chunk_id")})
    source_ids = {d.get("source_id") for d in docs}
    orphan = [c.get("chunk_id") for c in chunks if c.get("source_id") not in source_ids]
    if orphan: issues.append({"severity":"error","code":"ORPHAN_CHUNKS","count":len(orphan)})
    report = {
        "schema_version":"1.0",
        "generated_at":datetime.now(timezone.utc).isoformat(),
        "documents":len(docs),
        "chunks":len(chunks),
        "manifest_entries":len(manifest),
        "languages":dict(Counter(d.get("language","unknown") for d in docs)),
        "sources":sorted(source_ids),
        "issues":issues,
        "status":"PASS" if not any(i["severity"]=="error" for i in issues) else "FAIL",
        "corpus_sha256":hashlib.sha256("\n".join(hashes).encode()).hexdigest()
    }
    (ART / "audit_report.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf-8")
    print(json.dumps(report,indent=2,ensure_ascii=False))
    return 0 if report["status"]=="PASS" else 2

if __name__ == "__main__":
    raise SystemExit(main())

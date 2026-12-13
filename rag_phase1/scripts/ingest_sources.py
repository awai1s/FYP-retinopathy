#!/usr/bin/env python3
"""Governed source ingestion for EyeCare AI RAG Phase 1.

Fetches only entries in config/source_registry.json and only HTTPS hosts
listed in config/allowed_domains.json. Produces reproducible JSONL artifacts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from typing import Any

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
REGISTRY_PATH = ROOT / "config" / "source_registry.json"
DOMAINS_PATH = ROOT / "config" / "allowed_domains.json"
RAW_DIR = ROOT / "raw"
ARTIFACT_DIR = ROOT / "artifacts"
USER_AGENT = "EyeCareAI-RAG-ResearchBot/1.0 (educational corpus ingestion; contact: project maintainer)"
MAX_BYTES = 25 * 1024 * 1024
TIMEOUT = (10, 35)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def clean_text(value: str) -> str:
    value = value.replace("\x00", " ")
    value = value.replace("\u00a0", " ")
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n[ \t]*\n[ \t]*\n+", "\n\n", value)
    return value.strip()


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def extract_html(data: bytes) -> tuple[str, list[str], str]:
    soup = BeautifulSoup(data, "html.parser")
    title = ""
    if soup.title:
        title = clean_text(soup.title.get_text(" ", strip=True))
    for node in soup(["script", "style", "nav", "footer", "header", "noscript", "svg", "form"]):
        node.decompose()
    main = soup.find("main") or soup.find("article") or soup.body or soup
    sections: list[str] = []
    current_heading = ""
    blocks: list[str] = []
    for node in main.find_all(["h1", "h2", "h3", "h4", "p", "li"], recursive=True):
        # Many pages wrap list-item values in <p> elements. Extracting both the
        # parent <li> and its child <p> duplicates the value (e.g. "Early
        # Symptoms: None" followed by another "None"). Keep the complete list
        # item and skip paragraph/list descendants already represented by it.
        if node.name == "p" and node.find_parent("li") is not None:
            continue
        if node.name == "li" and node.find_parent("li") is not None:
            continue

        text = clean_text(node.get_text(" ", strip=True))
        if not text or len(text) < 3:
            continue
        if node.name in ("h1", "h2", "h3", "h4"):
            current_heading = text
            sections.append(f"\n## {text}\n")
        else:
            prefix = f"[{current_heading}] " if current_heading else ""
            blocks.append(prefix + text)
            sections.append(text)
    body = clean_text("\n\n".join(sections))
    if len(body) < 250:
        # Fallback retains visible text if page layout is unusual.
        body = clean_text(main.get_text("\n", strip=True))
    return title, [b for b in blocks if b], body


def extract_pdf(data: bytes) -> tuple[str, list[str], str]:
    import io
    reader = PdfReader(io.BytesIO(data))
    pages = []
    for page_no, page in enumerate(reader.pages, start=1):
        text = clean_text(page.extract_text() or "")
        if text:
            pages.append(f"[Page {page_no}]\n{text}")
    body = clean_text("\n\n".join(pages))
    return "", pages, body


def extract_local(entry: dict[str, Any]) -> tuple[bytes, str]:
    rel = Path(str(entry.get("relative_path", "")))
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("Local source relative_path must stay inside source_files/")
    path = (ROOT / "source_files" / rel).resolve()
    source_root = (ROOT / "source_files").resolve()
    if source_root not in path.parents:
        raise ValueError("Local source path escaped source_files/")
    if not path.is_file():
        raise FileNotFoundError(path)
    data = path.read_bytes()
    if len(data) > MAX_BYTES:
        raise ValueError("Local file exceeds 25 MB limit")
    return data, path.suffix.lower().lstrip(".")


def fetch_remote(entry: dict[str, Any], allowed_domains: set[str]) -> tuple[bytes, str]:
    url = str(entry.get("url", "")).strip()
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValueError("Only HTTPS source URLs are accepted")
    host = (parsed.hostname or "").lower()
    expected_host = str(entry.get("allowed_domain", "")).lower()
    if host not in allowed_domains or host != expected_host:
        raise ValueError(f"Host is not explicitly allowlisted: {host}")
    response = requests.get(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/pdf,text/plain"},
        timeout=TIMEOUT,
        allow_redirects=True,
        stream=True,
    )
    response.raise_for_status()
    final = urlparse(response.url)
    if final.scheme != "https" or (final.hostname or "").lower() not in allowed_domains:
        raise ValueError("Redirect left the HTTPS allowlist")
    content_type = response.headers.get("Content-Type", "").split(";")[0].lower()
    chunks = []
    size = 0
    for block in response.iter_content(64 * 1024):
        if not block:
            continue
        size += len(block)
        if size > MAX_BYTES:
            raise ValueError("Remote source exceeds 25 MB limit")
        chunks.append(block)
    data = b"".join(chunks)
    ext = "pdf" if "pdf" in content_type or final.path.lower().endswith(".pdf") else "html"
    return data, ext


def make_chunks(document: dict[str, Any], target_words: int, overlap_words: int, min_words: int) -> list[dict[str, Any]]:
    # Paragraph-aware sliding windows; heading labels stay attached to their text.
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", document["text"]) if p.strip()]
    units: list[str] = []
    for para in paragraphs:
        words = para.split()
        if not words:
            continue
        if len(words) <= target_words:
            units.append(para)
        else:
            step = max(1, target_words - overlap_words)
            for start in range(0, len(words), step):
                piece = " ".join(words[start:start + target_words]).strip()
                if piece:
                    units.append(piece)
                if start + target_words >= len(words):
                    break

    chunks = []
    buffer: list[str] = []
    count = 0
    index = 0
    def emit(parts: list[str]) -> None:
        nonlocal index
        text = clean_text("\n\n".join(parts))
        word_count = len(text.split())
        if word_count < min_words:
            return
        index += 1
        digest = sha256(text.encode("utf-8"))
        chunks.append({
            "chunk_id": f'{document["source_id"]}__{index:04d}',
            "source_id": document["source_id"],
            "document_id": document["document_id"],
            "chunk_index": index - 1,
            "text": text,
            "word_count": word_count,
            "content_sha256": digest,
            "title": document["title"],
            "publisher": document["publisher"],
            "url": document["url"],
            "authority": document["authority"],
            "topics": document["topics"],
            "language": document["language"],
            "retrieved_at": document["retrieved_at"],
            "corpus_id": "eyecare_ai_medical_v1"
        })
    for unit in units:
        n = len(unit.split())
        if buffer and count + n > target_words:
            emit(buffer)
            # carry a small overlap from the tail of previous buffer
            tail = " ".join("\n\n".join(buffer).split()[-overlap_words:]) if overlap_words else ""
            buffer = [tail] if tail else []
            count = len(tail.split())
        buffer.append(unit)
        count += n
    if buffer:
        emit(buffer)
    return chunks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--delay", type=float, default=1.2, help="Seconds between remote requests (default: 1.2)")
    parser.add_argument("--source", action="append", help="Ingest only this source id; can be repeated")
    args = parser.parse_args()

    registry = load_json(REGISTRY_PATH)
    domain_cfg = load_json(DOMAINS_PATH)
    allowed_domains = {str(x).lower() for x in domain_cfg["allowed_domains"]}
    entries = registry["sources"]
    if args.source:
        wanted = set(args.source)
        entries = [e for e in entries if e.get("id") in wanted]
        missing = wanted - {e.get("id") for e in entries}
        if missing:
            print("Unknown source id(s): " + ", ".join(sorted(missing)), file=sys.stderr)
            return 2

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    documents: list[dict[str, Any]] = []
    chunks: list[dict[str, Any]] = []
    manifest: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    seen_hashes: set[str] = set()
    target = int(registry.get("default_chunking", {}).get("target_words", 190))
    overlap = int(registry.get("default_chunking", {}).get("overlap_words", 35))
    minimum = int(registry.get("default_chunking", {}).get("min_chunk_words", 35))

    for pos, entry in enumerate(entries):
        source_id = str(entry.get("id", "")).strip()
        started = utc_now()
        try:
            if not source_id or not re.fullmatch(r"[a-z0-9_]+", source_id):
                raise ValueError("Source id must contain only lowercase letters, digits and underscores")
            if entry.get("authority") not in ("A", "B", "C"):
                raise ValueError("authority must be A, B or C")
            if entry.get("authority") != "A":
                raise ValueError("Phase 1 ingestion is restricted to authority tier A")
            if entry.get("source_type") == "local":
                data, ext = extract_local(entry)
                url = ""
            else:
                data, ext = fetch_remote(entry, allowed_domains)
                url = entry["url"]
            raw_hash = sha256(data)
            raw_name = f"{source_id}_{raw_hash[:12]}.{ext}"
            raw_path = RAW_DIR / raw_name
            raw_path.write_bytes(data)

            if ext in ("html", "htm"):
                extracted_title, paragraphs, body = extract_html(data)
            elif ext == "pdf":
                extracted_title, paragraphs, body = extract_pdf(data)
            elif ext in ("txt", "md"):
                body = clean_text(data.decode("utf-8-sig", errors="replace"))
                extracted_title, paragraphs = "", [p.strip() for p in body.split("\n\n") if p.strip()]
            else:
                raise ValueError(f"Unsupported source format: {ext}")

            if len(body) < 250:
                raise ValueError("Extracted text is too short (<250 characters); likely scanned/blocked/incorrect source")
            title = str(entry.get("title") or extracted_title or source_id)
            document = {
                "document_id": f"{source_id}_{raw_hash[:12]}",
                "source_id": source_id,
                "title": title,
                "publisher": entry["publisher"],
                "url": url,
                "authority": entry["authority"],
                "topics": entry.get("topics", []),
                "language": entry.get("language", "en"),
                "source_type": ext,
                "retrieved_at": utc_now(),
                "raw_sha256": raw_hash,
                "text_sha256": sha256(body.encode("utf-8")),
                "raw_snapshot": str(raw_path.relative_to(ROOT)).replace("\\", "/"),
                "text": body
            }
            if document["text_sha256"] in seen_hashes:
                manifest.append({
                    "source_id": source_id, "status": "duplicate_content",
                    "title": title, "url": url, "raw_sha256": raw_hash,
                    "retrieved_at": document["retrieved_at"]
                })
                print(f"[DUPLICATE] {source_id}")
                continue
            seen_hashes.add(document["text_sha256"])
            new_chunks = make_chunks(document, target, overlap, minimum)
            if not new_chunks:
                raise ValueError("No chunks met the minimum word threshold")
            documents.append(document)
            chunks.extend(new_chunks)
            manifest.append({
                "source_id": source_id, "status": "success", "title": title,
                "publisher": entry["publisher"], "url": url,
                "authority": entry["authority"], "topics": entry.get("topics", []),
                "language": entry.get("language", "en"), "source_type": ext,
                "raw_sha256": raw_hash, "text_sha256": document["text_sha256"],
                "document_id": document["document_id"], "chunk_count": len(new_chunks),
                "retrieved_at": document["retrieved_at"]
            })
            print(f"[OK] {source_id}: {len(body):,} chars, {len(new_chunks)} chunks")
        except Exception as exc:
            errors.append({"source_id": source_id, "error": f"{type(exc).__name__}: {exc}"})
            manifest.append({"source_id": source_id, "status": "failed", "error": str(exc), "attempted_at": started})
            print(f"[FAILED] {source_id}: {exc}", file=sys.stderr)
        if pos < len(entries) - 1 and entry.get("source_type") != "local":
            time.sleep(max(0.0, args.delay))

    # Never silently overwrite with an empty run.
    if not documents:
        print("No documents were ingested. Existing artifacts were left untouched.", file=sys.stderr)
        return 1

    write_jsonl(ARTIFACT_DIR / "documents.jsonl", documents)
    write_jsonl(ARTIFACT_DIR / "chunks.jsonl", chunks)
    write_jsonl(ARTIFACT_DIR / "source_manifest.jsonl", manifest)
    report = {
        "schema_version": "1.0",
        "corpus_id": registry.get("corpus_id"),
        "generated_at": utc_now(),
        "registry_path": str(REGISTRY_PATH.relative_to(ROOT)).replace("\\", "/"),
        "documents_succeeded": len(documents),
        "chunks_created": len(chunks),
        "sources_attempted": len(entries),
        "sources_failed": len(errors),
        "errors": errors,
        "chunking": {"target_words": target, "overlap_words": overlap, "min_chunk_words": minimum},
        "corpus_sha256": sha256("\n".join(c["content_sha256"] for c in chunks).encode("utf-8"))
    }
    (ARTIFACT_DIR / "ingestion_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"\nIngestion complete: {len(documents)} documents, {len(chunks)} chunks, {len(errors)} failures.")
    print(f"Report: {ARTIFACT_DIR / 'ingestion_report.json'}")
    return 0 if not errors else 3


if __name__ == "__main__":
    raise SystemExit(main())

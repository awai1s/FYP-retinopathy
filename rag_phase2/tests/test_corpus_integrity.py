from __future__ import annotations
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = PACKAGE_ROOT.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from rag_phase2.eyecare_rag import corpus as corpus_module


class Phase1CorpusIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.artifacts = Path(self.temp.name) / "rag_phase1" / "artifacts"
        self.artifacts.mkdir(parents=True)
        self.document_text = (
            "Diabetic retinopathy is an eye condition that affects blood vessels in the retina. "
            "A dilated eye examination helps identify disease early. Regular diabetes management "
            "and professional eye care can help protect vision. This sentence adds more useful "
            "context so the synthetic passage is long enough for Phase 2 input validation."
        )
        self.chunk_text = self.document_text
        self.source_id = "nei_diabetic_retinopathy"
        self.document_id = "nei_diabetic_retinopathy_test"
        self.document = {
            "source_id": self.source_id,
            "document_id": self.document_id,
            "title": "Diabetic Retinopathy",
            "publisher": "National Eye Institute",
            "url": "https://www.nei.nih.gov/example",
            "authority": "A",
            "language": "en",
            "text": self.document_text,
            "text_sha256": hashlib.sha256(self.document_text.encode("utf-8")).hexdigest(),
        }
        self.chunk = {
            "chunk_id": self.source_id + "__0001",
            "source_id": self.source_id,
            "document_id": self.document_id,
            "text": self.chunk_text,
            "title": self.document["title"],
            "publisher": self.document["publisher"],
            "url": self.document["url"],
            "authority": "A",
            "language": "en",
            "retrieved_at": "2026-12-10T00:00:00+00:00",
            "content_sha256": hashlib.sha256(self.chunk_text.encode("utf-8")).hexdigest(),
        }
        self.manifest = {"source_id": self.source_id, "status": "success"}
        self._write_inputs()

    def tearDown(self):
        self.temp.cleanup()

    def _write_jsonl(self, filename: str, rows: list[dict]):
        path = self.artifacts / filename
        path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")

    def _write_inputs(self):
        self._write_jsonl("documents.jsonl", [self.document])
        self._write_jsonl("chunks.jsonl", [self.chunk])
        self._write_jsonl("source_manifest.jsonl", [self.manifest])
        chunk_hash = hashlib.sha256(self.chunk["content_sha256"].encode("utf-8")).hexdigest()
        audit = {"status": "PASS", "issues": [], "documents": 1, "chunks": 1, "corpus_sha256": chunk_hash}
        (self.artifacts / "audit_report.json").write_text(json.dumps(audit), encoding="utf-8")

    def _load(self):
        with patch.object(corpus_module, "PHASE1_ARTIFACTS", self.artifacts):
            return corpus_module.load_phase1_corpus(require_audit_pass=True)

    def test_valid_audited_corpus_loads(self):
        chunks, meta = self._load()
        self.assertEqual(len(chunks), 1)
        self.assertEqual(meta["phase1_audit_status"], "PASS")
        self.assertEqual(meta["sources"], [self.source_id])

    def test_stale_phase1_audit_hash_is_rejected(self):
        self.chunk["text"] += " The chunk changed after its audit."
        self.chunk["content_sha256"] = hashlib.sha256(self.chunk["text"].encode("utf-8")).hexdigest()
        self._write_jsonl("chunks.jsonl", [self.chunk])
        with self.assertRaisesRegex(ValueError, "audit hash does not match"):
            self._load()

    def test_chunk_document_link_mismatch_is_rejected(self):
        self.chunk["document_id"] = "another_document"
        new_hash = hashlib.sha256(self.chunk["text"].encode("utf-8")).hexdigest()
        self.chunk["content_sha256"] = new_hash
        self._write_jsonl("chunks.jsonl", [self.chunk])
        audit_hash = hashlib.sha256(new_hash.encode("utf-8")).hexdigest()
        audit = {"status": "PASS", "issues": [], "documents": 1, "chunks": 1, "corpus_sha256": audit_hash}
        (self.artifacts / "audit_report.json").write_text(json.dumps(audit), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Chunk/document ID mismatch"):
            self._load()

    def test_chunk_text_hash_mismatch_is_rejected(self):
        self.chunk["content_sha256"] = "0" * 64
        self._write_jsonl("chunks.jsonl", [self.chunk])
        audit_hash = hashlib.sha256(self.chunk["content_sha256"].encode("utf-8")).hexdigest()
        audit = {"status": "PASS", "issues": [], "documents": 1, "chunks": 1, "corpus_sha256": audit_hash}
        (self.artifacts / "audit_report.json").write_text(json.dumps(audit), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Chunk text hash mismatch"):
            self._load()


if __name__ == "__main__":
    unittest.main(verbosity=2)

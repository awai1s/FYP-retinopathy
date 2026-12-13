from __future__ import annotations
import sys
import unittest
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = PACKAGE_ROOT.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from rag_phase2.eyecare_rag.bm25 import BM25Index
from rag_phase2.eyecare_rag.hybrid import reciprocal_rank_fusion
from rag_phase2.eyecare_rag.metrics import query_metrics
from rag_phase2.eyecare_rag.tokenizer import tokenize
from rag_phase2.eyecare_rag.corpus import corpus_fingerprint


class RetrievalCoreTests(unittest.TestCase):
    def setUp(self):
        self.chunks = [
            {"chunk_id": "a1", "source_id": "nei", "text": "Diabetic retinopathy affects blood vessels in the retina."},
            {"chunk_id": "b1", "source_id": "cdc", "text": "Diabetes can cause vision loss and other eye problems."},
            {"chunk_id": "c1", "source_id": "niddk", "text": "A dilated eye examination can detect diabetic eye disease."},
        ]

    def test_unicode_tokenization_and_stopwords(self):
        self.assertEqual(tokenize("What can diabetes do?"), ["diabetes"])
        self.assertIn("retinopathy", tokenize("Retinopathy and retina"))

    def test_bm25_prefers_exact_relevant_chunk(self):
        results = BM25Index(self.chunks).search("diabetic retinopathy retina", 3)
        self.assertEqual(results[0]["chunk"]["chunk_id"], "a1")
        self.assertGreater(results[0]["score"], 0)

    def test_bm25_omits_zero_overlap_passages(self):
        results = BM25Index(self.chunks).search("xylophone astrophysics", 3)
        self.assertEqual(results, [])

    def test_rrf_combines_ranked_lists(self):
        lexical = [{"chunk": self.chunks[0], "score": 2.0}, {"chunk": self.chunks[1], "score": 1.0}]
        dense = [{"chunk": self.chunks[1], "score": 0.9}, {"chunk": self.chunks[0], "score": 0.8}]
        results = reciprocal_rank_fusion(lexical, dense)
        self.assertEqual({x["chunk"]["chunk_id"] for x in results}, {"a1", "b1"})
        self.assertEqual(results[0]["score_type"], "rrf")

    def test_source_level_metrics(self):
        results = [{"chunk": self.chunks[1]}, {"chunk": self.chunks[0]}]
        values = query_metrics(results, ["nei"], 2)
        self.assertEqual(values["source_hit_at_1"], 0)
        self.assertEqual(values["source_hit_at_2"], 1)
        self.assertEqual(values["source_mrr_at_2"], 0.5)

    def test_fingerprint_is_order_independent(self):
        records = [
            {"chunk_id": "z", "content_sha256": "22"},
            {"chunk_id": "a", "content_sha256": "11"},
        ]
        self.assertEqual(corpus_fingerprint(records), corpus_fingerprint(list(reversed(records))))


if __name__ == "__main__":
    unittest.main(verbosity=2)

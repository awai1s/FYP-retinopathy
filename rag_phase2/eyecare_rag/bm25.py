from __future__ import annotations
import math
from collections import Counter
from typing import Any
from .tokenizer import tokenize


class BM25Index:
    """Small dependency-free BM25 index; rebuilt from Phase 1 chunks in memory."""
    def __init__(self, chunks: list[dict[str, Any]], k1: float = 1.5, b: float = 0.75):
        if not chunks:
            raise ValueError("Cannot build BM25 over an empty corpus.")
        self.chunks = chunks
        self.k1 = float(k1)
        self.b = float(b)
        self.tokens = [tokenize(str(row["text"])) for row in chunks]
        self.term_frequencies = [Counter(doc) for doc in self.tokens]
        self.doc_lengths = [len(doc) for doc in self.tokens]
        self.avgdl = sum(self.doc_lengths) / max(len(self.doc_lengths), 1)
        self.document_frequency: Counter[str] = Counter()
        for frequencies in self.term_frequencies:
            self.document_frequency.update(frequencies.keys())
        self.n_docs = len(chunks)

    def score_all(self, query: str) -> list[float]:
        query_terms = set(tokenize(query))
        scores = [0.0] * self.n_docs
        if not query_terms:
            return scores
        for term in query_terms:
            df = self.document_frequency.get(term, 0)
            if not df:
                continue
            idf = math.log(1.0 + (self.n_docs - df + 0.5) / (df + 0.5))
            for index, frequencies in enumerate(self.term_frequencies):
                tf = frequencies.get(term, 0)
                if not tf:
                    continue
                length_norm = self.k1 * (1.0 - self.b + self.b * self.doc_lengths[index] / max(self.avgdl, 1e-9))
                scores[index] += idf * (tf * (self.k1 + 1.0)) / (tf + length_norm)
        return scores

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        scores = self.score_all(query)
        order = sorted(range(self.n_docs), key=lambda i: (-scores[i], str(self.chunks[i]["chunk_id"])))
        # Do not return zero-overlap passages. Treating arbitrary tie-broken rows as
        # lexical hits would pollute reciprocal-rank fusion for out-of-vocabulary queries.
        return [
            {"chunk": self.chunks[i], "score": float(scores[i]), "score_type": "bm25", "component_scores": {"bm25": float(scores[i])}}
            for i in order
            if scores[i] > 0.0
        ][:max(0, top_k)]

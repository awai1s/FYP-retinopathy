from __future__ import annotations
from typing import Any
import numpy as np
from .bm25 import BM25Index
from .corpus import corpus_fingerprint
from .dense import create_embedding_model, embed_query, load_dense_index
from .hybrid import reciprocal_rank_fusion


class RetrievalEngine:
    def __init__(self, chunks: list[dict[str, Any]], model_key: str | None = None):
        if not chunks:
            raise ValueError("Cannot initialize retrieval with an empty corpus.")
        self.chunks = chunks
        self.bm25 = BM25Index(chunks)
        self.model_key = model_key
        self.chunk_by_id = {str(row["chunk_id"]): row for row in chunks}
        self.dense_vectors: np.ndarray | None = None
        self.dense_chunk_ids: list[str] | None = None
        self.dense_meta: dict[str, Any] | None = None
        self.embedding_model = None
        if model_key:
            self.dense_vectors, self.dense_chunk_ids, self.dense_meta = load_dense_index(
                model_key, corpus_fingerprint(chunks)
            )
            self.embedding_model = create_embedding_model(model_key)
            missing_ids = set(self.dense_chunk_ids) - set(self.chunk_by_id)
            if missing_ids:
                raise ValueError(f"Dense index references missing chunk IDs: {sorted(missing_ids)[:5]}")

    def _dense_search(self, query: str, top_k: int) -> list[dict[str, Any]]:
        if self.model_key is None or self.dense_vectors is None or self.dense_chunk_ids is None:
            raise ValueError("Dense retrieval requires a model_key and a matching built dense index.")
        query_vector = embed_query(query, self.embedding_model)
        if query_vector.shape[0] != self.dense_vectors.shape[1]:
            raise ValueError("Query embedding dimension differs from indexed vectors.")
        scores = self.dense_vectors @ query_vector
        order = np.argsort(-scores, kind="stable")[:max(0, top_k)]
        results = []
        for index in order:
            chunk_id = self.dense_chunk_ids[int(index)]
            results.append({
                "chunk": self.chunk_by_id[chunk_id],
                "score": float(scores[int(index)]),
                "score_type": "cosine_similarity",
                "component_scores": {"dense": float(scores[int(index)])},
            })
        return results

    def retrieve(self, query: str, mode: str = "hybrid", top_k: int = 5) -> list[dict[str, Any]]:
        query = (query or "").strip()
        if not query:
            raise ValueError("Query cannot be empty.")
        if top_k < 1 or top_k > 50:
            raise ValueError("top_k must be between 1 and 50.")
        if mode == "bm25":
            return self.bm25.search(query, top_k)
        if mode == "dense":
            return self._dense_search(query, top_k)
        if mode == "hybrid":
            if self.model_key is None:
                raise ValueError("Hybrid retrieval requires a dense model index. Build one first.")
            # Small current corpus: rank all chunks in each retriever before fusion.
            lexical = self.bm25.search(query, len(self.chunks))
            dense = self._dense_search(query, len(self.chunks))
            return reciprocal_rank_fusion(lexical, dense)[:top_k]
        raise ValueError("mode must be one of: bm25, dense, hybrid")

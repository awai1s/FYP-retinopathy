from __future__ import annotations
from typing import Any


def reciprocal_rank_fusion(
    lexical_results: list[dict[str, Any]],
    dense_results: list[dict[str, Any]],
    rank_constant: int = 60,
    lexical_weight: float = 1.0,
    dense_weight: float = 1.0,
) -> list[dict[str, Any]]:
    """Combine two ranked lists without assuming BM25 and cosine scores share a scale."""
    combined: dict[str, dict[str, Any]] = {}
    for component_name, results, weight in (
        ("bm25", lexical_results, lexical_weight),
        ("dense", dense_results, dense_weight),
    ):
        for rank, result in enumerate(results, start=1):
            chunk = result["chunk"]
            chunk_id = str(chunk["chunk_id"])
            entry = combined.setdefault(
                chunk_id,
                {"chunk": chunk, "score": 0.0, "score_type": "rrf", "component_scores": {}, "component_ranks": {}},
            )
            entry["score"] += float(weight) / (rank_constant + rank)
            entry["component_scores"][component_name] = float(result["score"])
            entry["component_ranks"][component_name] = rank
    return sorted(combined.values(), key=lambda item: (-item["score"], str(item["chunk"]["chunk_id"])))

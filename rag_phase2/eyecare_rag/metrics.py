from __future__ import annotations
import math
from typing import Any


def query_metrics(results: list[dict[str, Any]], relevant_sources: list[str], source_k: int = 2) -> dict[str, Any]:
    """Score source-level relevance on a deduplicated source ranking.

    The seed set labels relevant source documents, not individual chunks. A source
    is therefore counted once, at its first appearance in the ranked chunk list.
    """
    if source_k < 1:
        raise ValueError("source_k must be at least 1")
    relevant = set(relevant_sources)
    ranked_sources: list[str] = []
    seen: set[str] = set()
    for item in results:
        source_id = str(item["chunk"].get("source_id", ""))
        if source_id and source_id not in seen:
            seen.add(source_id)
            ranked_sources.append(source_id)
    top_sources = ranked_sources[:source_k]
    binary = [1 if source_id in relevant else 0 for source_id in top_sources]
    first_relevant_rank = next((i + 1 for i, value in enumerate(binary) if value), None)
    reciprocal_rank = 1.0 / first_relevant_rank if first_relevant_rank else 0.0
    dcg = sum(value / math.log2(rank + 1) for rank, value in enumerate(binary, start=1))
    ideal_count = min(len(relevant), source_k)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_count + 1))
    found_sources = set(top_sources) & relevant
    return {
        "source_hit_at_1": int(bool(binary[:1]) and binary[0] == 1),
        f"source_hit_at_{source_k}": int(any(binary)),
        f"source_mrr_at_{source_k}": reciprocal_rank,
        f"source_ndcg_at_{source_k}": (dcg / idcg) if idcg else 0.0,
        f"source_coverage_at_{source_k}": len(found_sources) / max(len(relevant), 1),
        "first_relevant_source_rank": first_relevant_rank or "",
        "unique_sources_returned": len(ranked_sources),
    }

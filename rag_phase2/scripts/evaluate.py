from __future__ import annotations
import argparse
import csv
import json
import platform
import statistics
import time
from pathlib import Path
from importlib.metadata import PackageNotFoundError, version
import numpy as np
from rag_phase2.eyecare_rag.corpus import load_phase1_corpus, load_eval_queries, load_source_review_register, PHASE2_ARTIFACTS
from rag_phase2.eyecare_rag.dense import model_keys, index_path
from rag_phase2.eyecare_rag.metrics import query_metrics
from rag_phase2.eyecare_rag.retriever import RetrievalEngine


def mean(values: list[float]) -> float:
    return float(statistics.mean(values)) if values else 0.0


def fastembed_version() -> str:
    try:
        return version("fastembed")
    except PackageNotFoundError:
        return "not-installed (BM25-only evaluation)"


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate BM25, dense and hybrid retrieval on the Phase 2 seed query set.")
    parser.add_argument("--mode", choices=["all", "bm25", "dense", "hybrid"], default="all")
    parser.add_argument("--top-k", type=int, default=5, help="Number of ranked chunks to save for inspection.")
    parser.add_argument("--source-k", type=int, default=2, help="Number of unique source documents used for source-level metrics.")
    parser.add_argument("--model", choices=["all", *model_keys()], default="all")
    args = parser.parse_args()
    if args.top_k < 1 or args.top_k > 20:
        parser.error("--top-k must be between 1 and 20")
    if args.source_k < 1 or args.source_k > 3:
        parser.error("--source-k must be between 1 and 3 for the current three-source corpus")

    chunks, meta = load_phase1_corpus(require_audit_pass=True)
    source_review = load_source_review_register()
    queries = [q for q in load_eval_queries() if q.get("answerable", True)]
    known_sources = set(meta["sources"])
    for query in queries:
        unknown = set(query["relevant_sources"]) - known_sources
        if unknown:
            raise ValueError(f"Evaluation query {query['id']} refers to unknown source IDs: {sorted(unknown)}")
    PHASE2_ARTIFACTS.mkdir(parents=True, exist_ok=True)

    modes: list[tuple[str, str | None]] = []
    if args.mode in ("all", "bm25"):
        modes.append(("bm25", None))
    models_to_test = model_keys() if args.model == "all" else [args.model]
    for model_key in models_to_test:
        if args.mode in ("all", "dense") and index_path(model_key).is_file():
            modes.append(("dense", model_key))
        if args.mode in ("all", "hybrid") and index_path(model_key).is_file():
            modes.append(("hybrid", model_key))
    if not modes:
        raise RuntimeError("No retrieval modes available. Build at least one dense index or run --mode bm25.")

    query_rows: list[dict] = []
    review_rows: list[dict] = []
    summaries: list[dict] = []
    for mode, model_key in modes:
        engine = RetrievalEngine(chunks, model_key=model_key)
        metric_rows = []
        latencies = []
        label = mode if model_key is None else f"{mode}:{model_key}"
        print(f"Evaluating {label} ({len(queries)} queries)...")
        for query in queries:
            started = time.perf_counter()
            results = engine.retrieve(query["question"], mode=mode, top_k=args.top_k)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            latencies.append(elapsed_ms)
            metrics = query_metrics(results, query["relevant_sources"], args.source_k)
            metric_rows.append(metrics)
            ranked_ids = [r["chunk"]["chunk_id"] for r in results]
            ranked_sources = [r["chunk"]["source_id"] for r in results]
            query_rows.append({
                "query_id": query["id"],
                "question": query["question"],
                "topic": query.get("topic", ""),
                "mode": mode,
                "model_key": model_key or "",
                "relevant_sources": ";".join(query["relevant_sources"]),
                "ranked_chunk_ids": ";".join(ranked_ids),
                "ranked_source_ids": ";".join(ranked_sources),
                "unique_ranked_source_ids": ";".join(dict.fromkeys(ranked_sources)),
                "unique_sources_returned": metrics["unique_sources_returned"],
                "first_relevant_source_rank": metrics["first_relevant_source_rank"],
                "source_hit_at_1": metrics["source_hit_at_1"],
                f"source_hit_at_{args.source_k}": metrics[f"source_hit_at_{args.source_k}"],
                f"source_mrr_at_{args.source_k}": metrics[f"source_mrr_at_{args.source_k}"],
                f"source_ndcg_at_{args.source_k}": metrics[f"source_ndcg_at_{args.source_k}"],
                f"source_coverage_at_{args.source_k}": metrics[f"source_coverage_at_{args.source_k}"],
                "latency_ms": round(elapsed_ms, 3),
            })
            relevant = set(query["relevant_sources"])
            for rank, result in enumerate(results, start=1):
                chunk = result["chunk"]
                review_rows.append({
                    "query_id": query["id"],
                    "question": query["question"],
                    "mode": mode,
                    "model_key": model_key or "",
                    "rank": rank,
                    "chunk_id": chunk["chunk_id"],
                    "source_id": chunk["source_id"],
                    "source_relevant_by_seed_label": int(chunk["source_id"] in relevant),
                    "score": result["score"],
                    "publisher": chunk["publisher"],
                    "title": chunk["title"],
                    "url": chunk["url"],
                    "source_page_date_observed": source_review.get(chunk["source_id"], {}).get("page_date_observed", "not_recorded"),
                    "source_review_status": source_review.get(chunk["source_id"], {}).get("status", "not_recorded"),
                    "text_excerpt": chunk["text"][:650].replace("\n", " "),
                    "human_relevance_0_to_3": "",
                    "human_notes": "",
                })

        summary = {
            "mode": mode,
            "model_key": model_key,
            "queries": len(metric_rows),
            "top_k_chunks_saved": args.top_k,
            "source_k_for_metrics": args.source_k,
            "source_hit_rate_at_1": mean([float(x["source_hit_at_1"]) for x in metric_rows]),
            f"source_hit_rate_at_{args.source_k}": mean([float(x[f"source_hit_at_{args.source_k}"]) for x in metric_rows]),
            f"source_mrr_at_{args.source_k}": mean([float(x[f"source_mrr_at_{args.source_k}"]) for x in metric_rows]),
            f"source_ndcg_at_{args.source_k}": mean([float(x[f"source_ndcg_at_{args.source_k}"]) for x in metric_rows]),
            f"source_coverage_at_{args.source_k}": mean([float(x[f"source_coverage_at_{args.source_k}"]) for x in metric_rows]),
            "mean_query_latency_ms": mean(latencies),
            "median_query_latency_ms": float(statistics.median(latencies)) if latencies else 0.0,
        }
        summaries.append(summary)
        print(f"  Source Hit@{args.source_k}: {summary[f'source_hit_rate_at_{args.source_k}']:.3f} | Source MRR@{args.source_k}: {summary[f'source_mrr_at_{args.source_k}']:.3f}")

    report = {
        "schema_version": "1.0",
        "evaluation_name": "EyeCare AI medical retrieval seed benchmark",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "fastembed_version": fastembed_version(),
        "numpy_version": np.__version__,
        "corpus_fingerprint": meta["corpus_fingerprint"],
        "corpus_chunks": len(chunks),
        "query_count": len(queries),
        "top_k_chunks_saved": args.top_k,
        "source_k_for_metrics": args.source_k,
        "retrieval_modes": summaries,
        "interpretation_warning": (
            "This is a small seed benchmark. Ground truth labels relevant source documents, not exact answer-bearing chunks. "
            "Metrics rank unique source documents using source-level labels; they are retrieval diagnostics, not clinical validation or proof of answer correctness. "
            "Review evaluation_results.csv and retrieval_manual_review.csv before selecting a retriever."
        ),
        "latency_measurement_note": "Per-query embedding and ranking time after model initialization; first inference may include ONNX warm-up. Model download, model initialization and corpus indexing are excluded.",
        "urdu_status": "NOT_EVALUATED: Phase 1 corpus and this seed query set are English-only.",
    }
    (PHASE2_ARTIFACTS / "evaluation_summary.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    with (PHASE2_ARTIFACTS / "evaluation_results.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        if query_rows:
            writer = csv.DictWriter(handle, fieldnames=list(query_rows[0].keys()))
            writer.writeheader(); writer.writerows(query_rows)
    with (PHASE2_ARTIFACTS / "retrieval_manual_review.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        if review_rows:
            writer = csv.DictWriter(handle, fieldnames=list(review_rows[0].keys()))
            writer.writeheader(); writer.writerows(review_rows)
    print("\nEvaluation complete.")
    print(f"Summary: {PHASE2_ARTIFACTS / 'evaluation_summary.json'}")
    print(f"Per-query results: {PHASE2_ARTIFACTS / 'evaluation_results.csv'}")
    print(f"Manual review: {PHASE2_ARTIFACTS / 'retrieval_manual_review.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

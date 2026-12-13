from __future__ import annotations
import argparse
import json
from rag_phase2.eyecare_rag.corpus import load_phase1_corpus, load_source_review_register
from rag_phase2.eyecare_rag.dense import model_keys
from rag_phase2.eyecare_rag.retriever import RetrievalEngine


def main() -> int:
    parser = argparse.ArgumentParser(description="Retrieve source-grounded evidence from the Phase 1 corpus.")
    parser.add_argument("--question", required=True)
    parser.add_argument("--mode", choices=["bm25", "dense", "hybrid"], default="hybrid")
    parser.add_argument("--model", choices=model_keys(), default="bge_small_en")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON instead of formatted results.")
    args = parser.parse_args()
    chunks, meta = load_phase1_corpus(require_audit_pass=True)
    source_review = load_source_review_register()
    engine = RetrievalEngine(chunks, model_key=args.model if args.mode in ("dense", "hybrid") else None)
    results = engine.retrieve(args.question, mode=args.mode, top_k=args.top_k)

    output = []
    for rank, result in enumerate(results, start=1):
        chunk = result["chunk"]
        output.append({
            "rank": rank,
            "score": result["score"],
            "score_type": result["score_type"],
            "component_scores": result.get("component_scores", {}),
            "chunk_id": chunk["chunk_id"],
            "source_id": chunk["source_id"],
            "title": chunk["title"],
            "publisher": chunk["publisher"],
            "url": chunk["url"],
            "authority": chunk["authority"],
            "language": chunk["language"],
            "source_page_date_observed": source_review.get(chunk["source_id"], {}).get("page_date_observed", "not_recorded"),
            "source_review_status": source_review.get(chunk["source_id"], {}).get("status", "not_recorded"),
            "source_review_note": source_review.get(chunk["source_id"], {}).get("notes", ""),
            "text": chunk["text"],
        })
    payload = {
        "question": args.question,
        "mode": args.mode,
        "model": args.model if args.mode in ("dense", "hybrid") else None,
        "corpus_fingerprint": meta["corpus_fingerprint"],
        "results": output,
        "notice": "Retrieved evidence only. This command does not generate a medical answer or diagnose a patient.",
    }
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(f"Question: {args.question}\nMode: {args.mode}" + (f" | Model: {args.model}" if payload["model"] else ""))
        print("-" * 88)
        for item in output:
            print(f"#{item['rank']} | {item['chunk_id']} | score={item['score']:.6f} ({item['score_type']})")
            print(f"Source: {item['publisher']} | {item['title']} | authority={item['authority']}")
            print(f"URL: {item['url']}")
            print(f"Page date: {item['source_page_date_observed']} | Review status: {item['source_review_status']}")
            print(item["text"][:900].replace("\n", " "))
            print("-" * 88)
        print("Evidence retrieval only; no generated medical answer.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys

from rag_phase2.eyecare_rag.corpus import load_phase1_corpus, load_source_review_register
from rag_phase2.eyecare_rag.retriever import RetrievalEngine
from rag_phase3.eyecare_rag_gen.settings import ARTIFACTS, load_policy, load_source_approval
from rag_phase3.eyecare_rag_gen.service import AnswerService


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a strictly evidence-grounded EyeCare AI medical-education draft or reviewed-source answer.")
    parser.add_argument("--question", required=True, help="Question text. Personal records/images and app-navigation requests are intentionally out of scope.")
    parser.add_argument("--mode", choices=["bm25", "dense", "hybrid"], default="bm25")
    parser.add_argument("--model", choices=["bge_small_en", "multilingual_minilm"], default="bge_small_en")
    parser.add_argument("--top-k", type=int, default=8)
    parser.add_argument("--draft-mode", action="store_true", help="Development only: permits currentness-review sources, excludes NIDDK's clinical-review-required source, and watermarks any answer.")
    parser.add_argument("--dry-run", action="store_true", help="Retrieve/filter evidence and show source metadata; never calls the LLM.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable output.")
    parser.add_argument("--save-json", type=Path, help="Explicitly save this output to a JSON file. No query/answer is saved by default.")
    args = parser.parse_args()
    if args.top_k < 1 or args.top_k > 30:
        parser.error("--top-k must be between 1 and 30")
    if args.mode in {"dense", "hybrid"} and not args.model:
        parser.error("dense/hybrid modes require --model")
    try:
        chunks, corpus_meta = load_phase1_corpus(require_audit_pass=True)
        source_register = load_source_review_register()
        policy = load_policy()
        approval = load_source_approval()
        retriever = RetrievalEngine(chunks, model_key=args.model if args.mode in {"dense", "hybrid"} else None)
        service = AnswerService(
            chunks=chunks, corpus_meta=corpus_meta, source_register=source_register,
            approval=approval, policy=policy, retriever=retriever,
        )
        result = service.answer(
            args.question, mode=args.mode, model_key=args.model, top_k=args.top_k,
            draft_mode=args.draft_mode, dry_run=args.dry_run,
        )
    except Exception as exc:
        print(f"PHASE 3 ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    payload = {
        "schema_version": "1.0",
        "question": args.question,
        "retrieval_mode": args.mode,
        "model_key": args.model if args.mode in {"dense", "hybrid"} else None,
        "corpus_fingerprint": corpus_meta["corpus_fingerprint"],
        **result,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.json:
        print(text)
    else:
        print(f"Status: {payload['status']}")
        print(f"Retrieval: {args.mode}" + (f" / {args.model}" if args.mode in {"dense", "hybrid"} else ""))
        print("-" * 84)
        print(payload.get("answer_markdown", ""))
        if payload.get("warnings"):
            print("\nWARNINGS:")
            for warning in payload["warnings"]:
                print(f"- {warning}")
        if payload.get("sources"):
            print("\nSOURCES:")
            for source in payload["sources"]:
                print(f"[{source['evidence_id']}] {source['publisher']} — {source['title']}")
                print(f"    Page date: {source['page_date']} | Review: {source['review_status']}")
                print(f"    {source['url']}")
        if args.dry_run and payload.get("evidence"):
            print("\nSELECTED EVIDENCE:")
            for item in payload["evidence"]:
                print(f"[{item['evidence_id']}] {item['chunk_id']} | {item['publisher']} | {item['source_review_status']}")
                print(item['text'][:500].replace("\n", " "))
        if payload.get("prompt_preview"):
            print("\nPROMPT PREVIEW: included in JSON output only.")
    if args.save_json:
        target = args.save_json if args.save_json.is_absolute() else (Path.cwd() / args.save_json)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        print(f"\nSaved explicitly to: {target}")
    return 0 if payload["status"] in {"answered", "draft_answer", "dry_run", "source_approval_pending", "insufficient_evidence", "private_context", "clinical_decision", "application_help", "needs_clinician", "unsupported_language", "provider_not_configured"} else 1


if __name__ == "__main__":
    raise SystemExit(main())

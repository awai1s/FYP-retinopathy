from __future__ import annotations

import argparse
import sys
from pathlib import Path


def check(root: Path) -> int:
    root = root.resolve()
    sys.path.insert(0, str(root))
    from rag_phase2.eyecare_rag.bm25 import BM25Index
    from rag_phase2.eyecare_rag.corpus import (
        load_phase1_corpus,
        load_source_review_register,
    )
    from rag_phase3.eyecare_rag_gen.settings import load_policy, load_source_approval
    from rag_phase3.eyecare_rag_gen.source_policy import select_allowed_sources

    chunks, corpus_meta = load_phase1_corpus(require_audit_pass=True)
    register = load_source_review_register()
    approval = load_source_approval()
    policy = load_policy()
    # Instantiate the exact lightweight retriever used by the integrated runtime.
    index = BM25Index(chunks)
    # Check the approval decision without constructing a provider client or making
    # an LLM/network request.
    allowed, message = select_allowed_sources(
        source_register=register,
        approval=approval,
        fingerprint=corpus_meta["corpus_fingerprint"],
        draft_mode=False,
    )

    print("PHASE 3 MEDICAL INTEGRATION READINESS")
    print(f"Phase 1 audit: {corpus_meta.get('phase1_audit_status')}")
    print(f"Medical corpus: {len(chunks)} chunks across {len(corpus_meta.get('sources', []))} sources")
    print(f"Source review register: {len(register)} sources")
    print(f"BM25 index: {len(index.chunks)} chunks loaded")
    print(f"Policy: loaded ({policy.get('policy_version', 'version not recorded')})")
    print(f"Qualified clinical source approval: {'COMPLETE' if approval.get('review_complete') else 'PENDING'}")
    print(f"Strict patient-facing source selection: {'ALLOWED' if allowed else 'BLOCKED'}")
    if not allowed:
        print("Expected safety state: no patient-facing medical generation and no provider call.")
        print(f"Gate detail: {message}")
    else:
        print("Clinical gate is complete. This check still made no provider call.")
    print("No patient records, images, database, API key, or LLM were accessed.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate Phase 1/2/3 medical RAG inputs without making an LLM/provider call."
    )
    parser.add_argument("--repo-root", default=str(Path(__file__).resolve().parents[2]))
    args = parser.parse_args()
    try:
        return check(Path(args.repo_root))
    except Exception as exc:
        print(f"PHASE 3 MEDICAL READINESS: FAIL ({type(exc).__name__}: {exc})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

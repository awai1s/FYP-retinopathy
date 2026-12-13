from __future__ import annotations
import importlib.util
import json
from rag_phase3.eyecare_rag_gen.settings import load_settings, load_source_approval
from rag_phase3.eyecare_rag_gen.provider import chat_completions_endpoint, ProviderError
from rag_phase2.eyecare_rag.corpus import load_phase1_corpus, load_source_review_register


def main() -> int:
    print("EyeCare AI RAG Phase 3 setup check")
    print("=" * 40)
    try:
        chunks, meta = load_phase1_corpus(require_audit_pass=True)
        print(f"Phase 1 corpus: PASS ({meta['documents']} docs, {len(chunks)} chunks)")
        print(f"Fingerprint: {meta['corpus_fingerprint']}")
    except Exception as exc:
        print(f"Phase 1 corpus: FAIL ({type(exc).__name__}: {exc})")
        return 2
    register = load_source_review_register()
    print("Source review statuses:")
    for sid, row in register.items():
        print(f"  - {sid}: {row.get('status')} (page date: {row.get('page_date_observed')})")
    approval = load_source_approval()
    print(f"Clinical approval file: review_complete={approval.get('review_complete', False)}, approved_sources={len(approval.get('approved_source_ids', []))}")
    settings = load_settings()
    print("Provider configuration:")
    for key, env_name in (("base_url", "RAG_LLM_BASE_URL"), ("model", "RAG_LLM_MODEL"), ("api_key", "RAG_LLM_API_KEY")):
        print(f"  - {env_name}: {'SET' if settings.get(key) else 'NOT SET'}")
    try:
        if settings.get("base_url"):
            print(f"  - POST endpoint: {chat_completions_endpoint(settings['base_url'])}")
        else:
            print("  - POST endpoint: NOT CONFIGURED")
    except ProviderError as exc:
        print(f"  - POST endpoint: INVALID ({exc})")
    print(f"  - Response format: {settings.get('response_format_mode', 'not selected')}")
    print(f"  - Reasoning effort: {settings.get('reasoning_effort') or 'provider default'}")
    print("  - Secrets are never printed.")
    print("Draft mode can be exercised after configuration; strict patient-facing mode remains blocked until qualified clinical approval is recorded.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

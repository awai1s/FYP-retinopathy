from __future__ import annotations
import json
from rag_phase2.eyecare_rag.corpus import load_phase1_corpus, PHASE1_ARTIFACTS


def main() -> int:
    chunks, meta = load_phase1_corpus(require_audit_pass=True)
    print("PHASE 1 INPUT VALIDATION: PASS")
    print(f"Documents: {meta['documents']}")
    print(f"Chunks: {meta['chunks']}")
    print(f"Approved sources: {', '.join(meta['sources'])}")
    print(f"Languages present: {', '.join(meta['languages'])}")
    print(f"Phase 1 audit status: {meta['phase1_audit_status']}")
    print(f"Phase 2 corpus fingerprint: {meta['corpus_fingerprint']}")
    output = {
        "schema_version": "1.0",
        "validation": "PASS",
        **meta,
    }
    (PHASE1_ARTIFACTS.parent.parent / "rag_phase2" / "artifacts" / "phase1_input_validation.json").write_text(
        json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

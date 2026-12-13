from __future__ import annotations
import argparse
import json
from rag_phase2.eyecare_rag.corpus import load_phase1_corpus, PHASE2_ARTIFACTS
from rag_phase2.eyecare_rag.dense import build_dense_index, model_keys


def main() -> int:
    parser = argparse.ArgumentParser(description="Build local dense embedding indexes from the audited Phase 1 corpus.")
    parser.add_argument("--model", choices=["all", *model_keys()], default="all")
    parser.add_argument("--batch-size", type=int, default=16)
    args = parser.parse_args()
    if args.batch_size < 1 or args.batch_size > 128:
        parser.error("--batch-size must be between 1 and 128")

    chunks, meta = load_phase1_corpus(require_audit_pass=True)
    PHASE2_ARTIFACTS.mkdir(parents=True, exist_ok=True)
    (PHASE2_ARTIFACTS / "corpus_snapshot.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    selected = model_keys() if args.model == "all" else [args.model]
    manifests = []
    for key in selected:
        manifest = build_dense_index(chunks, meta, key, batch_size=args.batch_size)
        manifests.append(manifest)
        print(f"[OK] {key}: {manifest['chunks']} chunks x {manifest['dimension']} dimensions")

    summary = {
        "schema_version": "1.0",
        "corpus_fingerprint": meta["corpus_fingerprint"],
        "indexes_built": manifests,
        "status": "PASS",
    }
    (PHASE2_ARTIFACTS / "index_build_report.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"\nIndex build complete: {len(manifests)} dense index(es).")
    print(f"Artifacts: {PHASE2_ARTIFACTS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

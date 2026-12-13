from __future__ import annotations
import json
from pathlib import Path
import numpy as np
from rag_phase2.eyecare_rag.corpus import load_phase1_corpus, PHASE2_ARTIFACTS
from rag_phase2.eyecare_rag.dense import model_keys, index_path


def main() -> int:
    chunks, meta = load_phase1_corpus(require_audit_pass=True)
    issues: list[str] = []
    checked_indexes = []
    for key in model_keys():
        path = index_path(key)
        manifest_path = PHASE2_ARTIFACTS / f"dense_{key}_manifest.json"
        if not path.exists() and not manifest_path.exists():
            continue
        if not path.exists() or not manifest_path.exists():
            issues.append(f"Incomplete index files for model '{key}'. Rebuild the index.")
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            with np.load(path, allow_pickle=False) as data:
                vectors = data["embeddings"]
                ids = [str(value) for value in data["chunk_ids"].tolist()]
                fingerprint = str(data["corpus_fingerprint"].item())
                stored_model_key = str(data["model_key"].item())
                stored_model_name = str(data["model_name"].item())
            if fingerprint != meta["corpus_fingerprint"]:
                issues.append(f"Stale corpus fingerprint for model '{key}'.")
            if manifest.get("corpus_fingerprint") != meta["corpus_fingerprint"]:
                issues.append(f"Manifest corpus fingerprint mismatch for model '{key}'.")
            if manifest.get("index_file") != path.name:
                issues.append(f"Manifest index filename mismatch for model '{key}'.")
            if manifest.get("normalized") is not True:
                issues.append(f"Manifest does not confirm normalized vectors for model '{key}'.")
            expected_ids = {str(row["chunk_id"]) for row in chunks}
            if len(ids) != len(chunks) or vectors.ndim == 0 or vectors.shape[0] != len(chunks):
                issues.append(f"Chunk count mismatch in index for model '{key}'.")
            if int(manifest.get("chunks", -1)) != len(chunks):
                issues.append(f"Manifest chunk count mismatch for model '{key}'.")
            if set(ids) != expected_ids:
                issues.append(f"Chunk ID set mismatch in index for model '{key}'.")
            if stored_model_key != key or manifest.get("model_key") != key:
                issues.append(f"Model key mismatch in index for model '{key}'.")
            if stored_model_name != manifest.get("model_name"):
                issues.append(f"Model name mismatch in index for model '{key}'.")
            if vectors.ndim != 2 or vectors.shape[1] != int(manifest.get("dimension", -1)):
                issues.append(f"Vector dimension mismatch in index for model '{key}'.")
            if not np.all(np.isfinite(vectors)):
                issues.append(f"Non-finite vector values in index for model '{key}'.")
            if vectors.ndim == 2 and vectors.shape[0] > 0:
                norms = np.linalg.norm(vectors, axis=1)
                if not np.allclose(norms, 1.0, atol=1e-3):
                    issues.append(f"Vectors are not L2-normalized in index for model '{key}'.")
            if len(set(ids)) != len(ids):
                issues.append(f"Duplicate chunk IDs in index for model '{key}'.")
            checked_indexes.append(key)
        except Exception as exc:
            issues.append(f"Could not inspect '{key}' index: {exc}")

    if not checked_indexes:
        issues.append("No dense indexes were found. Run build_index.py before the Phase 2 audit.")

    report = {
        "schema_version": "1.0",
        "status": "PASS" if not issues else "FAIL",
        "corpus_fingerprint": meta["corpus_fingerprint"],
        "phase1_chunks": len(chunks),
        "dense_indexes_checked": checked_indexes,
        "issues": issues,
    }
    PHASE2_ARTIFACTS.mkdir(parents=True, exist_ok=True)
    (PHASE2_ARTIFACTS / "phase2_audit_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())

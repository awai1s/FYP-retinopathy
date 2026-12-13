from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT_DEFAULT = PACKAGE_ROOT.parent

IMPORT_ANCHOR = "from rag_service import build_patient_context, detect_language, generate_rag_answer, transcribe_audio\n"
NEW_SERVICE_IMPORT = "from rag_service import build_patient_context, detect_language, transcribe_audio\n"
OLD_ACCESS_IMPORT = """from access_control import (
    list_authorized_patient_ids,
    record_clinical_access,
    require_patient_access,
    require_verified_provider,
)
"""
NEW_ACCESS_IMPORT = """from access_control import (
    list_authorized_patient_ids,
    provider_verification_status,
    record_clinical_access,
    require_patient_access,
    require_verified_provider,
)
"""

OLD_MESSAGE_BLOCK = '''    patient_context = None
    patient_id = session.get("patientId")
    if patient_id:
        # Recheck authorization on every message. Relationships can change after
        # a session was created.
        validated_patient, _ = _validate_context_patient(
            db,
            current_user,
            str(patient_id),
        )
        if validated_patient:
            decision = require_patient_access(
                current_user=current_user,
                patient_id=validated_patient,
                scope="ai.patient_context.read",
                db=db,
            )
            patient_context = build_patient_context(db, validated_patient)
            if str(current_user.get("role") or "Patient") != "Patient":
                record_clinical_access(
                    current_user=current_user,
                    patient_id=validated_patient,
                    action="VIEW_AI_PATIENT_CONTEXT",
                    resource_type="ai_patient_context",
                    resource_id=session_id,
                    access_channel=decision.access_channel,
                    scope=decision.scope,
                    reason=decision.reason,
                    db=db,
                )

    result = generate_rag_answer(
        question=content,
        requested_language=language,
        patient_context=patient_context,
        conversation_history=history,
    )
'''

NEW_MESSAGE_BLOCK = '''    def load_authorized_patient_context():
        patient_id = session.get("patientId")
        if not patient_id:
            return None
        # Recheck authorization only when a private-record question is routed.
        # Public medical RAG and application help do not read patient data.
        validated_patient, _ = _validate_context_patient(
            db,
            current_user,
            str(patient_id),
        )
        if not validated_patient:
            return None
        decision = require_patient_access(
            current_user=current_user,
            patient_id=validated_patient,
            scope="ai.patient_context.read",
            db=db,
        )
        context = build_patient_context(db, validated_patient)
        if str(current_user.get("role") or "Patient") != "Patient":
            record_clinical_access(
                current_user=current_user,
                patient_id=validated_patient,
                action="VIEW_AI_PATIENT_CONTEXT",
                resource_type="ai_patient_context",
                resource_id=session_id,
                access_channel=decision.access_channel,
                scope=decision.scope,
                reason=decision.reason,
                db=db,
            )
        return context

    role = str(current_user.get("role") or "Patient")
    account_status = str(
        current_user.get("accountStatus")
        or current_user.get("account_status")
        or "active"
    ).strip().casefold()
    account_active = account_status in {"", "active", "verified", "approved"}
    provider_verified = (
        provider_verification_status(current_user, db) == "verified"
        if role in {"Doctor", "Hospital"}
        else False
    )

    result = route_assistant_message(
        question=content,
        requested_language=language,
        role=role,
        provider_verified=provider_verified,
        account_active=account_active,
        patient_context_loader=load_authorized_patient_context if session.get("patientId") else None,
        conversation_history=history,
    )
'''


def normalized_sha256(path: Path) -> tuple[str, int]:
    text = path.read_text(encoding="utf-8", errors="replace")
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").rstrip("\n")
    return hashlib.sha256(text.encode("utf-8")).hexdigest(), len(text.splitlines())


def run_module(root: Path, module: str) -> None:
    subprocess.run([sys.executable, "-m", module], cwd=root, check=True)


def apply(root: Path, *, run_checks: bool = True) -> Path:
    root = root.resolve()
    router = root / "backend" / "routers" / "ai_assistant.py"
    manifest_path = root / "rag_phase4" / "data" / "source_manifest.json"
    release_source = PACKAGE_ROOT / "config" / "app_help_release.json"
    module_source = PACKAGE_ROOT / "backend" / "rag_assistant_integration.py"
    module_target = root / "backend" / "rag_assistant_integration.py"
    required = [
        router,
        manifest_path,
        root / "rag_phase1" / "artifacts" / "chunks.jsonl",
        root / "rag_phase2" / "eyecare_rag" / "bm25.py",
        root / "rag_phase3" / "eyecare_rag_gen" / "service.py",
        root / "rag_phase4" / "scripts" / "query.py",
        module_source,
        release_source,
    ]
    missing = [str(p) for p in required if not p.is_file()]
    if missing:
        raise RuntimeError("Missing prerequisite file(s):\n" + "\n".join(missing))

    # Verify the captured Phase 4 snapshot before editing anything.
    sys.path.insert(0, str(root))
    from rag_phase4.scripts.validate_sources import validate

    pre_rows = validate(root)
    pre_bad = [row for row in pre_rows if row[1] != "MATCH"]
    if pre_bad:
        raise RuntimeError(
            f"Pre-install source verification failed for {len(pre_bad)} file(s). "
            "Reconcile Phase 4 sources before applying integration."
        )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    source_entry = next((s for s in manifest.get("sources", []) if s.get("source_id") == "assistant_router"), None)
    if not source_entry:
        raise RuntimeError("Phase 4 source manifest has no assistant_router entry.")
    current_digest, _current_lines = normalized_sha256(router)
    if current_digest != source_entry.get("sha256_normalized"):
        raise RuntimeError(
            "backend/routers/ai_assistant.py is not the reviewed baseline expected by this installer. "
            "No files were changed."
        )

    original = router.read_text(encoding="utf-8")
    if "from rag_assistant_integration import route_assistant_message" in original and "result = route_assistant_message(" in original:
        print("Integration already appears to be installed. No router changes made.")
        return root / "rag_integration" / "backups"

    if original.count(IMPORT_ANCHOR) != 1:
        raise RuntimeError("Could not find exactly one assistant service import anchor. No files were changed.")
    if original.count(OLD_ACCESS_IMPORT) != 1:
        raise RuntimeError("Could not find exactly one access-control import block. No files were changed.")
    if original.count(OLD_MESSAGE_BLOCK) != 1:
        raise RuntimeError("Could not find exactly one original message-processing block. No files were changed.")

    release_target = root / "rag_phase4" / "config" / "app_help_release.json"
    package_release = json.loads(release_source.read_text(encoding="utf-8"))
    meta = json.loads((root / "rag_phase4" / "artifacts" / "corpus_meta.json").read_text(encoding="utf-8"))
    if package_release.get("approved_corpus_fingerprint") != meta.get("corpus_fingerprint"):
        raise RuntimeError("The app-owner release record does not match this Phase 4 corpus. No files were changed.")
    if release_target.exists():
        existing_release = json.loads(release_target.read_text(encoding="utf-8"))
        if existing_release != package_release:
            raise RuntimeError(
                "An app_help_release.json already exists with different review data. "
                "Review it manually; installer will not overwrite it."
            )

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = root / "rag_integration" / "backups" / timestamp
    backup_dir.mkdir(parents=True, exist_ok=False)
    shutil.copy2(router, backup_dir / "ai_assistant.py.before")
    shutil.copy2(manifest_path, backup_dir / "source_manifest.json.before")
    for name in ("app_help_corpus.jsonl", "corpus_meta.json", "source_validation.json"):
        source = root / "rag_phase4" / "artifacts" / name
        if source.exists():
            shutil.copy2(source, backup_dir / (name + ".before"))
    if release_target.exists():
        shutil.copy2(release_target, backup_dir / "app_help_release.json.before")
    if module_target.exists():
        shutil.copy2(module_target, backup_dir / "rag_assistant_integration.py.before")
    (backup_dir / "INSTALL_INFO.json").write_text(
        json.dumps({"created_at": timestamp, "project_root": str(root)}, indent=2), encoding="utf-8"
    )

    try:
        patched = original.replace(IMPORT_ANCHOR, NEW_SERVICE_IMPORT + "from rag_assistant_integration import route_assistant_message\n", 1)
        patched = patched.replace(OLD_ACCESS_IMPORT, NEW_ACCESS_IMPORT, 1)
        patched = patched.replace(OLD_MESSAGE_BLOCK, NEW_MESSAGE_BLOCK, 1)
        # Keep frontend's current API shape, while returning traceable route metadata.
        patched = patched.replace(
            '        "sources": list(doc.get("sources") or []),\n        "createdAt":',
            '        "sources": list(doc.get("sources") or []),\n        "status": doc.get("ragStatus"),\n        "route": doc.get("ragRoute"),\n        "citations": list(doc.get("ragCitations") or []),\n        "createdAt":',
            1,
        )
        patched = patched.replace(
            '        "sources": result["sources"],\n        "createdAt": datetime.utcnow(),',
            '        "sources": result["sources"],\n        "ragStatus": result.get("status"),\n        "ragRoute": result.get("route"),\n        "ragCitations": result.get("citations", []),\n        "createdAt": datetime.utcnow(),',
            1,
        )
        patched = patched.replace(
            '        "mode": result["mode"],\n        "userMessage": _serialize_message(user_doc),',
            '        "mode": result["mode"],\n        "status": result.get("status"),\n        "route": result.get("route"),\n        "userMessage": _serialize_message(user_doc),',
            1,
        )
        if "from rag_assistant_integration import route_assistant_message" not in patched or "result = route_assistant_message(" not in patched:
            raise RuntimeError("The assistant router patch did not produce the expected integration call.")
        if '"ragStatus": result.get("status")' not in patched or '"status": doc.get("ragStatus")' not in patched:
            raise RuntimeError("The assistant message status metadata patch was incomplete.")
        router.write_text(patched, encoding="utf-8", newline="\n")
        shutil.copy2(module_source, module_target)
        if not release_target.exists():
            shutil.copy2(release_source, release_target)

        # Update only this router's full SHA-256 record to reflect the installed
        # integration. All other 73 source records remain untouched.
        new_digest, new_lines = normalized_sha256(router)
        for item in manifest["sources"]:
            if item.get("source_id") == "assistant_router":
                item["sha256_normalized"] = new_digest
                item["line_count"] = new_lines
                item["snapshot"] = "local_post_phase3_phase4_integration"
                item["snapshot_date"] = datetime.now().date().isoformat()
                item["verification_basis"] = "installed_local_full_sha256"
                item["verification_note"] = "Updated by the reversible Phase 3+4 integration installer after exact baseline verification."
                break
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        post_rows = validate(root)
        post_bad = [row for row in post_rows if row[1] != "MATCH"]
        if post_bad:
            raise RuntimeError(f"Post-install source verification found {len(post_bad)} non-matching file(s).")

        from rag_phase4.scripts.build_corpus import build
        from rag_phase4.scripts.audit_corpus import audit

        if build(root) != 0:
            raise RuntimeError("Phase 4 corpus rebuild failed after integration.")
        if audit() != 0:
            raise RuntimeError("Phase 4 corpus audit failed after integration.")

        if run_checks:
            result = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", str(root / "rag_integration" / "tests"), "-v"],
                cwd=root,
            )
            if result.returncode != 0:
                raise RuntimeError("Phase 3+4 integration tests failed.")
            result = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", str(root / "rag_phase4" / "tests"), "-v"],
                cwd=root,
            )
            if result.returncode != 0:
                raise RuntimeError("Phase 4 automated tests failed after integration.")
            result = subprocess.run([sys.executable, "-m", "rag_phase4.scripts.evaluate"], cwd=root)
            if result.returncode != 0:
                raise RuntimeError("Phase 4 evaluation failed after integration.")

        print("\nPHASE 3 + PHASE 4 INTEGRATION PATCH: INSTALLED")
        print(f"Backup: {backup_dir}")
        print(f"Updated assistant_router SHA-256: {new_digest}")
        print("No frontend, database schema, or existing voice/session API was replaced.")
        print("Medical answers remain strict-mode gated by rag_phase3/config/source_approval.json.")
        return backup_dir
    except Exception:
        # Restore files modified by this installer so the app is not left half-patched.
        shutil.copy2(backup_dir / "ai_assistant.py.before", router)
        shutil.copy2(backup_dir / "source_manifest.json.before", manifest_path)
        for name in ("app_help_corpus.jsonl", "corpus_meta.json", "source_validation.json"):
            backup = backup_dir / (name + ".before")
            target = root / "rag_phase4" / "artifacts" / name
            if backup.exists():
                shutil.copy2(backup, target)
        release_backup = backup_dir / "app_help_release.json.before"
        if release_backup.exists():
            shutil.copy2(release_backup, release_target)
        elif release_target.exists():
            release_target.unlink()
        module_backup = backup_dir / "rag_assistant_integration.py.before"
        if module_backup.exists():
            shutil.copy2(module_backup, module_target)
        elif module_target.exists():
            module_target.unlink()
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description="Install the reversible EyeCare AI Phase 3+4 RAG integration.")
    parser.add_argument("--repo-root", default=str(PROJECT_ROOT_DEFAULT), help="EyeCare AI project root")
    parser.add_argument("--skip-checks", action="store_true", help="Skip Phase 4 unit/evaluation checks (not recommended)")
    args = parser.parse_args()
    try:
        apply(Path(args.repo_root), run_checks=not args.skip_checks)
    except Exception as exc:
        print(f"INTEGRATION NOT INSTALLED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

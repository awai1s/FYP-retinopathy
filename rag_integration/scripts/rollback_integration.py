from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def rollback(root: Path, backup_dir: Path) -> None:
    root = root.resolve()
    backup_dir = backup_dir.resolve()
    router = root / "backend" / "routers" / "ai_assistant.py"
    manifest = root / "rag_phase4" / "data" / "source_manifest.json"
    if not (backup_dir / "ai_assistant.py.before").is_file():
        raise RuntimeError("Backup folder is missing ai_assistant.py.before; refusing rollback.")
    shutil.copy2(backup_dir / "ai_assistant.py.before", router)
    shutil.copy2(backup_dir / "source_manifest.json.before", manifest)
    for name in ("app_help_corpus.jsonl", "corpus_meta.json", "source_validation.json"):
        backup = backup_dir / (name + ".before")
        target = root / "rag_phase4" / "artifacts" / name
        if backup.is_file():
            shutil.copy2(backup, target)
    release = root / "rag_phase4" / "config" / "app_help_release.json"
    release_backup = backup_dir / "app_help_release.json.before"
    if release_backup.is_file():
        shutil.copy2(release_backup, release)
    elif release.exists():
        release.unlink()
    module = root / "backend" / "rag_assistant_integration.py"
    module_backup = backup_dir / "rag_assistant_integration.py.before"
    if module_backup.is_file():
        shutil.copy2(module_backup, module)
    elif module.exists():
        module.unlink()
    print("Phase 3 + Phase 4 integration rollback completed.")
    print("Restored only the files recorded in this installation backup.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Restore the pre-integration assistant router and Phase 4 source manifest.")
    parser.add_argument("--repo-root", default=str(Path(__file__).resolve().parents[2]))
    parser.add_argument("--backup-dir", required=True, help="Exact backup directory created by apply_integration.py")
    args = parser.parse_args()
    try:
        rollback(Path(args.repo_root), Path(args.backup_dir))
    except Exception as exc:
        print(f"ROLLBACK FAILED: {type(exc).__name__}: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

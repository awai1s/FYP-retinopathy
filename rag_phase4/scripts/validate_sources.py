from __future__ import annotations
import argparse
from pathlib import Path
try:
    from .common import DATA, load_json, normalized_source_text, sha256_text
except ImportError:
    from common import DATA, load_json, normalized_source_text, sha256_text

def validate(repo_root: Path):
    manifest=load_json(DATA/"source_manifest.json")
    rows=[]
    for item in manifest["sources"]:
        p=repo_root/item["path"]
        if not p.is_file():
            rows.append((item["source_id"],"MISSING",item["path"],"source file not found",False)); continue
        text=normalized_source_text(p); digest=sha256_text(text); lines=len(text.splitlines())
        if lines != item["line_count"]:
            rows.append((item["source_id"],"DRIFT",item["path"],f"line count differs: expected {item['line_count']}, found {lines}",False)); continue
        if digest == item["sha256_normalized"]:
            rows.append((item["source_id"],"MATCH",item["path"],f"{lines} lines; full SHA256 {digest[:12]}",True)); continue
        prefix=item.get("observed_local_sha256_prefix")
        if prefix and digest.startswith(prefix):
            rows.append((item["source_id"],"MATCH_PREFIX",item["path"],f"{lines} lines; observed 12-hex prefix {prefix} (partial check only)",True)); continue
        rows.append((item["source_id"],"DRIFT",item["path"],f"expected digest {item['sha256_normalized'][:12]}, found {digest[:12]}; full hash not reconciled",False))
    return rows

def main():
    ap=argparse.ArgumentParser(description="Validate Phase 4's captured sources. Partial hash matches are never treated as full verification.")
    ap.add_argument('--repo-root',default='.')
    args=ap.parse_args(); root=Path(args.repo_root).resolve(); rows=validate(root)
    counts={k:sum(r[1]==k for r in rows) for k in ['MATCH','MATCH_PREFIX','DRIFT','MISSING']}
    ok=counts['DRIFT']==0 and counts['MISSING']==0
    status=('PASS (FULL SHA-256 MATCH)' if counts['MATCH_PREFIX']==0 else 'PASS (FULL + PARTIAL RECONCILIATION)') if ok else 'REVIEW REQUIRED'
    print(f"PHASE 4 SOURCE VALIDATION: {status}")
    for sid,state,path,detail,_ in rows: print(f"[{state:12}] {sid:34} {path} — {detail}")
    print(f"\nFull SHA-256 matches: {counts['MATCH']}/{len(rows)}")
    print(f"Observed 12-hex prefix matches: {counts['MATCH_PREFIX']}/{len(rows)}")
    print(f"Unreconciled drift: {counts['DRIFT']} | Missing: {counts['MISSING']}")
    if counts['MATCH_PREFIX']:
        print("WARNING: prefix matches are partial 48-bit checks; app-help release remains draft-only.")
    print("A hash match verifies file identity only. It does not approve the help text or unlock live integration.")
    return 0 if ok else 2
if __name__=='__main__': raise SystemExit(main())

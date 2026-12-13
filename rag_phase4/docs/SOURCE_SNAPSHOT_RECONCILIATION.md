# Source snapshot reconciliation — Phase 4.2

Reference snapshot: `digest(20261211-035119).txt` (2026-12-11) plus
`rag_phase4_source_reconciliation.zip` (27 current source files supplied by user).

The previous validation run reported 47 full matches, 11 prefix-only matches,
16 drift entries and zero missing files. The user then supplied the 27 affected
source files plus a `source_hashes.json` containing raw SHA-256 values.

Reconciliation procedure:
1. Validate each raw code file hash against the archive's `source_hashes.json`.
2. Normalize text using UTF-8 decoding, CRLF/CR-to-LF conversion, UTF-8 BOM
   removal and trailing-newline trimming.
3. Compute a full SHA-256 and normalized line count for each of the 27 files.
4. Confirm the computed 12-hex prefixes and line counts match the user's prior
   PowerShell report for all 27 affected files.
5. Retain the full normalized SHA-256 values from the uploaded digest for the
   other 47 manifest files.
6. Reconstruct a 74-file staging repository and run the package validator.

Result on the reconstructed snapshot: **74 full matches, 0 prefix-only matches,
0 drift, 0 missing**. All source manifest hashes are 64 lowercase hex characters.

This proves the package manifest is consistent with the user's supplied source
snapshot. It does not mean the assistant has direct access to `F:\Fyp retinopathy`
or guarantee that the user's repository has not changed after the source archive
was generated. The user must run `validate_sources --repo-root "."` after
installing this package.

A source hash is a file-identity check only. It does not semantically approve
application-help text. `app_owner_review` remains pending and `live_release_status`
remains blocked until the application owner reviews content and citations.

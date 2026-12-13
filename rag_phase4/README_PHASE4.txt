EYECARE AI — RAG PHASE 4.2
ROLE-AWARE APPLICATION HELP KNOWLEDGE LAYER
============================================================

PURPOSE
-------
Phase 4 adds a separate application-help knowledge layer for the actual Patient,
Doctor, Hospital and SuperAdmin workspaces. This version reconciles the project
source snapshot using the December 11 digest and the 27-file source-reconciliation
archive, then refreshes the relevant help passages for analytics, Health History,
Vision & Lens Vault, privacy/QR sharing, Doctor consultations and medication
reconciliation, Hospital equipment and affiliation/privilege management, and
SuperAdmin governance.

IMPORTANT: this is an OFFLINE WORKBENCH, not a live backend integration patch.
It does not modify backend/, frontend/, MongoDB, GridFS, .env files or the current
AI Assistant endpoints. It does not call Groq or any other LLM provider.

WHAT IS INCLUDED
----------------
- 37 curated English application-help entries with source-file citations.
- Role-aware BM25 retrieval; role filtering happens before retrieval.
- Doctor/Hospital provider verification + active-account gating.
- Private-record guard -> `private_context_required` (future Phase 5).
- Medical/symptom/dose guard -> `medical_rag` (Phase 3 handoff contract).
- SuperAdmin guard -> `assistant_not_available` because current AppShell hides it.
- Unknown/out-of-scope abstention and fail-closed corpus-integrity checks.
- Captured static inventory: 78 Expo routes and 157 FastAPI route decorators (0 unmapped APIRouter decorators); discovery is not runtime API testing.
- 59-query authored evaluation set and automated unit tests.
- 74-source manifest with complete normalized SHA-256 hashes; 74/74 matched, 0 prefix-only, 0 drift and 0 missing in the reconstructed uploaded snapshot.

SOURCE RECONCILIATION
---------------------
The user supplied a 27-file source-reconciliation ZIP containing the 11 files
that had previously been checked only by 12-hex prefixes and the 16 files marked
as drift. The raw hashes in its source_hashes.json match the archived file bytes.
Full normalized SHA-256 hashes and line counts were recomputed from the file
contents. Those values match the full local hash prefixes and line counts shown
in the user's previous PowerShell validation output. The remaining 47 manifest
files match their full normalized hashes in the 2026-12-11 uploaded project digest.

The reconstructed snapshot reports 74/74 full SHA-256 matches, 0 prefix-only
matches, 0 drift and 0 missing sources. This is verification of the supplied
snapshot inputs, not direct access to the user's F: drive. Rerun validation after
installing the ZIP to confirm the working repository has not changed since the
reconciliation archive was created.

Even with all hashes matching, `app_owner_review_pending` and live release remain
blocked until the application owner reviews every help answer and citation. A hash
match verifies file identity, not semantic correctness or permission to release.

INSTALLATION
------------
1. Extract this ZIP into `F:\Fyp retinopathy\`.
2. Merge/replace ONLY the `rag_phase4` folder. Do not replace backend, frontend,
   rag_phase1, rag_phase2 or rag_phase3.
3. Open PowerShell at the project root and activate the existing Phase 2 Python
   environment:

   cd "F:\Fyp retinopathy"
   & ".\rag_phase2\.venv\Scripts\Activate.ps1"

No new pip or npm packages are required. Phase 4 uses the Python standard library.

VALIDATION COMMANDS (RUN IN THIS ORDER)
---------------------------------------
   python -m rag_phase4.scripts.validate_sources --repo-root "."
   python -m rag_phase4.scripts.build_corpus --repo-root "."
   python -m rag_phase4.scripts.audit_corpus
   python -m unittest discover -s rag_phase4.tests -v
   python -m rag_phase4.scripts.evaluate
   python -m rag_phase4.scripts.discover_repo --repo-root "."

Stop if source validation reports DRIFT or MISSING. Do not build or query against
a mismatched source snapshot. The audit verifies corpus fingerprint, document
count, source-reference hashes, role scopes, line bounds, privacy and release gates.

SAMPLE QUERIES
--------------
Patient:
   python -m rag_phase4.scripts.query --role Patient --question "How do I add an updated glasses prescription and attach its original file?" --json
   python -m rag_phase4.scripts.query --role Patient --question "What happens if I turn off QR sharing consent?" --json
   python -m rag_phase4.scripts.query --role Patient --question "What was my latest screening result?" --json

Verified + active Doctor (flags are ONLY offline test inputs):
   python -m rag_phase4.scripts.query --role Doctor --provider-verified --account-active --question "How do I add an addendum to a completed consultation?" --json

Verified + active Hospital:
   python -m rag_phase4.scripts.query --role Hospital --provider-verified --account-active --question "Can I reactivate equipment after it is retired?" --json

SuperAdmin (must remain unavailable to Assistant):
   python -m rag_phase4.scripts.query --role SuperAdmin --question "Where can I approve a provider?" --json

EXPECTED ROUTER STATUSES
------------------------
- `draft_app_help`: curated app-help answer, still awaiting app-owner review.
- `private_context_required`: personal record question; Phase 5 path only.
- `medical_rag`: medical question; hand off to guarded Phase 3.
- `access_restricted`: feature belongs to another role or provider state.
- `assistant_not_available`: SuperAdmin Assistant is hidden in the current AppShell.
- `insufficient_evidence`: no reliable matching app-help entry; do not guess.
- `source_review_pending` / `corpus_integrity_failed`: source/corpus checks fail
  closed; no app-help answer is released.

ROLE AND SECURITY RULES
-----------------------
- Live role, provider verification and account status must come from the
  authenticated backend session. CLI flags are only local evaluation inputs.
- A Doctor bookmark or search result is not clinical authorization. Protected
  patient access requires Phase 10A/10D authorization and an accepted connection.
- Hospital access also depends on Hospital affiliation/privilege controls.
- Phase 4 never reads private patient records and never executes mutations or
  navigation actions. It only explains how the application works.
- SuperAdmin entries remain internal-only and are never returned by the query API.
- English only. This package does not invent Urdu translations from English text.

NEXT INTEGRATION STEP
---------------------
After all local checks pass and an app owner reviews the catalogue, prepare a
combined Phase 3/Phase 4 router in the existing `backend/routers/ai_assistant.py`
and `backend/rag_service.py`. Keep Phase 5 private-context retrieval separate
and behind existing central authorization. Do not merge the public medical,
application-help and private patient data corpora.

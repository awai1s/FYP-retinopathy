EYECARE AI — PHASE 3 + PHASE 4 ASSISTANT INTEGRATION
===================================================
Package version: 1.0.0
Target: local EyeCare AI project at F:\Fyp retinopathy

WHAT THIS PATCH DOES
--------------------
It connects the existing authenticated /api/ai-assistant session/message API to
three separate answer paths without replacing the React Native widget or the
existing voice/session endpoints:

1. Phase 4 application help
   - Uses the role-scoped, curated 37-document application-help corpus.
   - Checks the full 74-file Phase 4 source snapshot and the explicit project-
     owner approval record on every app-help answer.
   - Uses local templates/BM25 only; no LLM is called for app-help responses.
   - Returns route, citations, and source paths as message metadata.

2. Phase 3 public medical knowledge
   - Uses the validated BM25 medical retriever and Phase 3 AnswerService.
   - The live API always calls strict mode (draft_mode=False).
   - The existing clinical source-approval record remains authoritative.
   - With the currently supplied unapproved record, medical questions return
     source_approval_pending and no Groq/provider call is made.
   - Do not change source_approval.json to enable answers. A qualified clinical
     reviewer must review the exact source pages and complete the approval.

3. Authorized private patient context
   - Runs only after a question is identified as a private-record request.
   - Calls the existing backend patient-context builder only through the
     authenticated router's lazy callback.
   - Rechecks the current session patient selection and access relationship on
     every private-context question and records provider clinical access using
     the existing audit mechanism.
   - Uses the local _personal_context_text formatter. Private records are never
     sent to Groq or any external LLM by this integration.
   - Does not index patient data into Phase 1, Phase 2, Phase 3, or Phase 4.

PRESERVED FEATURES
------------------
- Existing frontend AIAssistantWidget and aiAssistant.ts API contract.
- Existing sessions, messages, message-history persistence, voice transcription,
  English/Urdu toggle, and source rendering. Retrieval is intentionally single-
  turn in this integration; prior messages are stored, but not used to rewrite
  follow-up questions yet.
- Existing FastAPI authentication, session ownership, provider verification,
  patient authorization, and clinical-access audit trail.
- Existing MongoDB collections and message storage; no database migration.
- Existing local-only app execution (FastAPI 8001 / Expo 8081).

SAFETY AND LANGUAGE BEHAVIOR
----------------------------
- Application help is English-only; Urdu app navigation is blocked instead of
  translated from unreviewed content.
- Phase 3 medical sources are English-only; Urdu medical questions remain
  blocked by Phase 3's language guard.
- Basic Urdu private-record facts can use the existing local Urdu renderer.
- Personal diagnosis/interpretation, medication decisions, and urgent eye
  symptoms are routed to a clinician-safe response before private data is read.
- SuperAdmin remains excluded because the existing AppShell hides the widget.
- Role, provider verification, and account state are derived by FastAPI from
  the authenticated current_user and backend database. No client-supplied role
  or verification flag is trusted.
- All failures fail closed. There is no fallback to the legacy generic LLM for
  a failed Phase 3/4 path.

PREREQUISITES
-------------
The project must already contain:
- rag_phase1, rag_phase2, rag_phase3, rag_phase4
- The Phase 1 corpus artifacts and passing Phase 1/2/3 setup
- The reconciled Phase 4.2 corpus and all 74 source files
- backend/routers/ai_assistant.py at the captured pre-integration baseline
- backend/access_control.py with provider_verification_status

INSTALLATION (REVERSIBLE)
-------------------------
1. Extract this ZIP into F:\Fyp retinopathy. Merge/create only the new
   rag_integration folder. Do not replace existing Phase 1–4 folders or the
   backend/frontend folders from this archive (there are none in this package).

2. Open PowerShell:
   cd "F:\Fyp retinopathy"
   & ".\rag_phase2\.venv\Scripts\Activate.ps1"
   python -m rag_integration.scripts.apply_integration --repo-root "F:\Fyp retinopathy"

3. The installer:
   - requires exact full-SHA-256 validation of all 74 pre-integration sources;
   - verifies the exact baseline assistant router before editing;
   - creates a timestamped backup under rag_integration\backups;
   - copies one backend adapter module;
   - patches only backend/routers/ai_assistant.py;
   - adds the app-help release record to rag_phase4/config;
   - updates only the assistant_router SHA-256 manifest entry to reflect the
     patched router (the other 73 source entries remain unchanged);
   - rebuilds and audits Phase 4;
   - runs integration unit tests, all Phase 4 tests, and the 59-case Phase 4
     evaluation; and
   - automatically restores modified files if any stage fails.

4. Do not use --skip-checks for a normal installation.

AFTER INSTALLATION
------------------
- The installer prints the exact backup directory and the updated router hash.
- Run:
  python -m rag_phase4.scripts.validate_sources --repo-root "F:\Fyp retinopathy"
  python -m rag_phase4.scripts.audit_corpus
  python -m rag_integration.scripts.check_medical_readiness --repo-root "F:\Fyp retinopathy"
  python -m unittest discover -s rag_integration.tests -v
  python -m unittest discover -s rag_phase4.tests -v
  python -m rag_phase4.scripts.evaluate
- Restart the local backend:
  cd "F:\Fyp retinopathy\backend"
  & ".\.venv\Scripts\Activate.ps1"
  .\run-local-8001.ps1
- Restart the existing frontend in another PowerShell window:
  cd "F:\Fyp retinopathy\frontend"
  npx expo start --clear
- Sign in with a Patient account and test application-help, medical knowledge,
  and personal-record questions. Do not use a SuperAdmin account for the widget.

EXPECTED LIVE BEHAVIOR
----------------------
- "How do I upload a retinal screening image?" -> app_help_answer, route /upload.
- "What are the symptoms of diabetic retinopathy?" -> source_approval_pending
  until the qualified clinical source approval is completed; no Groq call yet.
  The readiness check validates the medical corpus and strict approval decision
  without making any provider/network request.
- "What was my latest screening result?" -> private_context_answer only when the
  session has the authenticated Patient's own context or a selected patient the
  logged-in provider is authorized to access.
- Personal diagnosis/treatment/dose -> needs_clinician; no record read.
- SuperAdmin -> assistant_not_available.

ROLLBACK
--------
Use the exact backup path printed by the installer:
  python -m rag_integration.scripts.rollback_integration --repo-root "F:\Fyp retinopathy" --backup-dir "F:\Fyp retinopathy\rag_integration\backups\YYYYMMDD_HHMMSS"
The rollback restores the original assistant router, Phase 4 source manifest,
Phase 4 generated artifacts, release record, and integration module. The new
rag_integration folder and backup history are retained for inspection.

IMPORTANT
---------
This package is an additive local integration. It does not deploy to cloud,
modify the frontend source, create new MongoDB collections, approve medical
sources, or make medical RAG patient-facing by itself. The user must run the
installer and share the output before the live project can be considered tested.

EyeCare AI RAG Phase 1 — HTML extraction correction

Purpose
This is a narrow correction to the Phase 1 ingestion script. It prevents
nested paragraph tags inside list items from being extracted a second time.
This addresses repeated values visible in the NEI "At a glance" section.

Install
1. Extract this ZIP into the EyeCare AI project root: F:\Fyp retinopathy
2. Allow it to overwrite only:
   rag_phase1\scripts\ingest_sources.py
3. Do not replace any backend, frontend, .env, database, or live RAG files.

Run from the project root in PowerShell:
  cd "F:\Fyp retinopathy"
  & ".\backend\.venv\Scripts\Activate.ps1"
  python .\rag_phase1\scripts\ingest_sources.py
  python .\rag_phase1\scripts\audit_corpus.py

Run the full ingestion command (without --source) so all three source documents
remain in the generated corpus. The generated corpus files in rag_phase1\artifacts
will be replaced with the refreshed full three-source corpus.

This correction does not connect RAG to the live assistant. It only improves
source extraction in the Phase 1 corpus-preparation stage.

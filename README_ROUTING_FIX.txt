EyeCare AI — Medical Intent Routing Fix v1
=========================================

Purpose
-------
Fixes English medical-intent classification in the authenticated RAG adapter.
The adapter previously asked Phase 4 app-help to classify English questions
before Phase 3. This missed passive forms such as:
  - How can diabetic retinopathy be prevented?
  - How is diabetic retinopathy diagnosed?
  - How much insulin should I take?

Changes
-------
1. Adds deterministic English medical-intent recognition before Phase 4.
2. Sends general DR/diabetic-eye educational questions to strict Phase 3.
3. Sends common medication-dose requests to Phase 3's existing clinical-decision
   guard. The Phase 3 guard refuses dose decisions before retrieval/provider use.
4. Preserves personal symptom/record and emergency checks ahead of public RAG.
5. Preserves app-navigation routing, including marking a medication as taken.
6. Adds integration regression tests for the new routing cases.

Files in this patch
-------------------
backend/rag_assistant_integration.py
rag_integration/tests/test_integration_router.py

No changes are made to:
- backend/routers/ai_assistant.py
- frontend files
- Phase 1/2/3/4 corpora or indexes
- Phase 3 source_approval.json
- Phase 4 source manifest, release record, or corpus fingerprint
- database schema or authentication/access-control code

Installation (PowerShell)
-------------------------
1. Stop the backend with Ctrl+C in its running PowerShell window.
2. Extract this ZIP into F:\Fyp retinopathy (the project root), allowing only
   the two paths listed above to be replaced.
3. Before extracting, make a backup using the commands below.

    cd "F:\Fyp retinopathy"
    $ErrorActionPreference = "Stop"
    $stamp = Get-Date -Format "yyyyMMdd_HHmmss"
    $backup = ".\rag_integration\backups\routing_fix_$stamp"
    New-Item -ItemType Directory -Path $backup -Force | Out-Null
    Copy-Item ".\backend\rag_assistant_integration.py" "$backup\rag_assistant_integration.py"
    Copy-Item ".\rag_integration\tests\test_integration_router.py" "$backup\test_integration_router.py"

    $patch = "$env:USERPROFILE\Downloads\EyeCare_RAG_Routing_Fix_v1.zip"
    if (-not (Test-Path -LiteralPath $patch)) { throw "Patch ZIP not found in Downloads." }
    Expand-Archive -LiteralPath $patch -DestinationPath "." -Force

4. Verify syntax and run the focused integration adapter tests:

    $py = ".\rag_phase2\.venv\Scripts\python.exe"
    & $py -m py_compile .\backend\rag_assistant_integration.py .\rag_integration\tests\test_integration_router.py
    if ($LASTEXITCODE -ne 0) { throw "Python syntax check failed." }

    & $py -m unittest discover -s rag_integration.tests -p test_integration_router.py -v
    if ($LASTEXITCODE -ne 0) { throw "Routing integration tests failed. Stop and share output." }

    & $py -m unittest discover -s rag_phase3.tests -v
    if ($LASTEXITCODE -ne 0) { throw "Phase 3 tests failed. Stop and share output." }

5. Restart backend:

    cd "F:\Fyp retinopathy\backend"
    & ".\.venv\Scripts\Activate.ps1"
    .\run-local-8001.ps1

6. Test these in the authenticated Patient assistant:
   - How can diabetic retinopathy be prevented? -> Phase 3
   - How is diabetic retinopathy diagnosed? -> Phase 3
   - What are the symptoms of diabetic retinopathy? -> Phase 3
   - How much insulin should I take? -> clinician-safe refusal, no dose
   - How do I mark a medicine as taken? -> Phase 4 app navigation
   - What was my latest screening result? -> existing authorized private-context route

Important
---------
Do not use --skip-checks or edit the Phase 4 manifest to hide the existing
frontend widget drift. App-help source-integrity checks remain fail-closed.
The full rag_integration test discovery also includes older live-router tests
that currently assert the pre-approval state and the old frontend fingerprint;
this patch intentionally does not alter those unrelated checks. Run the
focused test_integration_router.py command above for this routing patch.

The patch does not certify the application for clinical production use.
Continue to follow the clinical, privacy, and release governance requirements.

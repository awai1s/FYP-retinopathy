# Phase 3 / Phase 4 routing contract (offline proposal; not wired into live API)

Use the authenticated backend identity and account state; never trust role or
provider-status claims supplied by the user or frontend request body.

1. Reject unsupported roles. The current AppShell does not expose Assistant to
   SuperAdmin; return `assistant_not_available`.
2. Detect private-record intent (my result, my appointment, my prescription,
   personal HbA1c, a named patient's result, etc.) and return
   `private_context_required`. Do not search the public medical or app-help corpus.
   Explicit navigation questions (for example, where a screen is located) may be
   handled by app help, but must not retrieve personal values.
3. Detect diagnosis, symptom interpretation, treatment, medication dosage and
   general eye-health knowledge. Route to separately guarded Phase 3 medical RAG.
4. For application-help questions, first verify source/corpus integrity. Fail closed
   on missing/drifted sources or a corpus fingerprint mismatch.
5. Filter app-help documents by authenticated role before BM25 retrieval. Doctor
   and Hospital protected-help entries require verified provider and active account.
6. If the strongest evidence is for an inaccessible role, return `access_restricted`.
   If app evidence is not sufficient, return `insufficient_evidence`.
7. Otherwise return `draft_app_help` with source citations assigned by backend.
   Curated text only; no Groq/LLM generation in Phase 4.

The future combined adapter must preserve Phase 3 safety/source-approval gates,
Phase 4 role and corpus gates, and Phase 5 server-side authorization. The three
knowledge/data sources must remain isolated. This document does not alter
`backend/routers/ai_assistant.py` or `backend/rag_service.py`.

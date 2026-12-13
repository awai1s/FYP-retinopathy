---
noteId: "b2d83d31f50a11f1b60f5b5f6d65cf1e"
tags: []

---

# Backend integration contract (not applied by Phase 3)

Phase 3 is a command-line prototype and intentionally does not modify the existing FastAPI application.

## Intended future interface

The future backend should call a service adapter after its existing authentication and authorization checks:

- Input: question text, authenticated role, request/session identifiers only when required.
- Medical corpus: public approved sources only.
- Private patient data: must remain in a separate server-side retrieval path with existing role and patient-access checks. Do not concatenate private records into this public medical corpus.
- Output: `status`, `answer_markdown`, validated evidence IDs, server-rendered source cards, and safety notices.
- The LLM must never receive database credentials, arbitrary API tools, filesystem access, or unrestricted MongoDB queries.
- The frontend must render URLs only from the backend's validated source cards, not from model-generated text.

## Required authorization boundary

The backend must decide what patient records (if any) the caller may access before any private-context retrieval. Patients may only access their own data. Doctors/hospitals must use the project's verified-provider and patient-consent/access checks. SuperAdmin access must not be inferred from a user prompt. This contract does not implement or bypass those checks.

## No mutation tools

This prototype cannot book appointments, change profiles, create prescriptions, alter records, or call app actions. Any future app action needs a separate allowlisted API, server-side authorization, input validation, and explicit user confirmation for mutations.

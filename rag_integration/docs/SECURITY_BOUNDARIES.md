# Security boundaries

1. **Identity:** role and account identity are read from FastAPI's authenticated
   `current_user`. No request-body role or verification flags are used.
2. **Provider verification:** the existing `require_verified_provider` gate
   remains in the message route. Provider state is also passed to Phase 4 from
   `provider_verification_status(current_user, db)`.
3. **Session ownership:** existing session ownership and active-state checks
   remain in place before routing.
4. **Patient authorization:** patient context is loaded lazily only for the
   private-record route. `_validate_context_patient` and `require_patient_access`
   are re-run against the current backend relationship before reading data.
5. **Audit:** provider access to patient context continues to emit the existing
   `VIEW_AI_PATIENT_CONTEXT` access-log event.
6. **No external private-data transfer:** the adapter does not call the legacy
   LLM generation function. It invokes `_personal_context_text` locally only.
7. **Medical source approval:** Phase 3 always runs with `draft_mode=False`.
   The unapproved source-approval record blocks generation before provider
   initialization/call. Integration never modifies that record.
8. **Application-help approval:** a separate project-owner release record is
   bound to the exact Phase 4 corpus fingerprint. Every app-help query verifies
   full source hashes and the fingerprint. This is not clinical approval.
9. **No fallback:** integrity failures, source-gate failures, and provider
   failures do not fall back to the legacy RAG/LLM response path.
10. **Clinical safety:** emergencies and personal diagnosis/treatment/dose
    questions do not read patient context or generate an LLM answer.

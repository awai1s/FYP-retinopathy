# Integrated assistant routing

```text
Authenticated Expo widget
        |
        | existing /api/ai-assistant/sessions/{id}/messages contract
        v
FastAPI ai_assistant router
  - get_current_user
  - owned session lookup
  - verified-provider requirement
  - message persistence
  - server-derived role/provider state
  - lazy private-context callback
        |
        v
route_assistant_message (backend adapter)
        |
        +-- urgent / clinical-safety guard -----------------> needs_clinician
        |
        +-- SuperAdmin --------------------------------------> assistant_not_available
        |
        +-- personal record fact ----------------------------> local private formatter
        |     `-- callback: _validate_context_patient
        |                    require_patient_access
        |                    build_patient_context
        |                    record_clinical_access for providers
        |
        +-- medical knowledge -------------------------------> Phase 3 AnswerService
        |     `-- BM25 -> approved public evidence -> strict clinical release gate
        |
        `-- application navigation --------------------------> Phase 4 query
              `-- role-filtered BM25 -> owner-approved corpus fingerprint
```

The three knowledge domains are not merged into one vector store. Phase 3 and
Phase 4 remain separate corpora with separate release controls. Private patient
records are retrieved on demand after server authorization and are never indexed.

## Existing API compatibility

No frontend endpoints, payload shapes, or voice transcription endpoints are
replaced. Existing message objects continue to expose `content`, `language`,
`mode`, `sources`, and `createdAt`. Optional metadata fields `status`, `route`,
and `citations` are added for newer clients and are harmless to older clients.

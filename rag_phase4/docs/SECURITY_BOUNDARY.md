# Phase 4 security boundary

Phase 4 is a static application-help knowledge layer. It does not import FastAPI, connect to MongoDB, read GridFS, access a user's account, open retinal images, retrieve personal results, or make external API/LLM requests.

- Role filtering occurs before document retrieval.
- Doctor/Hospital content beyond basic account help requires verified + active status in the offline harness; the live application must enforce this using server-authenticated status.
- SuperAdmin help entries are stored for internal catalog completeness, but the query function returns `assistant_not_available` because the current AppShell hides the assistant for SuperAdmin.
- Private record questions return `private_context_required`. They belong to Phase 5, where data must be fetched through existing authenticated APIs and central access checks.
- Medical knowledge and personal clinical decisions return `medical_rag`; they must be routed to the separately guarded Phase 3 path.
- Mutations, appointment booking, record writes, privilege changes, verification decisions and QR sharing are never executed by Phase 4. It only explains UI navigation.
- Unknown/out-of-scope questions abstain.

Every answer is a curated draft template with local code citations. `app_owner_review_pending` remains true. Even a full source hash match does not establish that help text has been clinically or product-owner approved.

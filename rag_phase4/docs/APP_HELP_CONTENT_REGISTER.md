# Application-help content register — Phase 4.2

The corpus contains 37 curated English help records. All answers are static
application guidance; none reads a user's private clinical records.

| Area | Content covered | Evidence families |
|---|---|---|
| Common | Navigation, provider verification, appearance/accessibility, notifications/messages, Assistant interface | AppShell, role navigation, account gates, shared screens |
| Patient | Dashboard, retinal and document upload, result navigation, Health History, My Analytics/Record Metric, appointments, booking, medication tracker, vision tests, Vision Simulator, Vision & Lens Vault, education, clinic locator, care connections, Privacy & Access, Digital Health Card QR and Offline Mode | Patient screens, navigation, access-control and relevant services/routers |
| Doctor | Dashboard, patient search, appointment requests, Consultation Cockpit, addenda, medication reconciliation, Watchlist, Hospital privileges | Doctor screens, consultation/medication/connection/privilege services and authorization |
| Hospital | Dashboard, clinical report upload, reports/overview/audit, ophthalmic equipment lifecycle, Doctor affiliations and Hospital-specific privileges | Hospital screens, equipment and credential/privilege services, authorization |
| SuperAdmin | Governance dashboard, provider verification queue, decisions, global Doctor credential maintenance and audit history | SuperAdmin screens and provider-verification/credential routers; internal-only |

All SuperAdmin documents have `assistant_exposed=false`. The current application
hides the floating Assistant for SuperAdmin. Doctor/Hospital content requiring
protected tools is filtered unless the authenticated provider is verified and the
account is active. The CLI switches are for offline tests only.

Medical questions are routed to Phase 3; user-specific result/record questions
are marked `private_context_required` for Phase 5. The corpus is English-only.

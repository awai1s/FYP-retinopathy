# EyeCare AI Phase 4 — Role and access matrix

This matrix describes the application state found in the 2026-12-11 uploaded source digest.

| Role | Home route | Assistant visibility | App-help corpus access |
|---|---|---|---|
| Patient | `/tabs/dashboard` | Online only | Patient-scoped help |
| Doctor | `/doctor/dashboard` | Online and verified+active only | Basic help while restricted; clinical-workflow help only when verified+active |
| Hospital | `/hospital/dashboard` | Online and verified+active only | Basic help while restricted; operations help only when verified+active |
| SuperAdmin | `/superadmin/dashboard` | Hidden by current AppShell | Internal docs retained, but query interface refuses this role |

Doctor/Hospital verification and account status are independent. Protected operations also depend on patient care connections, clinical scopes, Hospital affiliations, and privileges. A role label alone is never sufficient authorization.

The CLI flags `--provider-verified` and `--account-active` exist only to test the offline workbench. A live adapter must derive these claims from the authenticated backend identity and authorization layer; never accept them from a message payload.

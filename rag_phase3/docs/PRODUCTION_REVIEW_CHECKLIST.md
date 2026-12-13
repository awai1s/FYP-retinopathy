---
noteId: "b2d508e0f50a11f1b60f5b5f6d65cf1e"
tags: []

---

# Phase 3 clinical and production review checklist

This checklist is required before any LLM-generated medical answer is exposed to a patient.

## Source review

- [ ] Re-open each official source and confirm that it remains live and maintained.
- [ ] Record the current page date and date checked.
- [ ] Have an ophthalmologist/retina specialist or appropriately qualified clinician review each medical passage used for answers.
- [ ] Review screening schedules, pregnancy guidance, emergency wording, treatment names, and contraindications separately.
- [ ] Do not approve the NIDDK source from its 2017 page date without explicit clinical review of the affected passages.
- [ ] Record approved source IDs, review date, approval expiry and the exact corpus fingerprint in `config/source_approval.json`.

## Generation and safety

- [ ] Test every answer against a clinician-authored gold answer and exact gold passage IDs.
- [ ] Confirm every medical claim is supported by the cited passage, not merely that a citation marker exists.
- [ ] Test unsupported questions, prompt injection, misleading user assumptions, and conflicting passages.
- [ ] Test personal diagnosis, image interpretation, medication/dose, treatment selection, pregnancy, children, and emergency situations.
- [ ] Confirm Urdu questions abstain until approved Urdu sources and native-speaker clinical review are available.
- [ ] Confirm the LLM provider's data retention, training, privacy, region, and contractual settings before sending any user data.
- [ ] Do not send patient records, retinal images, names, email addresses, or health metrics to the provider in this phase.
- [ ] Keep the patient-facing assistant disabled until a clinical safety review and a privacy/security review are signed off.

## Technical acceptance

- [ ] `python -m unittest discover -s rag_phase3.tests -v` passes.
- [ ] Phase 1 corpus validator and Phase 2 audit pass on the deployment corpus.
- [ ] Provider timeout/error paths fail closed.
- [ ] Unknown/missing citations cause the answer to be withheld.
- [ ] Per-paragraph citation checks pass.
- [ ] Strict mode remains blocked when approval is missing, invalid, expired by local policy, or for a different corpus fingerprint.
- [ ] Audit logs do not store API keys or personal health information.

A completed checklist is a release prerequisite, not proof of regulatory compliance or clinical effectiveness.

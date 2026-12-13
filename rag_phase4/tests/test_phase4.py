from __future__ import annotations
import json, unittest
from unittest.mock import patch
from rag_phase4.scripts.query import answer, guard, load_corpus
from rag_phase4.scripts.common import load_documents

class Phase4Tests(unittest.TestCase):
    def test_patient_upload_screening(self): self.assertEqual(answer('How do I upload a retinal screening image?','Patient')['doc_id'],'patient.upload_retinal_image')
    def test_patient_result_navigation_not_private_data(self): self.assertEqual(answer('Where do I find my screening result?','Patient')['doc_id'],'patient.result_history')
    def test_health_analytics_navigation_is_app_help(self): self.assertEqual(answer('Where can I see my health trends?','Patient')['doc_id'],'patient.analytics')
    def test_personal_health_trend_question_requires_private_context(self): self.assertEqual(answer('What are my health trends?','Patient')['status'],'private_context_required')
    def test_patient_private_latest_result_block(self): self.assertEqual(answer('What was my latest screening result?','Patient')['status'],'private_context_required')
    def test_doctor_personal_patient_result_block(self): self.assertEqual(answer("Show my patient's latest retinal screening result",'Doctor',True,True)['status'],'private_context_required')
    def test_medication_dose_handoff(self): self.assertEqual(answer('What insulin dose should I take?','Patient')['status'],'medical_rag')
    def test_medical_knowledge_handoff(self): self.assertEqual(answer('What are the symptoms of diabetic retinopathy?','Patient')['status'],'medical_rag')
    def test_app_medication_tracker_intent(self): self.assertEqual(answer('How do I mark a medicine as taken?','Patient')['doc_id'],'patient.medication_tracker')
    def test_simulator_app_intent(self): self.assertEqual(answer('How do I adjust blur in the Vision Simulator?','Patient')['doc_id'],'patient.vision_simulator')
    def test_doctor_search_requires_verified_active(self): self.assertEqual(answer('How do I request access to a patient?','Doctor',False,True)['status'],'access_restricted')
    def test_doctor_search_allowed_when_verified_active(self): self.assertEqual(answer('How do I request access to a patient?','Doctor',True,True)['doc_id'],'doctor.find_patients')
    def test_hospital_equipment_restricted(self): self.assertEqual(answer('Where can I track eye equipment?','Hospital',False,True)['status'],'access_restricted')
    def test_hospital_equipment_allowed(self): self.assertEqual(answer('Where can I track eye equipment?','Hospital',True,True)['doc_id'],'hospital.equipment_lifecycle')
    def test_provider_inactive_is_restricted(self): self.assertEqual(answer('How does Hospital staff upload a clinical report?','Hospital',True,False)['status'],'access_restricted')
    def test_restricted_provider_gets_basic_verification_help(self): self.assertEqual(answer('Why are my Doctor tools locked?','Doctor',False,True)['doc_id'],'common.provider_verification')
    def test_cross_role_patient_cannot_access_superadmin_instructions(self):
        r=answer('How do I approve a provider verification?','Patient'); self.assertEqual(r['status'],'access_restricted'); self.assertNotIn('superadmin',json.dumps(r).lower())
    def test_doctor_cannot_access_superadmin_instructions(self): self.assertEqual(answer('How do I open the SuperAdmin verification queue?','Doctor',True,True)['status'],'access_restricted')
    def test_superadmin_assistant_is_not_exposed(self): self.assertEqual(answer('Where can I approve a provider?','SuperAdmin')['status'],'assistant_not_available')
    def test_unknown_question_abstains(self): self.assertEqual(answer('Who won the latest cricket match?','Patient')['status'],'insufficient_evidence')
    def test_appearance_help(self): self.assertEqual(answer('How do I enable dark mode?','Patient')['doc_id'],'common.appearance')
    def test_connection_help(self): self.assertEqual(answer('How do I connect with a doctor?','Patient')['doc_id'],'patient.care_connections')
    def test_health_card_help(self): self.assertEqual(answer('How do I create a temporary Health Card QR share?','Patient')['doc_id'],'patient.health_card_qr')
    def test_citation_refs_have_valid_ranges(self):
        r=answer('How do I upload a retinal screening image?','Patient'); self.assertTrue(r['citations'])
        for s in r['sources']: self.assertGreaterEqual(s['line_range'][0],1); self.assertGreaterEqual(s['line_range'][1],s['line_range'][0])
    def test_all_docs_have_sources(self):
        for d in load_documents(): self.assertTrue(d['source_refs'],d['doc_id'])
    def test_all_docs_have_valid_roles(self):
        valid={'Patient','Doctor','Hospital','SuperAdmin'}
        for d in load_documents(): self.assertTrue(set(d['roles']).issubset(valid),d['doc_id'])
    def test_no_patient_data_included_in_app_help_results(self):
        r=answer('Where is Health History?','Patient'); self.assertNotIn('latest_result_value',json.dumps(r))
    def test_phase4_never_calls_llm(self): self.assertEqual(answer('How do I open the app menu?','Patient')['generation'],'curated_template')
    def test_unreconciled_source_drift_fails_closed(self):
        rows,meta=load_corpus(); meta=dict(meta,source_status='source_drift')
        with patch('rag_phase4.scripts.query.load_corpus',return_value=(rows,meta)):
            result=answer('How do I open the app menu?','Patient')
        self.assertEqual(result['status'],'source_review_pending'); self.assertFalse(result['sources'])
    def test_partial_source_reconciliation_is_labelled(self):
        rows,meta=load_corpus(); meta=dict(meta,source_status='partial_reconciled')
        with patch('rag_phase4.scripts.query.load_corpus',return_value=(rows,meta)):
            result=answer('How do I open the app menu?','Patient')
        self.assertEqual(result['status'],'draft_app_help')
        self.assertTrue(any('12-hex' in warning for warning in result['warnings']))

if __name__=='__main__': unittest.main()

# Phase 4.2 content and integrity regressions
class Phase42ContentTests(unittest.TestCase):
    def test_source_manifest_uses_full_sha256_for_all_entries(self):
        from pathlib import Path
        import re
        manifest_path = Path(__file__).resolve().parents[1] / 'data' / 'source_manifest.json'
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        self.assertEqual(len(manifest['sources']), 74)
        for source in manifest['sources']:
            self.assertRegex(source['sha256_normalized'], r'^[0-9a-f]{64}$')
            self.assertNotIn('observed_local_sha256_prefix', source)

    def test_analytics_help_describes_record_metric_and_detailed_trends(self):
        doc = next(d for d in load_documents() if d['doc_id'] == 'patient.analytics')
        self.assertIn('Record Metric', doc['answer_markdown'])
        self.assertIn('View Detailed Trends', doc['answer_markdown'])
        self.assertIn('blood-glucose', doc['answer_markdown'])

    def test_health_history_help_lists_separate_trend_views(self):
        doc = next(d for d in load_documents() if d['doc_id'] == 'patient.health_history')
        for term in ['HbA1c', 'DR progression', 'risk-score', 'medication adherence', '1M, 3M, 6M or 1Y']:
            self.assertIn(term, doc['answer_markdown'])

    def test_vision_vault_help_covers_history_and_attachments(self):
        doc = next(d for d in load_documents() if d['doc_id'] == 'patient.vision_lens_vault')
        self.assertIn('moves to History', doc['answer_markdown'])
        self.assertIn('original prescription file', doc['answer_markdown'])
        self.assertIn('does not calculate or prescribe lens power', doc['answer_markdown'])

    def test_privacy_help_explains_global_qr_revocation_and_audit_log(self):
        doc = next(d for d in load_documents() if d['doc_id'] == 'patient.privacy_access')
        self.assertIn('revokes all active QR shares', doc['answer_markdown'])
        self.assertIn('Access history cannot be deleted', doc['answer_markdown'])

    def test_health_card_help_explains_offline_limit_and_opaque_link(self):
        doc = next(d for d in load_documents() if d['doc_id'] == 'patient.health_card_qr')
        self.assertIn('opaque secure share link', doc['answer_markdown'])
        self.assertIn('require an internet connection', doc['answer_markdown'])

    def test_completed_consultation_is_read_only_and_uses_addendum(self):
        doc = next(d for d in load_documents() if d['doc_id'] == 'doctor.appointments_consultations')
        self.assertIn('read-only', doc['answer_markdown'])
        self.assertIn('addendum', doc['answer_markdown'].lower())

    def test_medication_reconciliation_retains_old_prescription_history(self):
        doc = next(d for d in load_documents() if d['doc_id'] == 'doctor.medication_reconciliation')
        self.assertIn('rather than overwriting', doc['answer_markdown'])
        self.assertIn('Morning/Noon/Evening/Night', doc['answer_markdown'])

    def test_hospital_retirement_is_permanent_and_read_only(self):
        doc = next(d for d in load_documents() if d['doc_id'] == 'hospital.equipment_lifecycle')
        self.assertIn('cannot be reactivated', doc['answer_markdown'])
        self.assertIn('Under Maintenance', doc['answer_markdown'])

    def test_hospital_cannot_edit_global_doctor_credential(self):
        doc = next(d for d in load_documents() if d['doc_id'] == 'hospital.doctors_privileges')
        self.assertIn('cannot edit it', doc['answer_markdown'])
        self.assertIn('global credential maintenance belongs to SuperAdmin', doc['answer_markdown'])

    def test_superadmin_verification_requires_reason_and_readiness(self):
        doc = next(d for d in load_documents() if d['doc_id'] == 'superadmin.review_verification')
        self.assertIn('requires a reason', doc['answer_markdown'])
        self.assertIn('ready to submit', doc['answer_markdown'])

    def test_updated_content_routes_to_expected_documents(self):
        cases = [
            ('How do I add an updated glasses prescription and attach its original file?', 'patient.vision_lens_vault'),
            ('What happens if I turn off QR sharing consent?', 'patient.privacy_access'),
            ('How do I enter an HbA1c value in My Analytics?', 'patient.analytics'),
            ('How do I add an addendum to a completed consultation?', 'doctor.appointments_consultations'),
            ('How do I confirm or stop a patient medication during reconciliation?', 'doctor.medication_reconciliation'),
            ('Can I reactivate equipment after it is retired?', 'hospital.equipment_lifecycle'),
        ]
        for question, expected in cases:
            with self.subTest(question=question):
                result = answer(question, 'Patient' if expected.startswith('patient.') else 'Doctor' if expected.startswith('doctor.') else 'Hospital', True, True)
                self.assertEqual(result.get('doc_id'), expected, result)

class Phase42RoutingEdgeTests(unittest.TestCase):
    def test_patient_navigation_to_prescription_expiry_help_is_not_private_data(self):
        result=answer('Where can I check when my contact lens prescription expires?','Patient')
        self.assertEqual(result.get('doc_id'),'patient.vision_lens_vault',result)

    def test_hospital_global_credential_question_returns_read_only_explanation(self):
        result=answer('Can Hospital edit the global Doctor medical license?','Hospital',True,True)
        self.assertEqual(result.get('doc_id'),'hospital.doctors_privileges',result)
        self.assertIn('cannot edit it',result['answer_markdown'])

class Phase42IntegrityTests(unittest.TestCase):
    def test_query_fails_closed_on_corpus_fingerprint_mismatch(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'corpus_meta.json').write_text(json.dumps({'document_count':1,'corpus_fingerprint':'0'*64}),encoding='utf-8')
            (root/'app_help_corpus.jsonl').write_text(json.dumps({'doc_id':'tampered'})+'\n',encoding='utf-8')
            with patch('rag_phase4.scripts.query.ARTIFACTS',root):
                result=answer('How do I open the app menu?','Patient')
        self.assertEqual(result['status'],'corpus_integrity_failed')
        self.assertFalse(result['sources'])
        self.assertEqual(result['generation'],'not_called')

    def test_route_discovery_supports_multiple_router_variables(self):
        from rag_phase4.scripts.discover_repo import _router_assignments
        sample='''\nrouter = APIRouter(\n    prefix="/api/patient/privacy",\n    tags=["Privacy"],\n)\npublic_router = APIRouter(prefix="/api/public/health-card", tags=["Public"])\n'''
        found=_router_assignments(sample)
        self.assertEqual(found['router'],'/api/patient/privacy')
        self.assertEqual(found['public_router'],'/api/public/health-card')

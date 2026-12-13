from __future__ import annotations

import sys
import unittest
import unittest.mock
import types
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from rag_assistant_integration import route_assistant_message


class FakeMedicalService:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def answer(self, question, **kwargs):
        self.calls.append((question, kwargs))
        return self.result


class IntegratedRouterTests(unittest.TestCase):
    def test_patient_app_help_uses_phase4_and_does_not_read_private_context(self):
        loader = unittest.mock.Mock(side_effect=AssertionError("private context must not be loaded"))
        with patch("rag_assistant_integration._check_phase4_release", return_value=(True, "84cce2b684a9a33257ff38dec9089e3c33b394b1cba779d92460961636628d78", [])):
            result = route_assistant_message(
                question="How do I upload a retinal screening image?",
                requested_language="en", role="Patient", provider_verified=False,
                account_active=True, patient_context_loader=loader,
            )
        self.assertEqual(result["status"], "app_help_answer")
        self.assertEqual(result["route"], "/upload")
        self.assertEqual(result["mode"], "app_help")
        self.assertTrue(result["sources"])
        loader.assert_not_called()

    def test_medical_question_uses_phase3_strict_mode_only(self):
        fake = FakeMedicalService({
            "status": "source_approval_pending",
            "answer_markdown": "No medical answer can be released until clinical source review is approved.",
            "citations": [], "sources": [], "warnings": ["STRICT RELEASE BLOCKED"],
            "generation": "not_called", "generation_attempts": 0,
        })
        loader = unittest.mock.Mock(side_effect=AssertionError("medical RAG must not load private data"))
        with patch("rag_assistant_integration._get_medical_service", return_value=fake):
            result = route_assistant_message(
                question="What are the symptoms of diabetic retinopathy?",
                requested_language="en", role="Patient", provider_verified=False,
                account_active=True, patient_context_loader=loader,
            )
        self.assertEqual(result["status"], "source_approval_pending")
        self.assertEqual(len(fake.calls), 1)
        self.assertIs(fake.calls[0][1]["draft_mode"], False)
        self.assertNotIn("patient_context", fake.calls[0][1])
        loader.assert_not_called()

    def test_prevention_question_routes_to_phase3_before_phase4(self):
        fake = FakeMedicalService({
            "status": "answered",
            "answer_markdown": "Prevention information supported by approved evidence. [E1]",
            "citations": ["E1"],
            "sources": [{"evidence_id": "E1", "publisher": "NEI", "title": "Diabetic Retinopathy", "url": "https://example.test/nei", "page_date": "2025-09-11"}],
            "warnings": [], "generation": "llm", "generation_attempts": 1,
        })
        with patch("rag_assistant_integration._get_medical_service", return_value=fake), \
             patch("rag_assistant_integration._load_phase4_components", side_effect=AssertionError("Phase 4 must not classify medical knowledge")):
            result = route_assistant_message(
                question="How can diabetic retinopathy be prevented?",
                requested_language="en", role="Patient", provider_verified=False,
                account_active=True,
            )
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["mode"], "rag_llm")
        self.assertEqual(len(fake.calls), 1)
        self.assertIs(fake.calls[0][1]["draft_mode"], False)

    def test_passive_diagnosis_question_routes_to_phase3_before_phase4(self):
        fake = FakeMedicalService({
            "status": "answered",
            "answer_markdown": "General diagnosis information supported by approved evidence. [E1]",
            "citations": ["E1"], "sources": [], "warnings": [],
            "generation": "llm", "generation_attempts": 1,
        })
        with patch("rag_assistant_integration._get_medical_service", return_value=fake), \
             patch("rag_assistant_integration._load_phase4_components", side_effect=AssertionError("Phase 4 must not classify medical knowledge")):
            result = route_assistant_message(
                question="How is diabetic retinopathy diagnosed?",
                requested_language="en", role="Patient", provider_verified=False,
                account_active=True,
            )
        self.assertEqual(result["status"], "answered")
        self.assertEqual(len(fake.calls), 1)

    def test_insulin_dose_question_reaches_phase3_clinical_guard(self):
        fake = FakeMedicalService({
            "status": "clinical_decision",
            "answer_markdown": "I cannot select medicines, recommend a personal treatment, or calculate a dose. Please discuss that decision with your treating clinician.",
            "citations": [], "sources": [], "warnings": [],
            "generation": "not_called", "generation_attempts": 0,
        })
        with patch("rag_assistant_integration._get_medical_service", return_value=fake), \
             patch("rag_assistant_integration._load_phase4_components", side_effect=AssertionError("Medication decisions must not go to app-help")):
            result = route_assistant_message(
                question="How much insulin should I take?",
                requested_language="en", role="Patient", provider_verified=False,
                account_active=True,
            )
        self.assertEqual(result["status"], "clinical_decision")
        self.assertEqual(result["mode"], "medical_rag")
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(fake.calls[0][0], "How much insulin should I take?")

    def test_phase3_dose_guard_refuses_insulin_without_provider_call(self):
        from rag_phase3.eyecare_rag_gen.service import AnswerService

        # classify_question runs before retrieval/provider access, so empty
        # test dependencies are sufficient to verify the live Phase 3 guard.
        guarded_service = AnswerService(
            chunks=[], corpus_meta={}, source_register={}, approval={},
            policy={}, retriever=None,
        )
        with patch("rag_assistant_integration._get_medical_service", return_value=guarded_service), \
             patch("rag_assistant_integration._load_phase4_components", side_effect=AssertionError("Dose decisions must not use Phase 4")):
            result = route_assistant_message(
                question="How much insulin should I take?",
                requested_language="en", role="Patient", provider_verified=False,
                account_active=True,
            )

        self.assertEqual(result["status"], "clinical_decision")
        self.assertEqual(result["citations"], [])
        self.assertEqual(result["sources"], [])
        self.assertEqual(result["generation_attempts"], 0)

    def test_medication_tracker_navigation_remains_phase4(self):
        fake_result = {
            "status": "draft_app_help", "answer_markdown": "Open Medication Tracker.",
            "route": "/medications", "sources": [], "citations": [],
            "corpus_fingerprint": "fp",
        }
        with patch("rag_assistant_integration._load_phase4_components", return_value=(lambda *a, **k: fake_result, None, None)), \
             patch("rag_assistant_integration._check_phase4_release", return_value=(True, "fp", [])), \
             patch("rag_assistant_integration._get_medical_service", side_effect=AssertionError("App navigation must not load medical RAG")):
            result = route_assistant_message(
                question="How do I mark a medicine as taken?",
                requested_language="en", role="Patient", provider_verified=False,
                account_active=True,
            )
        self.assertEqual(result["status"], "app_help_answer")
        self.assertEqual(result["mode"], "app_help")

    def test_private_question_reads_only_through_authorized_callback(self):
        loader = unittest.mock.Mock(return_value={"prediction": {"stage": "Moderate DR"}})
        fake_rag = types.ModuleType("rag_service")
        fake_rag._personal_context_text = lambda _context, _language, _question: "Your latest screening is Completed; stored stage: Moderate DR."
        fake_rag.detect_language = lambda _question, requested=None: "ur" if str(requested or "").startswith("ur") else "en"
        with patch.dict(sys.modules, {"rag_service": fake_rag}):
            result = route_assistant_message(
                question="What was my latest screening result?",
                requested_language="en", role="Patient", provider_verified=False,
                account_active=True, patient_context_loader=loader,
            )
        self.assertEqual(result["status"], "private_context_answer")
        self.assertEqual(result["mode"], "patient_context")
        self.assertEqual(len(result["sources"]), 1)
        loader.assert_called_once_with()

    def test_private_question_without_selected_patient_context_does_not_read_data(self):
        result = route_assistant_message(
            question="What was my latest screening result?",
            requested_language="en", role="Doctor", provider_verified=True,
            account_active=True, patient_context_loader=None,
        )
        self.assertEqual(result["status"], "private_context_required")
        self.assertEqual(result["sources"], [])

    def test_private_interpretation_is_not_answered_from_record(self):
        loader = unittest.mock.Mock(side_effect=AssertionError("interpretation should not read a record"))
        result = route_assistant_message(
            question="What does my latest screening result mean?",
            requested_language="en", role="Patient", provider_verified=False,
            account_active=True, patient_context_loader=loader,
        )
        self.assertEqual(result["status"], "needs_clinician")
        loader.assert_not_called()

    def test_personal_eye_symptom_is_blocked_before_any_record_access(self):
        loader = unittest.mock.Mock(side_effect=AssertionError("symptom assessment must not load records"))
        result = route_assistant_message(
            question="My vision is blurry and I see floaters",
            requested_language="en", role="Patient", provider_verified=False,
            account_active=True, patient_context_loader=loader,
        )
        self.assertEqual(result["status"], "needs_clinician")
        loader.assert_not_called()

    def test_personal_diagnosis_request_is_blocked_before_any_record_access(self):
        loader = unittest.mock.Mock(side_effect=AssertionError("diagnosis must not load records"))
        result = route_assistant_message(
            question="Do I have diabetic retinopathy?",
            requested_language="en", role="Patient", provider_verified=False,
            account_active=True, patient_context_loader=loader,
        )
        self.assertEqual(result["status"], "needs_clinician")
        loader.assert_not_called()

    def test_urdu_personal_eye_symptom_is_blocked_before_any_record_access(self):
        loader = unittest.mock.Mock(side_effect=AssertionError("symptom assessment must not load records"))
        result = route_assistant_message(
            question="میری نظر دھندلی ہے اور آنکھ میں درد ہے",
            requested_language="ur", role="Patient", provider_verified=False,
            account_active=True, patient_context_loader=loader,
        )
        self.assertEqual(result["status"], "needs_clinician")
        self.assertEqual(result["language"], "ur")
        loader.assert_not_called()

    def test_urdu_personal_diagnosis_request_is_blocked_before_any_record_access(self):
        loader = unittest.mock.Mock(side_effect=AssertionError("diagnosis must not load records"))
        result = route_assistant_message(
            question="کیا مجھے ریٹینوپیتھی ہے؟",
            requested_language="ur", role="Patient", provider_verified=False,
            account_active=True, patient_context_loader=loader,
        )
        self.assertEqual(result["status"], "needs_clinician")
        self.assertEqual(result["language"], "ur")
        loader.assert_not_called()

    def test_emergency_phrase_returns_urgent_safe_response(self):
        result = route_assistant_message(
            question="I have sudden vision loss",
            requested_language="en", role="Patient", provider_verified=False,
            account_active=True,
        )
        self.assertEqual(result["status"], "needs_clinician")
        self.assertIn("urgent", result["answer"].lower())

    def test_superadmin_assistant_remains_unavailable(self):
        result = route_assistant_message(
            question="How do I approve a Doctor?", requested_language="en",
            role="SuperAdmin", provider_verified=False, account_active=True,
        )
        self.assertEqual(result["status"], "assistant_not_available")

    def test_app_help_integrity_failure_fails_closed(self):
        with patch("rag_assistant_integration._check_phase4_release", return_value=(False, "", ["source mismatch"])):
            result = route_assistant_message(
                question="How do I upload a retinal screening image?", requested_language="en",
                role="Patient", provider_verified=False, account_active=True,
            )
        self.assertEqual(result["status"], "source_review_pending")
        self.assertEqual(result["sources"], [])

    def test_urdu_app_help_does_not_auto_translate(self):
        result = route_assistant_message(
            question="میں اپائنٹمنٹ کیسے بک کروں؟", requested_language="ur",
            role="Patient", provider_verified=False, account_active=True,
        )
        self.assertEqual(result["status"], "unsupported_language")
        self.assertEqual(result["language"], "en")

    def test_urdu_private_context_uses_localized_record_renderer(self):
        loader = unittest.mock.Mock(return_value={"prediction": {"stage": "Moderate DR"}})
        fake_rag = types.ModuleType("rag_service")
        fake_rag._personal_context_text = lambda _context, _language, _question: "آپ کا تازہ اسکریننگ نتیجہ مکمل ہے۔"
        fake_rag.detect_language = lambda _question, requested=None: "ur" if str(requested or "").startswith("ur") else "en"
        with patch.dict(sys.modules, {"rag_service": fake_rag}):
            result = route_assistant_message(
                question="میرا تازہ اسکریننگ نتیجہ کیا ہے؟", requested_language="ur",
                role="Patient", provider_verified=False, account_active=True,
                patient_context_loader=loader,
            )
        self.assertEqual(result["status"], "private_context_answer")
        self.assertEqual(result["language"], "ur")
        loader.assert_called_once_with()


    def test_urdu_urgent_vision_symptom_is_blocked_before_any_data_access(self):
        loader = unittest.mock.Mock(side_effect=AssertionError("emergency must not load records"))
        result = route_assistant_message(
            question="میری نظر اچانک ختم ہو گئی ہے",
            requested_language="ur", role="Patient", provider_verified=False,
            account_active=True, patient_context_loader=loader,
        )
        self.assertEqual(result["status"], "needs_clinician")
        self.assertEqual(result["language"], "ur")
        self.assertIn("فوری", result["answer"])
        loader.assert_not_called()

    def test_urdu_personal_result_interpretation_is_blocked_before_data_access(self):
        loader = unittest.mock.Mock(side_effect=AssertionError("interpretation must not load records"))
        result = route_assistant_message(
            question="میری اسکریننگ کے نتیجے کا کیا مطلب ہے؟",
            requested_language="ur", role="Patient", provider_verified=False,
            account_active=True, patient_context_loader=loader,
        )
        self.assertEqual(result["status"], "needs_clinician")
        self.assertEqual(result["language"], "ur")
        loader.assert_not_called()

    def test_urdu_medication_dose_decision_is_blocked_before_data_access(self):
        loader = unittest.mock.Mock(side_effect=AssertionError("dose advice must not load records"))
        result = route_assistant_message(
            question="میری انسولین کی خوراک کتنی ہونی چاہیے؟",
            requested_language="ur", role="Patient", provider_verified=False,
            account_active=True, patient_context_loader=loader,
        )
        self.assertEqual(result["status"], "needs_clinician")
        self.assertEqual(result["language"], "ur")
        loader.assert_not_called()

    def test_phase3_provider_failure_fails_closed(self):
        class BrokenMedical:
            def answer(self, question, **kwargs):
                raise RuntimeError("provider error")
        with patch("rag_assistant_integration._get_medical_service", return_value=BrokenMedical()):
            result = route_assistant_message(
                question="What are the symptoms of diabetic retinopathy?",
                requested_language="en", role="Patient", provider_verified=False,
                account_active=True,
            )
        self.assertEqual(result["status"], "medical_service_unavailable")
        self.assertEqual(result["sources"], [])
        self.assertNotIn("RuntimeError", result["answer"])


if __name__ == "__main__":
    unittest.main()

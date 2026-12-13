from __future__ import annotations
import hashlib
import json
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND = PROJECT_ROOT / "backend"
ROUTER = BACKEND / "routers" / "ai_assistant.py"
MANIFEST = PROJECT_ROOT / "rag_phase4" / "data" / "source_manifest.json"


class LiveRouterPatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not ROUTER.is_file():
            raise RuntimeError("Run the integration installer before these tests.")
        cls.router_text = ROUTER.read_text(encoding="utf-8")

    def test_message_endpoint_uses_integrated_router(self):
        self.assertIn("from rag_assistant_integration import route_assistant_message", self.router_text)
        self.assertIn("result = route_assistant_message(", self.router_text)
        self.assertNotIn("generate_rag_answer", self.router_text)

    def test_identity_and_provider_state_are_server_derived(self):
        self.assertIn('role = str(current_user.get("role") or "Patient")', self.router_text)
        self.assertIn("provider_verification_status(current_user, db)", self.router_text)
        self.assertIn("account_status = str(", self.router_text)
        self.assertNotIn("payload.role", self.router_text)
        self.assertNotIn("payload.provider_verified", self.router_text)

    def test_patient_context_is_loaded_lazily(self):
        self.assertIn("def load_authorized_patient_context():", self.router_text)
        self.assertIn("patient_context_loader=load_authorized_patient_context if session.get(\"patientId\") else None", self.router_text)
        self.assertIn('scope="ai.patient_context.read"', self.router_text)
        self.assertIn('action="VIEW_AI_PATIENT_CONTEXT"', self.router_text)

    def test_voice_transcription_route_is_preserved(self):
        self.assertIn("async def transcribe_voice(", self.router_text)
        self.assertIn("transcribe_audio(", self.router_text)
        self.assertIn('router = APIRouter(prefix="/api/ai-assistant"', self.router_text)

    def test_phase4_manifest_tracks_only_the_integrated_router_hash(self):
        payload = json.loads(MANIFEST.read_text(encoding="utf-8"))
        rows = payload.get("sources", [])
        row = next((item for item in rows if item.get("source_id") == "assistant_router"), None)
        self.assertIsNotNone(row)
        normalized = self.router_text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").rstrip("\n")
        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        self.assertEqual(row.get("sha256_normalized"), digest)
        self.assertEqual(row.get("verification_basis"), "installed_local_full_sha256")

    def test_owner_release_does_not_modify_clinical_approval(self):
        release = json.loads((PROJECT_ROOT / "rag_phase4" / "config" / "app_help_release.json").read_text(encoding="utf-8"))
        approval = json.loads((PROJECT_ROOT / "rag_phase3" / "config" / "source_approval.json").read_text(encoding="utf-8"))
        self.assertTrue(release.get("review_complete"))
        self.assertEqual(release.get("scope"), "Application-help content only. This approval is not clinical source approval and does not unlock Phase 3 medical answers.")
        self.assertFalse(approval.get("review_complete"), "Integration must not approve medical sources.")

    def test_actual_phase4_owner_gate_accepts_current_reviewed_corpus(self):
        sys.path.insert(0, str(BACKEND))
        from rag_assistant_integration import _check_phase4_release
        ok, fingerprint, warnings = _check_phase4_release()
        self.assertTrue(ok, warnings)
        self.assertEqual(fingerprint, "84cce2b684a9a33257ff38dec9089e3c33b394b1cba779d92460961636628d78")


if __name__ == "__main__":
    unittest.main()

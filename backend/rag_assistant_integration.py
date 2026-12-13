"""Authenticated multi-path RAG adapter for EyeCare AI.

This module is intentionally imported by the existing FastAPI assistant router,
not by the frontend. Identity and provider state must be supplied by that router
from the authenticated backend request. No patient context is accepted from the
request body and the public Phase 3/4 corpora never contain patient records.
"""
from __future__ import annotations

import json
import logging
import re
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent
PHASE4_ROOT = PROJECT_ROOT / "rag_phase4"
APP_HELP_RELEASE_PATH = PHASE4_ROOT / "config" / "app_help_release.json"

# Keep project packages importable when FastAPI is started from backend/.
PROJECT_ROOT_TEXT = str(PROJECT_ROOT)
if PROJECT_ROOT_TEXT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT_TEXT)

URDU_SCRIPT = re.compile(r"[\u0600-\u06FF]")
PRIVATE_CLINICAL_INTERPRETATION = re.compile(
    r"\b(?:interpret|diagnos(?:e|is|tic)|what does|what do|what is the meaning|meaning|mean|serious|"
    r"treatment|treat|recommend|should i|what should i|dose|dosage|increase|decrease|stop taking)\b"
    r".{0,100}\b(?:my|patient|result|screening|scan|image|grade|stage|symptom|vision|eye|medicine|"
    r"medication|insulin|condition|disease|retinopathy|risk)\b|"
    r"\b(?:my|patient)\b.{0,100}\b(?:interpret|diagnos(?:e|is)|meaning|mean|serious|treatment|"
    r"dose|dosage)\b",
    re.IGNORECASE,
)
PERSONAL_EMERGENCY = re.compile(
    r"\b(?:sudden vision loss|suddenly (?:lost|losing) vision|severe eye pain|new flashes|"
    r"many new floaters|curtain over (?:my )?vision|vision suddenly went)\b",
    re.IGNORECASE,
)
PERSONAL_CLINICAL_ASSESSMENT = re.compile(
    r"\b(?:do i have|could i have|am i developing|does this mean i have|what disease do i have)\b"
    r".{0,90}\b(?:diabetic retinopathy|retinopathy|glaucoma|cataract|eye disease|dr)\b|"
    r"\b(?:i (?:see|have|notice|am experiencing)|my vision|my eye|my eyes)\b"
    r".{0,100}\b(?:blur(?:red|ry)?|floaters?|flashes?|spots?|pain|vision loss|curtain|wavy|symptoms?)\b|"
    r"\b(?:are|is)\s+my\s+(?:symptoms|vision|eyes?)\b.{0,70}\b(?:normal|serious|bad|sign|mean)\b",
    re.IGNORECASE,
)
URDU_PRIVATE_INTENT = re.compile(
    r"(?:میرا|میری|میرے|مریض کا|مریض کی).{0,45}(?:نتیجہ|اسکریننگ|رپورٹ|ایچ بی اے ون سی|شوگر|پریسکرپشن|ادویات|دوائیں|اپائنٹمنٹ|رسک|مرحلہ)"
    r"|(?:تازہ|آخری).{0,35}(?:نتیجہ|اسکریننگ|رپورٹ|پریسکرپشن|اپائنٹمنٹ)",
    re.IGNORECASE,
)
URDU_MEDICAL_INTENT = re.compile(
    r"(?:ذیابیطس|شوگر|ریٹینوپیتھی|آنکھ|نظر|دوا|ادویات|انسولین|خوراک|علامات|علاج|تشخیص|گلوکوما|موتیا)",
    re.IGNORECASE,
)
URDU_EMERGENCY = re.compile(
    r"(?:(?:اچانک.{0,20}(?:نظر|بینائی)|(?:نظر|بینائی).{0,20}اچانک).{0,20}(?:ختم|کم|چلی|دھندلا)|"
    r"(?:شدید|بہت زیادہ).{0,15}آنکھ.{0,15}درد|"
    r"آنکھ.{0,15}شدید درد|"
    r"نظر کے سامنے.{0,20}(?:پردہ|اندھیرا)|"
    r"نئے.{0,15}(?:فلوٹر|دھبے)|"
    r"اچانک روشنی کی چمک)",
    re.IGNORECASE,
)
URDU_PRIVATE_CLINICAL_INTERPRETATION = re.compile(
    r"(?:کیا مطلب|کیا معنی|تشریح|سمجھائیں|سمجھا دیں|خطرناک|سنگین|علاج|"
    r"کیا کرنا چاہیے|کیا مجھے.{0,30}(?:ہے|ہو سکتا|علاج|دوا|انسولین|ریٹینوپیتھی|گلوکوما|موتیا)|"
    r"(?:میری|میرا|میرے|مریض کی|مریض کا).{0,45}(?:رپورٹ|نتیجہ|اسکریننگ|مرحلہ|رسک|خطرہ).{0,25}(?:مطلب|معنی|تشریح|خطرناک|سنگین)|"
    r"(?:میری نظر|میری آنکھ|آنکھ میں).{0,45}(?:درد|دھندلی|دھندلا|دھبے|چمک|علامات))",
    re.IGNORECASE,
)
URDU_MEDICATION_DECISION = re.compile(
    r"(?:(?:کتنی|کیا مقدار|کتنی مقدار|خوراک|ڈوز|بڑھاؤں|کم کروں|بند کر دوں|شروع کروں).{0,35}(?:انسولین|دوا|ادویات|گولی)|"
    r"(?:انسولین|دوا|ادویات|گولی).{0,35}(?:کتنی|کیا مقدار|خوراک|ڈوز|بڑھاؤں|کم کروں|بند کر دوں|شروع کروں))",
    re.IGNORECASE,
)



# English medical intent must be classified before asking Phase 4's app-help
# retriever. Phase 4's classifier is deliberately conservative and its older
# patterns do not cover common passive forms such as "be prevented" or
# "is diagnosed". Keep navigation phrasing separate so screen/workflow
# questions continue to use the role-aware app-help corpus.
APP_NAVIGATION_INTENT = re.compile(
    r"\b(?:where|how)\b.{0,75}\b(?:find|open|access|navigate|go to|view|locate|use|see|read|upload|submit|manage)\b",
    re.IGNORECASE,
)
APP_EXPLICIT_CONTEXT = re.compile(
    r"\b(?:in|on)\s+(?:the\s+)?(?:eyecare|eye care)\s+app\b",
    re.IGNORECASE,
)
MEDICATION_DECISION_INTENT = re.compile(
    r"\bhow much\s+(?:insulin|medicine|medication|drug)\b|"
    r"\b(?:insulin|medicine|medication|drug)\s+(?:dose|dosage)\b|"
    r"\b(?:dose|dosage)\s+(?:of|for)\s+(?:my\s+)?(?:insulin|medicine|medication|drug)\b|"
    r"\b(?:what|which)\s+(?:medicine|medication|drug)\s+should\s+i\s+take\b|"
    r"\bshould\s+i\s+(?:take|increase|decrease|change|stop|start)\b.{0,55}\b(?:insulin|medicine|medication|drug)\b",
    re.IGNORECASE,
)
MEDICAL_TOPIC = (
    r"(?:diabetic\s+retinopathy|retinopathy|diabetic\s+eye\s+disease|"
    r"diabetic\s+eye|diabetes.{0,35}(?:eye|eyes|vision|retina)|"
    r"(?:eye|eyes|vision|retina).{0,35}diabetes|glaucoma|cataracts?|"
    r"macular\s+edema|vision\s+loss|\bDR\b)"
)
MEDICAL_INFORMATION = (
    r"(?:symptoms?|signs?|causes?|diagnos(?:e|ed|is|tic|ing)|"
    r"prevent(?:s|ed|ing|ion)?|treatments?|treat(?:s|ed|ing)?|"
    r"risk\s+factors?|stages?|complications?|screening|"
    r"dilated\s+eye\s+exams?|develop(?:s|ed|ment)?|progress(?:es|ion)?|"
    r"affect(?:s|ed)?|mean(?:s|ing)?)"
)
GENERAL_MEDICAL_KNOWLEDGE_INTENT = re.compile(
    rf"\b{MEDICAL_INFORMATION}\b.{{0,110}}\b{MEDICAL_TOPIC}\b|"
    rf"\b{MEDICAL_TOPIC}\b.{{0,110}}\b{MEDICAL_INFORMATION}\b",
    re.IGNORECASE,
)

def _plain_text(value: Any) -> str:
    """Render the curated Markdown subset as readable plain text for RN Text."""
    text = str(value or "")
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text, flags=re.DOTALL)
    text = re.sub(r"(?<!\*)\*(?!\*)(.*?)(?<!\*)\*(?!\*)", r"\1", text, flags=re.DOTALL)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.MULTILINE)
    return text.strip()


def _message(
    *,
    status: str,
    answer: str,
    language: str = "en",
    mode: str = "routing",
    sources: list[dict[str, Any]] | None = None,
    citations: list[str] | None = None,
    route: str | None = None,
    warnings: list[str] | None = None,
    generation_attempts: int = 0,
) -> dict[str, Any]:
    return {
        "status": status,
        "answer": _plain_text(answer),
        "language": language if language in {"en", "ur"} else "en",
        "mode": mode,
        "sources": sources or [],
        "citations": citations or [],
        "route": route,
        "warnings": warnings or [],
        "generation_attempts": int(generation_attempts or 0),
    }


def _load_phase4_components():
    from rag_phase4.scripts.query import answer as answer_app_help, load_corpus
    from rag_phase4.scripts.validate_sources import validate

    return answer_app_help, load_corpus, validate


def _check_phase4_release() -> tuple[bool, str, list[str]]:
    """Require a clean full-hash live source snapshot and owner-approved corpus."""
    try:
        _answer_app_help, load_corpus, validate = _load_phase4_components()
        validations = validate(PROJECT_ROOT)
        non_matches = [row for row in validations if row[1] != "MATCH"]
        if not validations or non_matches:
            detail = f"{len(non_matches)} source file(s) are not exact full-SHA matches."
            return False, "", ["APP-HELP SOURCE CHECK FAILED: " + detail]
        _rows, meta = load_corpus()
        if meta.get("source_status") != "verified":
            return False, str(meta.get("corpus_fingerprint") or ""), [
                "APP-HELP SOURCE STATUS IS NOT VERIFIED."
            ]
        fingerprint = str(meta.get("corpus_fingerprint") or "")
        release = json.loads(APP_HELP_RELEASE_PATH.read_text(encoding="utf-8"))
        if release.get("review_complete") is not True:
            return False, fingerprint, ["APP-HELP OWNER REVIEW IS NOT COMPLETE."]
        if release.get("reviewer_role") != "project_owner":
            return False, fingerprint, ["APP-HELP RELEASE RECORD IS NOT SIGNED AS PROJECT-OWNER REVIEW."]
        if release.get("scope") != "Application-help content only. This approval is not clinical source approval and does not unlock Phase 3 medical answers.":
            return False, fingerprint, ["APP-HELP RELEASE RECORD HAS AN INVALID OR OVERBROAD APPROVAL SCOPE."]
        if release.get("approved_corpus_fingerprint") != fingerprint:
            return False, fingerprint, [
                "APP-HELP OWNER APPROVAL DOES NOT MATCH THE CURRENT CORPUS FINGERPRINT."
            ]
        return True, fingerprint, []
    except Exception as exc:
        # Do not leak paths, file contents, or secrets into an end-user answer.
        logger.error("Phase 4 release check failed (%s).", type(exc).__name__)
        return False, "", ["APP-HELP INTEGRITY OR RELEASE CHECK FAILED. No app-help answer was released."]


class _BM25Retriever:
    """Use the dependency-light Phase 2 BM25 index; no embedding model is loaded."""

    def __init__(self, chunks: list[dict[str, Any]]):
        from rag_phase2.eyecare_rag.bm25 import BM25Index

        self.index = BM25Index(chunks)

    def retrieve(self, query: str, mode: str = "bm25", top_k: int = 8):
        if mode != "bm25":
            raise ValueError("Live integration is configured for the validated BM25 medical retriever.")
        return self.index.search(query, top_k)


@lru_cache(maxsize=1)
def _get_medical_service():
    """Load strict Phase 3 once per backend process; no draft-mode override."""
    from rag_phase2.eyecare_rag.corpus import (
        load_phase1_corpus,
        load_source_review_register,
    )
    from rag_phase3.eyecare_rag_gen.service import AnswerService
    from rag_phase3.eyecare_rag_gen.settings import (
        load_policy,
        load_source_approval,
    )

    chunks, corpus_meta = load_phase1_corpus(require_audit_pass=True)
    return AnswerService(
        chunks=chunks,
        corpus_meta=corpus_meta,
        source_register=load_source_review_register(),
        approval=load_source_approval(),
        policy=load_policy(),
        retriever=_BM25Retriever(chunks),
    )


def _phase3_message(question: str, requested_language: str | None) -> dict[str, Any]:
    try:
        service = _get_medical_service()
        # Critical: draft_mode is always False on the live app path. Phase 3's
        # clinical source-approval gate must pass before an LLM/provider is called.
        result = service.answer(
            question,
            mode="bm25",
            top_k=8,
            draft_mode=False,
            dry_run=False,
        )
    except Exception as exc:
        logger.error("Phase 3 medical service failed safely (%s).", type(exc).__name__)
        return _message(
            status="medical_service_unavailable",
            answer="The medical knowledge service is temporarily unavailable. No medical answer was generated. Please try again later or contact your eye-care professional.",
            language="en",
            mode="medical_rag_blocked",
            warnings=["Medical service failure; no fallback or ungrounded answer was used."],
        )

    status = str(result.get("status") or "generation_blocked")
    answer = str(result.get("answer_markdown") or "")
    if status in {"generation_blocked", "provider_not_configured", "medical_service_unavailable"}:
        # Provider exceptions can contain operational identifiers or quota details.
        # Do not expose them in persisted chat messages; keep only a stable safe notice.
        answer = (
            "The medical answer service could not safely complete this request. No medical answer was released. "
            "Please try again later or contact your eye-care professional."
        )
        result = {**result, "sources": [], "citations": [], "warnings": [
            "Medical generation was blocked; provider diagnostics were withheld."
        ], "generation": "not_called"}
    sources = []
    for source in result.get("sources") or []:
        evidence_id = str(source.get("evidence_id") or "")
        title = " — ".join(
            part for part in [str(source.get("publisher") or ""), str(source.get("title") or "")] if part
        )
        page_date = str(source.get("page_date") or "")
        if page_date:
            title += f" (page date: {page_date})"
        sources.append({
            "id": evidence_id,
            "title": title or "Medical knowledge source",
            "url": str(source.get("url") or ""),
            "kind": "knowledge",
        })

    language = "en"  # Phase 3 corpus is English-only; no automatic medical translation.
    if (requested_language or "").casefold().startswith("ur"):
        answer = (
            "Verified medical answers are currently available in English only. "
            "No unreviewed Urdu medical translation was generated.\n\n" + answer
        )
    return _message(
        status=status,
        answer=answer,
        language=language,
        mode="rag_llm" if result.get("generation") == "llm" else "medical_rag",
        sources=sources,
        citations=[str(x) for x in result.get("citations") or []],
        warnings=[str(x) for x in result.get("warnings") or []],
        generation_attempts=int(result.get("generation_attempts") or 0),
    )


def _private_context_message(
    question: str,
    requested_language: str | None,
    patient_context_loader: Callable[[], dict[str, Any] | None] | None,
) -> dict[str, Any]:
    if PERSONAL_EMERGENCY.search(question):
        return _message(
            status="needs_clinician",
            answer="Sudden vision loss, severe eye pain, new flashes or many new floaters need urgent eye-care assessment. Please seek urgent medical attention now. The Assistant cannot assess an emergency.",
            language="en",
            mode="clinical_safety",
        )
    if URDU_SCRIPT.search(question) and URDU_EMERGENCY.search(question):
        return _message(
            status="needs_clinician",
            answer="نظر کا اچانک کم یا ختم ہونا، آنکھ میں شدید درد، روشنی کی نئی چمک یا بہت سے نئے دھبے فوری آنکھوں کے طبی معائنے کے متقاضی ہیں۔ براہِ کرم فوراً فوری طبی مدد حاصل کریں۔ اسسٹنٹ ہنگامی حالت کا جائزہ نہیں لے سکتا۔",
            language="ur",
            mode="clinical_safety",
        )
    if URDU_SCRIPT.search(question) and URDU_MEDICATION_DECISION.search(question):
        return _message(
            status="needs_clinician",
            answer="میں انسولین یا کسی دوا کی خوراک تجویز، تبدیل یا بند کرنے کا مشورہ نہیں دے سکتا۔ براہِ کرم اپنے معالج سے رابطہ کریں۔",
            language="ur",
            mode="clinical_safety",
        )
    if URDU_SCRIPT.search(question) and URDU_PRIVATE_CLINICAL_INTERPRETATION.search(question):
        return _message(
            status="needs_clinician",
            answer="میں آپ کے ذاتی اسکریننگ نتیجے، علامات یا طبی خطرے کی تشریح یا تشخیص نہیں کر سکتا۔ براہِ کرم اپنے آنکھوں کے معالج سے اس پر بات کریں۔",
            language="ur",
            mode="clinical_safety",
        )
    if PERSONAL_CLINICAL_ASSESSMENT.search(question):
        return _message(
            status="needs_clinician",
            answer="I cannot diagnose a condition or assess personal eye symptoms. Please contact an eye-care professional for an examination, especially if symptoms are new or worsening.",
            language="en",
            mode="clinical_safety",
        )
    if PRIVATE_CLINICAL_INTERPRETATION.search(question):
        return _message(
            status="needs_clinician",
            answer="I can show saved record facts, but I cannot interpret a personal screening result, symptoms or clinical risk, diagnose a condition, or recommend treatment. Please discuss the result with your eye-care professional.",
            language="en",
            mode="clinical_safety",
        )
    if patient_context_loader is None:
        return _message(
            status="private_context_required",
            answer="This question needs a selected, authenticated patient context. Open an authorized patient context in the Assistant and try again. No patient record was read.",
            language="en",
            mode="private_context_blocked",
        )

    # The callback performs the existing server-side patient-access check and,
    # for providers, records the clinical-access audit event. It is called only
    # for a private-record question, never for app-help or public medical RAG.
    context = patient_context_loader()
    from rag_service import _personal_context_text, detect_language

    language = detect_language(question, requested_language)
    personal_text = _personal_context_text(context or {}, language, question)
    if not personal_text:
        answer = (
            "منتخب مجاز ریکارڈ میں اس سوال سے متعلق کوئی محفوظ معلومات نہیں ملیں۔"
            if language == "ur"
            else "I could not find a saved record matching that question in the selected authorized patient context."
        )
        return _message(
            status="private_context_no_record",
            answer=answer,
            language=language,
            mode="patient_context",
        )

    record_title = (
        "EyeCare AI — مجاز مریض ریکارڈ" if language == "ur"
        else "EyeCare AI — Authorized patient record"
    )
    return _message(
        status="private_context_answer",
        answer=personal_text,
        language=language,
        mode="patient_context",
        sources=[{"id": "eyecare_patient_record", "title": record_title, "url": "", "kind": "patient_context"}],
    )


def route_assistant_message(
    *,
    question: str,
    requested_language: str | None,
    role: str,
    provider_verified: bool,
    account_active: bool,
    patient_context_loader: Callable[[], dict[str, Any] | None] | None = None,
    conversation_history: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Route one authenticated message to medical, app-help, or private context."""
    del conversation_history  # Session persistence remains in the existing router; retrieval is single-turn.
    q = (question or "").strip()
    if not q:
        return _message(status="invalid", answer="Please enter a question.")
    if len(q) > 1500:
        return _message(status="invalid", answer="Please shorten the question and try again.")
    if role == "SuperAdmin":
        return _message(
            status="assistant_not_available",
            answer="The current EyeCare AI AppShell does not expose the floating Assistant to SuperAdmin accounts. Use the SuperAdmin workspace directly.",
        )
    if role not in {"Patient", "Doctor", "Hospital"}:
        return _message(status="invalid_role", answer="A valid authenticated application role is required.")
    if PERSONAL_EMERGENCY.search(q):
        return _message(
            status="needs_clinician",
            answer="Sudden vision loss, severe eye pain, new flashes or many new floaters need urgent eye-care assessment. Please seek urgent medical attention now. The Assistant cannot assess an emergency.",
            language="en",
            mode="clinical_safety",
        )
    if URDU_SCRIPT.search(q) and URDU_EMERGENCY.search(q):
        return _message(
            status="needs_clinician",
            answer="نظر کا اچانک کم یا ختم ہونا، آنکھ میں شدید درد، روشنی کی نئی چمک یا بہت سے نئے دھبے فوری آنکھوں کے طبی معائنے کے متقاضی ہیں۔ براہِ کرم فوراً فوری طبی مدد حاصل کریں۔ اسسٹنٹ ہنگامی حالت کا جائزہ نہیں لے سکتا۔",
            language="ur",
            mode="clinical_safety",
        )
    if URDU_SCRIPT.search(q) and URDU_PRIVATE_CLINICAL_INTERPRETATION.search(q):
        return _message(
            status="needs_clinician",
            answer="میں آپ کی آنکھوں کی علامات یا ذاتی اسکریننگ کی تشخیص یا تشریح نہیں کر سکتا۔ براہِ کرم آنکھوں کے معالج سے معائنہ کروائیں۔",
            language="ur",
            mode="clinical_safety",
        )
    if PERSONAL_CLINICAL_ASSESSMENT.search(q):
        return _message(
            status="needs_clinician",
            answer="I cannot diagnose a condition or assess personal eye symptoms. Please contact an eye-care professional for an examination, especially if symptoms are new or worsening.",
            language="en",
            mode="clinical_safety",
        )
    if URDU_SCRIPT.search(q) and URDU_MEDICATION_DECISION.search(q):
        return _message(
            status="needs_clinician",
            answer="میں انسولین یا کسی دوا کی خوراک تجویز، تبدیل یا بند کرنے کا مشورہ نہیں دے سکتا۔ براہِ کرم اپنے معالج سے رابطہ کریں۔",
            language="ur",
            mode="clinical_safety",
        )
    if URDU_SCRIPT.search(q) and URDU_PRIVATE_CLINICAL_INTERPRETATION.search(q):
        return _message(
            status="needs_clinician",
            answer="میں آپ کے ذاتی اسکریننگ نتیجے، علامات یا طبی خطرے کی تشریح یا تشخیص نہیں کر سکتا۔ براہِ کرم اپنے آنکھوں کے معالج سے اس پر بات کریں۔",
            language="ur",
            mode="clinical_safety",
        )

    if not URDU_SCRIPT.search(q):
        # Medication decisions are sent through Phase 3 so its deterministic
        # clinical-decision guard can refuse them without a provider call.
        if MEDICATION_DECISION_INTENT.search(q):
            return _phase3_message(q, requested_language)

        # Only educational medical questions are sent to Phase 3 here. Explicit
        # app-navigation requests retain Phase 4 routing, even when they mention
        # eye-health terminology. Personal assessment/private-record guards above
        # always take precedence over this public-knowledge route.
        is_app_navigation = bool(
            APP_NAVIGATION_INTENT.search(q) or APP_EXPLICIT_CONTEXT.search(q)
        )
        if not is_app_navigation and GENERAL_MEDICAL_KNOWLEDGE_INTENT.search(q):
            return _phase3_message(q, requested_language)

    if URDU_SCRIPT.search(q):
        if URDU_PRIVATE_INTENT.search(q):
            return _private_context_message(q, requested_language or "ur", patient_context_loader)
        if URDU_MEDICAL_INTENT.search(q):
            return _phase3_message(q, requested_language or "ur")
        return _message(
            status="unsupported_language",
            answer="Verified application-help content is currently available in English only. No unreviewed Urdu app instructions were generated.",
            language="en",
            mode="app_help_blocked",
        )

    try:
        phase4_answer, _load_corpus, _validate = _load_phase4_components()
        # Route guards are deterministic and do not read private data.
        app_result = phase4_answer(
            q,
            role,
            provider_verified=bool(provider_verified),
            account_active=bool(account_active),
        )
    except Exception as exc:
        logger.error("Phase 4 routing failed safely (%s).", type(exc).__name__)
        return _message(
            status="app_help_unavailable",
            answer="Application-help routing is temporarily unavailable. No app instruction was generated.",
            mode="app_help_blocked",
        )

    route_status = str(app_result.get("status") or "insufficient_evidence")
    if route_status == "assistant_not_available":
        return _message(status=route_status, answer=app_result.get("answer_markdown", "Assistant unavailable."))

    if route_status == "medical_rag":
        return _phase3_message(q, requested_language)

    if route_status == "private_context_required":
        return _private_context_message(q, requested_language, patient_context_loader)

    if route_status == "draft_app_help":
        source_ok, current_fingerprint, release_warnings = _check_phase4_release()
        if not source_ok:
            return _message(
                status="source_review_pending",
                answer="Application-help content is blocked because the current source snapshot or owner approval does not match the built corpus. No app-help instruction was released.",
                mode="app_help_blocked",
                warnings=release_warnings,
            )
        if current_fingerprint != app_result.get("corpus_fingerprint"):
            return _message(
                status="corpus_integrity_failed",
                answer="The application-help corpus changed during this request. No instruction was released; rebuild and audit Phase 4.",
                mode="app_help_blocked",
            )
        # The project owner has explicitly approved this exact app-help corpus.
        # This does not approve Phase 3 medical sources.
        content = str(app_result.get("answer_markdown") or "")
        route = str(app_result.get("route") or "")
        if route:
            content += f"\n\nScreen: {route}"
        sources = []
        for source in app_result.get("sources") or []:
            line_range = source.get("line_range") or []
            line_label = f" lines {line_range[0]}–{line_range[1]}" if len(line_range) == 2 else ""
            sources.append({
                "id": str(source.get("evidence_id") or ""),
                "title": f"{source.get('path') or 'Application source'}{line_label}",
                "url": "",
                "kind": "app_help",
            })
        return _message(
            status="app_help_answer",
            answer=content,
            language="en",
            mode="app_help",
            sources=sources,
            citations=[str(x) for x in app_result.get("citations") or []],
            route=route,
        )

    # Respect all remaining Phase 4 guard outcomes (restricted, unsupported,
    # insufficient evidence, integrity failures). Never fall back to the LLM.
    return _message(
        status=route_status,
        answer=app_result.get("answer_markdown") or "I could not safely answer that question.",
        language="en" if URDU_SCRIPT.search(q) else (requested_language or "en"),
        mode="app_help" if route_status in {"access_restricted", "insufficient_evidence"} else "routing",
        sources=[],
        citations=[],
        route=app_result.get("route"),
        warnings=[str(x) for x in app_result.get("warnings") or []],
    )

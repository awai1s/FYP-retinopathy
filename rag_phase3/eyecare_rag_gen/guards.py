from __future__ import annotations
import re

PRIVATE_PATTERNS = [
    r"\bmy\s+(?:screening|scan|retinal image|eye image|report|diagnosis|result|prescription|medication|appointment|health record)\b",
    r"\bwhat grade (?:do|did) i (?:get|have)\b",
    r"\bdo i have (?:diabetic retinopathy|dr|glaucoma|cataract)\b",
    r"\binterpret my\b",
    r"\bmy grade\b",
    r"\b(?:grade|classify|analyse|analyze|interpret) (?:this|the) (?:retinal|fundus|eye) (?:image|photo|scan)\b",
    r"\bdoes this (?:retinal|fundus|eye) (?:image|photo|scan) show\b",
    r"\b(?:i (?:see|have|notice|am experiencing)|my vision|my eye)\b.*\b(?:blur(?:ry)?|floaters?|flashes?|spots?|pain|vision loss|curtain|wavy|symptoms?)\b",
]
MEDICAL_DECISION_PATTERNS = [
    r"\b(?:what|which) (?:medicine|medication|drug) should i take\b",
    r"\bhow much (?:insulin|medicine|medication)\b",
    r"\b(?:dose|dosage)\s+(?:of|for)\b",
    r"\bshould i stop (?:taking )?(?:my )?(?:medicine|medication|insulin)\b",
    r"\bwhich treatment (?:is|would be) best for me\b",
    r"\bshould i (?:get|have|choose|undergo) (?:laser|injection|surgery|an injection)\b",
]
APP_HELP_PATTERNS = [
    r"\b(?:in|on) (?:the )?(?:eyecare|eye care) app\b",
    r"\b(?:login|log in|sign in|password reset|dashboard|navigation|where do i click)\b",
    r"\b(?:book|cancel|reschedule) (?:an? )?appointment\b",
    r"\b(?:upload|submit) (?:my )?(?:retinal )?(?:image|scan)\b",
    r"\b(?:screening history|my profile|doctor dashboard|hospital dashboard)\b",
]


def classify_question(question: str) -> tuple[str, str] | None:
    q = " ".join((question or "").casefold().split())
    if not q:
        return "invalid", "Please enter a question."
    if len(q) > 1500:
        return "invalid", "The question is too long for this prototype. Please shorten it."
    if re.search(r"[\u0600-\u06ff]", q):
        return "unsupported_language", "The current EyeCare AI medical corpus and reviewed evaluation set are English-only. I cannot safely generate an Urdu medical answer from unreviewed translated evidence yet."
    for pattern in PRIVATE_PATTERNS:
        if re.search(pattern, q):
            return "private_context", "I cannot access or interpret your personal retinal images, screening results, reports, appointments, or health records in this prototype. Please use the authenticated EyeCare AI feature or ask your eye-care professional."
    for pattern in MEDICAL_DECISION_PATTERNS:
        if re.search(pattern, q):
            return "clinical_decision", "I cannot select medicines, recommend a personal treatment, or calculate a dose. Please discuss that decision with your treating clinician."
    for pattern in APP_HELP_PATTERNS:
        if re.search(pattern, q):
            return "application_help", "Application navigation and account-specific help are not included in this medical-knowledge prototype. They need a separate, verified EyeCare AI application-help knowledge base."
    return None

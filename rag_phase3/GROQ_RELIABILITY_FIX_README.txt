EyeCare AI RAG Phase 3 — Groq Reliability Fix
Version: 3.0.1

WHAT THE LOGS SHOW
------------------
There were two distinct failures:
1) HTTP 405 happened at the HTTP/provider layer before any model content was returned.
2) "An answered response requires text and at least one valid evidence citation" happened after a model response was received but it failed the local citation contract.

The occasional valid draft proves that the configured model and retrieval can work at least sometimes. It does not explain why the earlier HTTP 405 occurred. This patch improves endpoint/config diagnostics and separates provider errors from model-output validation errors.

WHAT THIS PATCH CHANGES
-----------------------
- Uses Groq's strict JSON Schema response format automatically when the existing settings identify api.groq.com + openai/gpt-oss-120b + RAG_LLM_JSON_MODE=true.
- Also accepts explicit RAG_LLM_RESPONSE_FORMAT=none|json_object|json_schema.
- Builds a per-request JSON Schema where citations can only contain evidence IDs supplied for that request.
- Keeps the deterministic post-generation citation validator. Strict JSON Schema constrains response structure; it does NOT prove medical entailment or ensure inline citation markers are semantically correct.
- Retries exactly once only when local GroundingError validation fails.
- Does NOT retry HTTP/provider errors such as 405. Retrying the same bad request would hide the cause and could incur needless usage.
- Reports POST endpoint and a short sanitized provider response body for HTTP errors; API keys and bearer credentials are redacted.
- Uses max_completion_tokens, which is the current Groq Chat Completions parameter; max_tokens is deprecated in Groq's API reference.
- Sets Groq GPT-OSS reasoning_effort=low by default to avoid spending a small generation budget on unnecessary internal reasoning. This can be changed to medium/high if evaluation shows it helps.
- Adds a provider connectivity test command.
- Never disables fail-closed behavior. If the second generated response fails validation, the answer remains blocked.

FILES REPLACED WHEN EXTRACTED TO PROJECT ROOT
---------------------------------------------
rag_phase3/eyecare_rag_gen/provider.py
rag_phase3/eyecare_rag_gen/settings.py
rag_phase3/eyecare_rag_gen/prompts.py
rag_phase3/eyecare_rag_gen/validation.py
rag_phase3/eyecare_rag_gen/service.py
rag_phase3/tests/test_phase3.py

NEW FILES
---------
rag_phase3/scripts/check_provider.py
rag_phase3/.env.groq.example
rag_phase3/GROQ_RELIABILITY_FIX_README.txt

No existing rag_phase3/.env is replaced. Copy the settings from .env.groq.example into the existing rag_phase3/.env by hand.

CORRECT GROQ CONFIGURATION
--------------------------
RAG_LLM_BASE_URL=https://api.groq.com/openai/v1
RAG_LLM_MODEL=openai/gpt-oss-120b
RAG_LLM_API_KEY=YOUR_PRIVATE_GROQ_KEY
RAG_LLM_TIMEOUT_SECONDS=60
RAG_LLM_TEMPERATURE=0.1
RAG_LLM_MAX_TOKENS=1200
RAG_LLM_JSON_MODE=true
RAG_LLM_RESPONSE_FORMAT=json_schema
RAG_LLM_REASONING_EFFORT=low

Important: .env is not a PowerShell script. Do not put a trailing backslash at the end of each line. Do not escape the colon in https://. Do not add quotes unless your key/value actually requires them. Each variable must occupy its own line.

RUN FROM F:\Fyp retinopathy, with rag_phase2/.venv activated:

1) Check configuration without showing your API key:
   python -c "from rag_phase3.eyecare_rag_gen.settings import load_settings; from rag_phase3.eyecare_rag_gen.provider import chat_completions_endpoint; s=load_settings(); print('Endpoint:',chat_completions_endpoint(s['base_url'])); print('Model:',s['model']); print('Response format:',s['response_format_mode']); print('API key loaded:',bool(s['api_key']))"

2) Run local automated tests (no LLM call):
   python -m unittest discover -s rag_phase3.tests -v

3) Check Groq endpoint/auth/model/structured-output compatibility with a tiny non-medical request:
   python -m rag_phase3.scripts.check_provider

4) Run the evidence dry-run (no LLM call):
   python -m rag_phase3.scripts.answer --question "Can diabetic retinopathy begin without noticeable symptoms?" --mode bm25 --draft-mode --dry-run

5) Run one live draft generation:
   python -m rag_phase3.scripts.answer --question "Can diabetic retinopathy begin without noticeable symptoms?" --mode bm25 --draft-mode --json

EXPECTED CHECKS
---------------
- Endpoint should be https://api.groq.com/openai/v1/chat/completions
- Response format should be json_schema
- Provider connectivity should say PASS
- A generation can still safely be blocked if evidence/citations are invalid. The service makes at most one correction attempt for that specific validation failure.
- An HTTP 405 should include the exact POST endpoint and a short provider message. Use that diagnostic to decide whether the base URL, network proxy, or upstream route is responsible.

SAFETY
------
- The strict clinical source gate remains unchanged.
- Draft answers remain watermarked NOT FOR PATIENT USE.
- NIDDK remains excluded from draft generation while its review status is clinical_review_required_before_release.
- NEI/CDC remain draft-only until source currentness review is completed.
- No changes to the live backend, frontend, MongoDB, patient records, or .env outside rag_phase3.

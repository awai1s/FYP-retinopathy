from __future__ import annotations
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

PHASE3_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = PHASE3_ROOT.parent
ARTIFACTS = PHASE3_ROOT / "artifacts"


def _truthy(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).strip().casefold() in {"1", "true", "yes", "on"}


def _response_format_mode(base_url: str, model: str) -> str:
    explicit = os.getenv("RAG_LLM_RESPONSE_FORMAT", "").strip().casefold()
    if explicit:
        if explicit not in {"none", "json_object", "json_schema"}:
            raise ValueError("RAG_LLM_RESPONSE_FORMAT must be none, json_object, or json_schema.")
        return explicit
    # Backwards compatibility: the user's existing JSON_MODE=true config automatically
    # upgrades to strict JSON Schema for the specific Groq GPT-OSS 120B combination.
    if _truthy("RAG_LLM_JSON_MODE", "false"):
        try:
            host = urlsplit(base_url.strip()).netloc.casefold()
        except ValueError:
            host = ""
        if host == "api.groq.com" and model.strip() == "openai/gpt-oss-120b":
            return "json_schema"
        return "json_object"
    return "none"


def _reasoning_effort(base_url: str, model: str) -> str:
    explicit = os.getenv("RAG_LLM_REASONING_EFFORT", "").strip().casefold()
    if explicit:
        return explicit
    try:
        host = urlsplit(base_url.strip()).netloc.casefold()
    except ValueError:
        host = ""
    if host == "api.groq.com" and model.strip() == "openai/gpt-oss-120b":
        return "low"
    return ""


def load_settings() -> dict[str, Any]:
    # Load only the Phase 3 private config. Never read backend/.env automatically.
    try:
        from dotenv import load_dotenv
        load_dotenv(PHASE3_ROOT / ".env", override=False)
    except ImportError:
        pass

    def env_float(name: str, default: float) -> float:
        raw = os.getenv(name, "").strip()
        if not raw:
            return default
        try:
            return float(raw)
        except ValueError as exc:
            raise ValueError(f"{name} must be numeric.") from exc

    def env_int(name: str, default: int) -> int:
        raw = os.getenv(name, "").strip()
        if not raw:
            return default
        try:
            return int(raw)
        except ValueError as exc:
            raise ValueError(f"{name} must be an integer.") from exc

    base_url = os.getenv("RAG_LLM_BASE_URL", "").strip()
    model = os.getenv("RAG_LLM_MODEL", "").strip()
    legacy_json = _truthy("RAG_LLM_JSON_MODE", "false")
    return {
        "base_url": base_url,
        "model": model,
        "api_key": os.getenv("RAG_LLM_API_KEY", "").strip(),
        "timeout_seconds": env_int("RAG_LLM_TIMEOUT_SECONDS", 60),
        "temperature": env_float("RAG_LLM_TEMPERATURE", 0.1),
        "max_tokens": env_int("RAG_LLM_MAX_TOKENS", 1200),
        "json_mode": legacy_json,
        "response_format_mode": _response_format_mode(base_url, model),
        "reasoning_effort": _reasoning_effort(base_url, model),
        "use_max_completion_tokens": True,
    }


def load_policy() -> dict[str, Any]:
    path = PHASE3_ROOT / "config" / "generation_policy.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != "1.0":
        raise ValueError("Unsupported Phase 3 generation policy schema.")
    return data


def load_source_approval() -> dict[str, Any]:
    path = PHASE3_ROOT / "config" / "source_approval.json"
    if not path.is_file():
        return {
            "review_complete": False,
            "reviewer_role": "",
            "reviewed_on": "",
            "approved_source_ids": [],
            "approved_corpus_fingerprint": "",
        }
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("source_approval.json must contain a JSON object.")
    return data

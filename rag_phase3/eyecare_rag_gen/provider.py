from __future__ import annotations
from typing import Any
from urllib.parse import urlsplit, urlunsplit
import requests
import re


class ProviderError(RuntimeError):
    pass


def chat_completions_endpoint(base_url: str) -> str:
    value = (base_url or "").strip().rstrip("/")
    if not value:
        raise ProviderError("RAG_LLM_BASE_URL is not configured.")
    if "\\" in value:
        raise ProviderError(
            "RAG_LLM_BASE_URL contains a backslash. Use a normal URL such as "
            "https://api.groq.com/openai/v1 with no backslashes or line-continuation characters."
        )
    try:
        parts = urlsplit(value)
    except ValueError:
        raise ProviderError("RAG_LLM_BASE_URL is not a valid URL.") from None
    if parts.scheme not in {"https", "http"} or not parts.netloc or parts.query or parts.fragment:
        raise ProviderError("RAG_LLM_BASE_URL must be an HTTP(S) base URL without query or fragment text.")
    path = parts.path.rstrip("/")
    if path.endswith("/chat/completions"):
        final_path = path
    elif path.endswith("/v1"):
        final_path = path + "/chat/completions"
    else:
        final_path = path + "/v1/chat/completions"
    return urlunsplit((parts.scheme, parts.netloc, final_path, "", ""))


def _safe_error_detail(body: str, secret: str, limit: int = 600) -> str:
    text = (body or "").strip()
    if not text:
        return "No response body was provided."
    if secret:
        text = text.replace(secret, "[REDACTED]")
    text = re.sub(r"(?i)bearer\s+[^\s\"']+", "Bearer [REDACTED]", text)
    text = " ".join(text.split())
    return text[:limit]


class OpenAICompatibleClient:
    """Non-streaming Chat Completions client; no tools or browsing are enabled."""

    def __init__(self, settings: dict[str, Any], session: requests.Session | None = None):
        missing = [key for key in ("base_url", "model", "api_key") if not str(settings.get(key, "")).strip()]
        if missing:
            raise ProviderError(
                "Missing Phase 3 provider settings: " + ", ".join(missing)
                + ". Configure rag_phase3/.env locally."
            )
        self.endpoint = chat_completions_endpoint(str(settings["base_url"]))
        self.model = str(settings["model"]).strip()
        self.api_key = str(settings["api_key"]).strip()
        self.timeout = int(settings.get("timeout_seconds", 60))
        self.temperature = float(settings.get("temperature", 0.1))
        self.max_tokens = int(settings.get("max_tokens", 1200))
        mode = str(settings.get("response_format_mode", "")).strip().casefold()
        if not mode:
            mode = "json_object" if bool(settings.get("json_mode", False)) else "none"
        if mode not in {"none", "json_object", "json_schema"}:
            raise ProviderError("RAG_LLM_RESPONSE_FORMAT must be none, json_object, or json_schema.")
        self.response_format_mode = mode
        self.use_max_completion_tokens = bool(settings.get("use_max_completion_tokens", True))
        self.reasoning_effort = str(settings.get("reasoning_effort", "")).strip().casefold()
        if self.reasoning_effort and self.reasoning_effort not in {"low", "medium", "high"}:
            raise ProviderError("RAG_LLM_REASONING_EFFORT must be low, medium, or high for GPT-OSS on Groq.")
        self.session = session or requests.Session()

    def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        response_schema: dict[str, Any] | None = None,
    ) -> str:
        token_field = "max_completion_tokens" if self.use_max_completion_tokens else "max_tokens"
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": self.temperature,
            token_field: self.max_tokens,
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        if self.response_format_mode == "json_object":
            payload["response_format"] = {"type": "json_object"}
        elif self.response_format_mode == "json_schema":
            if not isinstance(response_schema, dict) or not response_schema:
                raise ProviderError(
                    "JSON Schema mode requires a response schema. The generation service should supply one."
                )
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "eyecare_rag_answer",
                    "strict": True,
                    "schema": response_schema,
                },
            }
        try:
            response = self.session.post(
                self.endpoint,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise ProviderError(
                f"Could not reach the configured LLM provider ({type(exc).__name__}). "
                f"POST endpoint: {self.endpoint}. Check connectivity and provider settings."
            ) from None
        if response.status_code >= 400:
            detail = _safe_error_detail(getattr(response, "text", ""), self.api_key)
            raise ProviderError(
                f"LLM provider returned HTTP {response.status_code} for POST {self.endpoint}. "
                f"Provider detail: {detail}"
            )
        try:
            data = response.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise ProviderError(
                "Provider response did not match the expected Chat Completions response shape."
            ) from None
        if not isinstance(content, str) or not content.strip():
            raise ProviderError(
                "Provider returned an empty or non-text assistant response. Check finish_reason, output limit, and model behavior."
            )
        return content

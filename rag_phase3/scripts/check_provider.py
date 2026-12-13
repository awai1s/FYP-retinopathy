from __future__ import annotations
import json
import sys

from rag_phase3.eyecare_rag_gen.provider import OpenAICompatibleClient, ProviderError
from rag_phase3.eyecare_rag_gen.settings import load_settings


def main() -> int:
    try:
        settings = load_settings()
        client = OpenAICompatibleClient(settings)
        print("Provider configuration:")
        print(f"  POST endpoint: {client.endpoint}")
        print(f"  Model: {client.model}")
        print(f"  Response format: {client.response_format_mode}")
        print(f"  API key configured: {bool(client.api_key)}")
        print("Sending a minimal connectivity test (no medical question or patient data)...")
        schema = {
            "type": "object",
            "properties": {"connection_test": {"type": "string", "enum": ["ok"]}},
            "required": ["connection_test"],
            "additionalProperties": False,
        }
        raw = client.complete(
            "Return the required JSON object exactly. Do not add any other text.",
            'Return {"connection_test":"ok"}.',
            response_schema=schema,
        )
        data = json.loads(raw)
        if data.get("connection_test") != "ok":
            print("Provider responded, but the connectivity payload was unexpected.")
            print("Raw output is intentionally not printed.")
            return 1
        print("PROVIDER CONNECTION: PASS")
        print("Chat Completions POST succeeded and the response format was accepted.")
        return 0
    except (ProviderError, ValueError, json.JSONDecodeError) as exc:
        print(f"PROVIDER CONNECTION: FAIL\n{exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"PROVIDER CONNECTION: FAIL ({type(exc).__name__})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

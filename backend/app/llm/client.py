from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request

from backend.app.infrastructure.errors import (
    InvalidModelOutputError,
    ModelExecutionError,
    ModelKeyRejectedError,
    ModelRateLimitedError,
    ModelTimeoutError,
)

OPENROUTER_URL = "https://openrouter.ai/api/v1"


class ModelClient:
    def __init__(
        self,
        api_key: str,
        model: str,
        timeout_seconds: float,
        base_url: str = OPENROUTER_URL,
    ):
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.base_url = base_url.rstrip("/")

    def complete(self, messages: list[dict], response_schema: dict) -> dict:
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "messages": messages,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "response",
                    "strict": True,
                    "schema": response_schema,
                },
            },
        }
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        raw_response = None
        for attempt in range(3):
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                    raw_response = resp.read().decode("utf-8")
                    break
            except urllib.error.HTTPError as e:
                if e.code == 401:
                    raise ModelKeyRejectedError("API key rejected.") from None
                if e.code == 429:
                    retry_after = e.headers.get("Retry-After") if e.headers else None
                    raise ModelRateLimitedError(
                        "Rate limited.",
                        retry_after=float(retry_after) if retry_after and retry_after.isdigit() else None,
                    ) from None
                if e.code >= 500 and attempt < 2:
                    time.sleep(0.3)
                    continue
                raise ModelExecutionError(f"Model HTTP error {e.code}") from None
            except (TimeoutError, socket.timeout):
                raise ModelTimeoutError("Model request timed out.") from None
            except urllib.error.URLError as e:
                if isinstance(e.reason, (TimeoutError, socket.timeout)):
                    raise ModelTimeoutError("Model request timed out.") from None
                if attempt < 2:
                    time.sleep(0.3)
                    continue
                raise ModelExecutionError("Network error while calling model.") from None

        try:
            parsed_outer = json.loads(raw_response or "")
            content = parsed_outer["choices"][0]["message"]["content"]
            result = json.loads(content)
        except Exception:
            raise InvalidModelOutputError("Model output was not valid JSON.") from None

        if not isinstance(result, dict):
            raise InvalidModelOutputError("Model output must be a JSON object.")

        required_fields = response_schema.get("required", [])
        if any(field not in result for field in required_fields):
            raise InvalidModelOutputError("Model output missed required fields.")

        return result
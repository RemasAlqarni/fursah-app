from __future__ import annotations

import json
import socket
import sys
import time
import urllib.error
import urllib.request
from typing import Any


def _get_error_classes():
    mod = sys.modules.get("app.infrastructure.errors")
    if mod is None:
        from ..infrastructure import errors as mod
    return (
        mod.InvalidModelOutputError,
        mod.ModelExecutionError,
        mod.ModelKeyRejectedError,
        mod.ModelRateLimitedError,
        mod.ModelTimeoutError,
    )


def _matches_json_type(value: Any, expected_type: str) -> bool:
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "object":
        return isinstance(value, dict)
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "null":
        return value is None
    return True


def _validate_against_schema(data: Any, schema: dict[str, Any] | None, invalid_output_cls: type[Exception]) -> None:
    if not isinstance(schema, dict):
        return
    expected_type = schema.get("type")
    if expected_type and not _matches_json_type(data, expected_type):
        raise invalid_output_cls("Model output did not match schema type.")

    if isinstance(data, dict):
        required = schema.get("required") or []
        if any(field not in data for field in required):
            raise invalid_output_cls("Model output missed required fields.")

        props = schema.get("properties") or {}
        if schema.get("additionalProperties") is False:
            extra_keys = set(data.keys()) - set(props.keys())
            if extra_keys:
                raise invalid_output_cls("Model output contained unexpected fields.")

        for key, prop_schema in props.items():
            if key in data and data[key] is not None:
                _validate_against_schema(data[key], prop_schema, invalid_output_cls)


class ModelClient:
    def __init__(
        self,
        api_key: str,
        model: str,
        timeout_seconds: float = 30.0,
        base_url: str = "https://openrouter.ai/api/v1",
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.base_url = base_url.rstrip("/")

    def complete(self, messages: list[dict], response_schema: dict) -> dict:
        (
            InvalidModelOutputError,
            ModelExecutionError,
            ModelKeyRejectedError,
            ModelRateLimitedError,
            ModelTimeoutError,
        ) = _get_error_classes()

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

        _validate_against_schema(result, response_schema, InvalidModelOutputError)
        return result
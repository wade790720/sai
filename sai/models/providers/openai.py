"""OpenAI Responses API adapter (httpx — no SDK objects leak to Core).

COMPATIBILITY: Local Ollama and legacy cloud_openai_compatible still use
Chat Completions via OpenAICompatibleProvider. This provider is the modern
OpenAI cloud path (Responses API).
"""

from __future__ import annotations

import time
from typing import Any, Optional

import httpx

from sai.models.base import ModelProvider
from sai.models.schema import (
    Capability,
    ModelRequest,
    ModelResponse,
    ProviderErrorCode,
    is_truncated_finish,
)
from sai.models.secrets import get_api_key, redact

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-5.6-terra"
DEFAULT_HEALTH_MODEL = "gpt-5.6-luna"
DEFAULT_HIGH_MODEL = "gpt-5.6-sol"  # documented optional alias — not auto-selected
SMOKE_PROMPT = "Reply with exactly: SAI_OK"


class OpenAIProvider(ModelProvider):
    name = "openai"
    capabilities = {
        Capability.GENERAL.value,
        Capability.REASONING.value,
        Capability.CODING.value,
        Capability.KNOWLEDGE_EXTRACTION.value,
        Capability.FAST.value,
        Capability.VISUAL_DESIGN.value,
    }

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        *,
        health_model: Optional[str] = None,
        api_key_env: str = "OPENAI_API_KEY",
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 60.0,
        enabled: bool = True,
        api_key: Optional[str] = None,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.model = model
        self.health_model = health_model or DEFAULT_HEALTH_MODEL
        self.api_key_env = api_key_env
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._enabled = enabled
        self._api_key_override = api_key
        self._transport = transport

    def enabled(self) -> bool:
        return self._enabled

    def _resolve_key(self) -> Optional[str]:
        if self._api_key_override is not None:
            key = self._api_key_override.strip()
            return key or None
        return get_api_key(self.api_key_env)

    def configured(self) -> bool:
        return self._resolve_key() is not None

    def available(self) -> bool:
        return self._enabled and self.configured()

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=self.timeout, transport=self._transport)

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        req = ModelRequest(
            prompt=prompt,
            system=kwargs.get("system"),
            temperature=kwargs.get("temperature"),
            max_tokens=kwargs.get("max_tokens", 256),
        )
        return self.generate_request(req, model=kwargs.get("model"))

    def generate_request(self, request: ModelRequest, **kwargs: Any) -> ModelResponse:
        key = self._resolve_key()
        model = kwargs.get("model") or self.model
        if not self._enabled:
            return ModelResponse(
                text="",
                provider=self.name,
                model=model,
                status="error",
                error="provider disabled",
                error_code=ProviderErrorCode.NOT_CONFIGURED.value,
            )
        if not key:
            return ModelResponse(
                text="",
                provider=self.name,
                model=model,
                status="not_configured",
                error="OPENAI_API_KEY not set",
                error_code=ProviderErrorCode.NOT_CONFIGURED.value,
            )

        # Responses API — input may be a string or structured messages
        input_payload: Any
        if request.system:
            input_payload = [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.prompt},
            ]
        else:
            input_payload = request.prompt

        body: dict[str, Any] = {
            "model": model,
            "input": input_payload,
        }
        if request.max_tokens is not None:
            body["max_output_tokens"] = int(request.max_tokens)
        if request.temperature is not None:
            body["temperature"] = request.temperature

        started = time.perf_counter()
        try:
            with self._client() as client:
                r = client.post(
                    f"{self.base_url}/responses",
                    headers={
                        "Authorization": f"Bearer {key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
            latency = (time.perf_counter() - started) * 1000
            return self._normalize_http(r, model=model, latency_ms=latency)
        except httpx.TimeoutException:
            return ModelResponse(
                text="",
                provider=self.name,
                model=model,
                status="error",
                error="request timed out",
                error_code=ProviderErrorCode.TIMEOUT.value,
                latency_ms=(time.perf_counter() - started) * 1000,
            )
        except httpx.HTTPError as exc:
            return ModelResponse(
                text="",
                provider=self.name,
                model=model,
                status="error",
                error=redact(str(exc)),
                error_code=ProviderErrorCode.NETWORK.value,
                latency_ms=(time.perf_counter() - started) * 1000,
            )
        except Exception as exc:  # noqa: BLE001
            return ModelResponse(
                text="",
                provider=self.name,
                model=model,
                status="error",
                error=redact(str(exc)),
                error_code=ProviderErrorCode.UNKNOWN.value,
                latency_ms=(time.perf_counter() - started) * 1000,
            )

    def _normalize_http(self, r: httpx.Response, *, model: str, latency_ms: float) -> ModelResponse:
        if r.status_code in (401, 403):
            return ModelResponse(
                text="",
                provider=self.name,
                model=model,
                status="error",
                error="authentication failed",
                error_code=ProviderErrorCode.AUTH_FAILED.value,
                latency_ms=latency_ms,
            )
        if r.status_code == 404:
            return ModelResponse(
                text="",
                provider=self.name,
                model=model,
                status="error",
                error="invalid model or endpoint",
                error_code=ProviderErrorCode.INVALID_MODEL.value,
                latency_ms=latency_ms,
            )
        if r.status_code == 429:
            # Distinguish quota exhaustion from transient rate limits when possible
            code = ProviderErrorCode.RATE_LIMITED
            msg = "rate limited"
            try:
                payload = r.json()
                err = payload.get("error") or {}
                err_code = str(err.get("code") or err.get("type") or "").lower()
                err_msg = str(err.get("message") or "").lower()
                if (
                    "insufficient_quota" in err_code
                    or "credit_balance" in err_code
                    or "quota" in err_msg
                    or "credit" in err_msg
                ):
                    code = ProviderErrorCode.PROVIDER_ERROR
                    msg = redact(str(err.get("message") or "insufficient quota / credits"))
            except Exception:  # noqa: BLE001
                pass
            return ModelResponse(
                text="",
                provider=self.name,
                model=model,
                status="error",
                error=msg,
                error_code=code.value,
                latency_ms=latency_ms,
            )
        if r.status_code >= 400:
            code = ProviderErrorCode.PROVIDER_ERROR
            msg = redact(r.text[:300])
            try:
                payload = r.json()
                err = payload.get("error") or {}
                msg = redact(str(err.get("message") or msg))
                err_type = str(err.get("type") or err.get("code") or "").lower()
                lower = msg.lower()
                # Parameter rejection is not an unknown model id
                if "unsupported parameter" in lower or "not supported with this model" in lower:
                    code = ProviderErrorCode.PROVIDER_ERROR
                elif "model" in err_type or ("model" in lower and "not found" in lower):
                    code = ProviderErrorCode.INVALID_MODEL
            except Exception:  # noqa: BLE001
                pass
            return ModelResponse(
                text="",
                provider=self.name,
                model=model,
                status="error",
                error=msg or f"HTTP {r.status_code}",
                error_code=code.value,
                latency_ms=latency_ms,
            )

        data = r.json()
        text = _extract_responses_text(data)
        usage = data.get("usage")
        # REALUSE-CORR-001: the Responses API reports a cut-off as
        # status="incomplete" with incomplete_details.reason="max_output_tokens",
        # rather than a finish_reason. Normalize it to the same vocabulary so
        # the runtime sees one concept regardless of provider.
        finish_reason = None
        if data.get("status") == "incomplete":
            finish_reason = (data.get("incomplete_details") or {}).get("reason")
            if finish_reason == "max_output_tokens":
                finish_reason = "length"
        elif data.get("status") == "completed":
            finish_reason = "stop"
        return ModelResponse(
            text=text,
            provider=self.name,
            model=data.get("model") or model,
            mock=False,
            status="ok",
            latency_ms=latency_ms,
            usage=usage if isinstance(usage, dict) else None,
            finish_reason=finish_reason,
            truncated=is_truncated_finish(finish_reason),
            metadata={"api": "openai.responses", "id": data.get("id")},
        )

    def smoke_check(self) -> ModelResponse:
        """Minimal live health check using health_model (not main model).

        Omit temperature — some OpenAI models (e.g. gpt-5.6-luna) reject it.
        """
        return self.generate_request(
            ModelRequest(prompt=SMOKE_PROMPT, max_tokens=16),
            model=self.health_model,
        )


def _extract_responses_text(data: dict[str, Any]) -> str:
    """Pull assistant text from OpenAI Responses API payload."""
    if isinstance(data.get("output_text"), str) and data["output_text"].strip():
        return data["output_text"].strip()

    chunks: list[str] = []
    for item in data.get("output") or []:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "message":
            for part in item.get("content") or []:
                if not isinstance(part, dict):
                    continue
                if part.get("type") in {"output_text", "text"} and part.get("text"):
                    chunks.append(str(part["text"]))
        elif item.get("type") == "output_text" and item.get("text"):
            chunks.append(str(item["text"]))
    return "".join(chunks).strip()

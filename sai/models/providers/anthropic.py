"""Anthropic Messages API adapter (httpx: no SDK objects leak to Core)."""

from __future__ import annotations

import time
from typing import Any, ClassVar

import httpx

from sai.models.base import ModelProvider, http_client
from sai.models.errors import http_error_response, transport_code
from sai.models.schema import (
    Capability,
    ModelRequest,
    ModelResponse,
    ProviderErrorCode,
    is_truncated_finish,
)
from sai.models.secrets import get_api_key, redact

ANTHROPIC_API_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
DEFAULT_MODEL = "claude-sonnet-5"
DEFAULT_HEALTH_MODEL = "claude-haiku-4-5-20251001"
SMOKE_PROMPT = "Reply with exactly: SAI_OK"


class AnthropicProvider(ModelProvider):
    name = "anthropic"
    capabilities: ClassVar[set[str]] = {
        Capability.GENERAL.value,
        Capability.REASONING.value,
        Capability.CODING.value,
        Capability.KNOWLEDGE_EXTRACTION.value,
        Capability.VISUAL_DESIGN.value,
    }

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        *,
        health_model: str | None = None,
        api_key_env: str = "ANTHROPIC_API_KEY",
        timeout: float = 60.0,
        enabled: bool = True,
        api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model
        self.health_model = health_model or DEFAULT_HEALTH_MODEL
        self.api_key_env = api_key_env
        self.timeout = timeout
        self._enabled = enabled
        self._api_key_override = api_key
        self._transport = transport

    def enabled(self) -> bool:
        return self._enabled

    def _resolve_key(self) -> str | None:
        if self._api_key_override is not None:
            key = self._api_key_override.strip()
            return key or None
        return get_api_key(self.api_key_env)

    def configured(self) -> bool:
        return self._resolve_key() is not None

    def available(self) -> bool:
        return self._enabled and self.configured()

    def _client(self, timeout: float | None = None) -> httpx.Client:
        return http_client(
            ANTHROPIC_API_URL,
            timeout=self.timeout if timeout is None else timeout,
            transport=self._transport,
        )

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
        if request.images:
            # RUNTIME-CHAT-003C: this adapter does not send images (yet); refuse
            # rather than answer as if it had seen them.
            return ModelResponse(text="", provider=self.name, model=model, status="error",
                                 error="this adapter cannot send images",
                                 error_code=ProviderErrorCode.VISION_UNSUPPORTED.value)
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
                error="ANTHROPIC_API_KEY not set",
                error_code=ProviderErrorCode.NOT_CONFIGURED.value,
            )

        body: dict[str, Any] = {
            "model": model,
            "max_tokens": int(request.max_tokens or 256),
            "messages": [{"role": "user", "content": request.prompt}],
        }
        if request.system:
            body["system"] = request.system
        if request.temperature is not None:
            body["temperature"] = request.temperature

        started = time.perf_counter()
        call_timeout = kwargs.get("timeout")
        try:
            override = float(call_timeout) if call_timeout is not None else None
        except (TypeError, ValueError):
            override = None
        try:
            with self._client(override) as client:
                r = client.post(
                    ANTHROPIC_API_URL,
                    headers={
                        "x-api-key": key,
                        "anthropic-version": ANTHROPIC_VERSION,
                        "content-type": "application/json",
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
                error_code=transport_code(exc).value,
                latency_ms=(time.perf_counter() - started) * 1000,
            )
        except Exception as exc:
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
        if r.status_code >= 400:
            return http_error_response(r, provider=self.name, model=model, latency_ms=latency_ms)

        data = r.json()
        text_parts: list[str] = []
        for block in data.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "text":
                text_parts.append(str(block.get("text") or ""))
        text = "".join(text_parts).strip()
        usage = data.get("usage")
        # REALUSE-CORR-001: Anthropic names the same condition "max_tokens";
        # is_truncated_finish normalizes both vocabularies.
        finish_reason = data.get("stop_reason")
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
            metadata={"api": "anthropic.messages", "id": data.get("id")},
        )

    def smoke_check(self) -> ModelResponse:
        """Minimal live health check using health_model (not main model)."""
        return self.generate_request(
            ModelRequest(prompt=SMOKE_PROMPT, max_tokens=16),
            model=self.health_model,
        )

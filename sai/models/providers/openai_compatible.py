"""OpenAI-compatible HTTP provider (local Ollama / legacy Chat Completions).

COMPATIBILITY NOTE (RUNTIME-001):
  Local endpoints and the legacy `cloud_openai_compatible` config still use
  `/chat/completions`. The first-class `openai` provider uses the Responses API.
"""

from __future__ import annotations

from typing import Any, Optional

import httpx

from sai.models.base import ModelProvider
from sai.models.schema import Capability, ModelResponse, ProviderErrorCode, is_truncated_finish
from sai.models.secrets import redact


class OpenAICompatibleProvider(ModelProvider):
    capabilities = {
        Capability.GENERAL.value,
        Capability.FAST.value,
        Capability.CODING.value,
    }

    def __init__(
        self,
        name: str,
        base_url: str,
        model: str,
        api_key: str = "ollama",
        timeout: float = 30.0,
        *,
        enabled: bool = True,
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self._enabled = enabled

    def enabled(self) -> bool:
        return self._enabled

    def configured(self) -> bool:
        return bool(self.api_key)

    def available(self) -> bool:
        if not self._enabled or not self.configured():
            return False
        try:
            with httpx.Client(timeout=2.0) as client:
                for path in ("/models", ""):
                    try:
                        r = client.get(
                            f"{self.base_url}{path}",
                            headers={"Authorization": f"Bearer {self.api_key}"},
                        )
                        if r.status_code < 500:
                            return True
                    except Exception:
                        continue
            return False
        except Exception:
            return False

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        import time

        # AUDIT-CORR-001 F12: ModelRequest.system and .max_tokens arrive here
        # as kwargs from base.generate_request, and this adapter used to drop
        # both on the floor. Since it backs Qwen/Kimi/Llama/local, providers
        # were not interchangeable: the same normalized request produced a
        # systemless, unbounded call on those and a correct one on OpenAI.
        system = kwargs.get("system")
        messages: list[dict[str, Any]] = []
        if system:
            # A real system role — never folded into the user turn, which
            # changes how every one of these models weights the instruction.
            messages.append({"role": "system", "content": str(system)})
        messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {
            "model": kwargs.get("model", self.model),
            "messages": messages,
            "temperature": kwargs.get("temperature", 0.2),
        }
        max_tokens = kwargs.get("max_tokens")
        if max_tokens is not None:
            payload["max_tokens"] = int(max_tokens)

        # Injectable transport so the payload contract is testable offline.
        client_factory = kwargs.get("http_client_factory") or httpx.Client

        started = time.perf_counter()
        try:
            with client_factory(timeout=self.timeout) as client:
                r = client.post(
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                latency = (time.perf_counter() - started) * 1000
                if r.status_code in (401, 403):
                    detail = "authentication failed"
                    try:
                        err = r.json().get("error") or {}
                        if isinstance(err, dict) and err.get("message"):
                            detail = redact(str(err["message"]))
                        elif isinstance(err, str):
                            detail = redact(err)
                    except Exception:
                        pass
                    return ModelResponse(
                        text="",
                        provider=self.name,
                        model=self.model,
                        status="error",
                        error=detail,
                        error_code=ProviderErrorCode.AUTH_FAILED.value,
                        latency_ms=latency,
                    )
                if r.status_code == 404:
                    return ModelResponse(
                        text="",
                        provider=self.name,
                        model=self.model,
                        status="error",
                        error="invalid model or endpoint",
                        error_code=ProviderErrorCode.INVALID_MODEL.value,
                        latency_ms=latency,
                    )
                r.raise_for_status()
                data = r.json()
                choice = (data.get("choices") or [{}])[0]
                text = choice.get("message", {}).get("content") or ""
                # REALUSE-CORR-001: finish_reason sits right here and used to be
                # discarded, so an answer the model was cut off mid-sentence
                # reached the user looking exactly like a finished one.
                finish_reason = choice.get("finish_reason")
                return ModelResponse(
                    text=text,
                    provider=self.name,
                    model=self.model,
                    mock=False,
                    status="ok",
                    latency_ms=latency,
                    usage=data.get("usage"),
                    finish_reason=finish_reason,
                    truncated=is_truncated_finish(finish_reason),
                    metadata={"api": "chat.completions"},
                )
        except httpx.TimeoutException:
            return ModelResponse(
                text="",
                provider=self.name,
                model=self.model,
                status="error",
                error="request timed out",
                error_code=ProviderErrorCode.TIMEOUT.value,
                latency_ms=(time.perf_counter() - started) * 1000,
            )
        except httpx.HTTPError as exc:
            return ModelResponse(
                text="",
                provider=self.name,
                model=self.model,
                status="error",
                error=redact(str(exc)),
                error_code=ProviderErrorCode.NETWORK.value,
                latency_ms=(time.perf_counter() - started) * 1000,
            )
        except Exception as exc:  # noqa: BLE001
            return ModelResponse(
                text="",
                provider=self.name,
                model=self.model,
                status="error",
                error=redact(str(exc)),
                error_code=ProviderErrorCode.UNKNOWN.value,
                latency_ms=(time.perf_counter() - started) * 1000,
            )

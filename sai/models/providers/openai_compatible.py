"""OpenAI-compatible HTTP provider (local Ollama / legacy Chat Completions).

COMPATIBILITY NOTE (RUNTIME-001):
  Local endpoints and the legacy `cloud_openai_compatible` config still use
  `/chat/completions`. The first-class `openai` provider uses the Responses API.
"""

from __future__ import annotations

from typing import Any, Optional

import httpx

from sai.models.base import ModelProvider
from sai.models.errors import http_error_response
from sai.models.schema import Capability, ModelResponse, ProviderErrorCode, is_truncated_finish
from sai.models.secrets import redact


#: Request fields a caller may add through ModelRequest.metadata.extra_body.
#: response_format is only the JSON-object mode. Any other value is dropped.
EXTRA_BODY_ALLOWED = frozenset({"enable_thinking", "response_format"})
_JSON_OBJECT = {"type": "json_object"}
#: PROVIDERS-FREE-TIER-001: the provider refused this KEY before answering, so the
#: next key of the same provider may answer. TIMEOUT / NETWORK / PROVIDER_ERROR never
#: rotate: the request may already have been served (JOB-RETRY-TIMEOUT-001).
KEY_ROTATE = frozenset({
    ProviderErrorCode.QUOTA_EXHAUSTED.value,
    ProviderErrorCode.RATE_LIMITED.value,
})


class OpenAICompatibleProvider(ModelProvider):
    # Chat Completions content parts (image_url data URIs). Whether a given
    # MODEL can see them is declared per model (config vision_models), never
    # assumed from this flag.
    supports_images = True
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
        api_keys: Optional[list[str]] = None,
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.model = model
        # PROVIDERS-FREE-TIER-001: every key of this provider, in order. The
        # first key that last answered is tried first (sticky across calls).
        # An explicit api_keys list wins even when empty (no key = not configured).
        self._keys: list[str] = [k for k in api_keys if k] if api_keys is not None else ([api_key] if api_key else [])
        self._key_index = 0
        self.timeout = timeout
        self._enabled = enabled

    @property
    def api_key(self) -> str:
        return self._keys[self._key_index] if self._keys else ""

    @api_key.setter
    def api_key(self, value: str) -> None:
        self._keys = [value] if value else []
        self._key_index = 0

    @property
    def key_count(self) -> int:
        return len(self._keys)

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
        """One call, rotating keys on a refusal-before-answer (KEY_ROTATE) only."""
        n = max(1, len(self._keys))
        start = self._key_index
        response: Optional[ModelResponse] = None
        for step in range(n):
            index = (start + step) % n
            response = self._generate_once(prompt, self._keys[index] if self._keys else "", **kwargs)
            if response.error_code not in KEY_ROTATE:
                if response.status == "ok":
                    self._key_index = index
                break
        assert response is not None
        if step:
            # Which key slot answered is not a secret; the key itself never leaves here.
            response.metadata = {**(response.metadata or {}), "key_rotations": step}
        return response

    def _generate_once(self, prompt: str, api_key: str, **kwargs: Any) -> ModelResponse:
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
        images = kwargs.get("images") or []
        if images:
            import base64

            parts: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
            for img in images:
                url = f"data:{img.mime};base64," + base64.b64encode(img.data).decode("ascii")
                parts.append({"type": "image_url", "image_url": {"url": url}})
            messages.append({"role": "user", "content": parts})
        else:
            messages.append({"role": "user", "content": prompt})

        # The model actually sent, so a per-call override is reported (and
        # cooled down) as itself rather than as the provider's default.
        model = kwargs.get("model") or self.model
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": kwargs.get("temperature", 0.2),
        }
        max_tokens = kwargs.get("max_tokens")
        if max_tokens is not None:
            payload["max_tokens"] = int(max_tokens)
        # LIB-IDEAL-003: an allowlist of provider options (DashScope enable_thinking). Any other key,
        # for example stream, tools, n or max_tokens, is dropped: it would change the call's contract.
        for key, value in (kwargs.get("extra_body") or {}).items():
            if key not in EXTRA_BODY_ALLOWED or key in payload:
                continue
            if key == "response_format" and value != _JSON_OBJECT:
                continue
            payload[key] = value

        # Injectable transport so the payload contract is testable offline.
        client_factory = kwargs.get("http_client_factory") or httpx.Client
        # LIB-LIBRARY-TIMEOUT-001: ModelRouter may pass a higher floor for library jobs.
        call_timeout = kwargs.get("timeout")
        try:
            timeout = float(call_timeout) if call_timeout is not None else float(self.timeout)
        except (TypeError, ValueError):
            timeout = float(self.timeout)

        started = time.perf_counter()
        try:
            with client_factory(timeout=timeout) as client:
                r = client.post(
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                latency = (time.perf_counter() - started) * 1000
                if r.status_code >= 400:
                    return http_error_response(
                        r, provider=self.name, model=model, latency_ms=latency
                    )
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
                    model=model,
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

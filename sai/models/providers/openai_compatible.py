"""OpenAI-compatible HTTP provider (local Ollama / legacy Chat Completions)."""

from __future__ import annotations

import json
from functools import partial
from typing import Any, ClassVar

import httpx

from sai.models.base import ModelProvider, http_client
from sai.models.errors import http_error_response, stream_error_response, transport_code
from sai.models.schema import Capability, ModelRequest, ModelResponse, ProviderErrorCode, is_truncated_finish
from sai.models.secrets import redact

#: Request fields a caller may add through ModelRequest.metadata.extra_body.
#: response_format is only the JSON-object mode. Any other value is dropped.
EXTRA_BODY_ALLOWED = frozenset({"enable_thinking", "response_format"})
_JSON_OBJECT = {"type": "json_object"}
_THINKING_OFF = {"enable_thinking": False}
#: PROVIDERS-FREE-TIER-001: the provider refused this KEY before answering (used up, rate
#: limited, revoked or unpaid), so the next key of the same provider may answer.
#: TIMEOUT / NETWORK / PROVIDER_ERROR never rotate: the request may already have been
#: served (JOB-RETRY-TIMEOUT-001).
KEY_ROTATE = frozenset(
    {
        ProviderErrorCode.QUOTA_EXHAUSTED.value,
        ProviderErrorCode.RATE_LIMITED.value,
        ProviderErrorCode.AUTH_FAILED.value,
        ProviderErrorCode.BILLING_REQUIRED.value,
    }
)


def _drop_refused_thinking(payload: dict[str, Any], refusal: str) -> bool:
    """Takes the field that switches thinking off out of `payload` when `refusal` names it. True when it did."""
    if payload.get("enable_thinking") is False and "enable_thinking" in refusal:
        del payload["enable_thinking"]
        return True
    if payload.get("chat_template_kwargs") == _THINKING_OFF and (
        "chat_template_kwargs" in refusal or "enable_thinking" in refusal
    ):
        del payload["chat_template_kwargs"]
        return True
    return False


class OpenAICompatibleProvider(ModelProvider):
    supports_images = True
    supports_stream = True
    capabilities: ClassVar[set[str]] = {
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
        api_keys: list[str] | None = None,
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
            with http_client(self.base_url, timeout=2.0) as client:
                r = client.get(
                    f"{self.base_url}/models",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                )
            return r.status_code < 500
        except (httpx.HTTPError, httpx.InvalidURL, ValueError):  # ValueError: a key httpx cannot put in a header
            return False

    def _template_switch(self, model: str | None) -> bool:
        """NVIDIA documents that Nemotron thinks unless its chat template is told not to."""
        return self.name == "nvidia" and "nemotron" in (model or self.model)

    def generate_request(self, request: ModelRequest, **kwargs: Any) -> ModelResponse:
        """FAST calls on Qwen and Nemotron run with thinking off: their output limits are small, and thinking
        used the whole limit before the answer started (SAI-512, SAI-739). A caller's own value wins."""
        thinks = self.name == "qwen" or self._template_switch(kwargs.get("model"))
        if thinks and request.capability == Capability.FAST.value:
            extra = kwargs.get("extra_body") or (request.metadata or {}).get("extra_body") or {}
            kwargs["extra_body"] = {**_THINKING_OFF, **extra}
        return super().generate_request(request, **kwargs)

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        """One call, rotating keys on a refusal-before-answer (KEY_ROTATE) only."""
        n = max(1, len(self._keys))
        start = self._key_index
        response: ModelResponse | None = None
        for step in range(n):
            index = (start + step) % n
            response = self._generate_once(prompt, self._keys[index] if self._keys else "", **kwargs)
            # Tokens already left for this key. Another key would append a second answer.
            if (response.metadata or {}).get("streamed"):
                if response.status == "ok":
                    self._key_index = index
                break
            if response.error_code not in KEY_ROTATE:
                if response.status == "ok":
                    self._key_index = index
                break
        assert response is not None
        if step:
            response.metadata = {**(response.metadata or {}), "key_rotations": step}
        return response

    def _generate_once(self, prompt: str, api_key: str, **kwargs: Any) -> ModelResponse:
        import time

        # AUDIT-CORR-001 F12: ModelRequest.system and .max_tokens arrive as kwargs from
        # base.generate_request; dropping them made Qwen/Kimi/local calls systemless and unbounded.
        system = kwargs.get("system")
        messages: list[dict[str, Any]] = []
        if system:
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
            if key == "enable_thinking" and self._template_switch(model):
                payload["chat_template_kwargs"] = {key: value}
                continue
            payload[key] = value

        client_factory = kwargs.get("http_client_factory") or partial(http_client, self.base_url)
        # LIB-LIBRARY-TIMEOUT-001: ModelRouter may pass a higher floor for library jobs.
        call_timeout = kwargs.get("timeout")
        try:
            timeout = float(call_timeout) if call_timeout is not None else float(self.timeout)
        except (TypeError, ValueError):
            timeout = float(self.timeout)

        started = time.perf_counter()
        on_chunk = kwargs.get("on_chunk")
        if on_chunk is not None:
            # stream is set on the payload here. extra_body still drops it, so a caller
            # cannot turn streaming on for a library job or any other non-chat call.
            return self._generate_stream(
                dict(payload),
                api_key,
                model,
                timeout,
                client_factory,
                started,
                on_chunk,
                kwargs.get("should_stop"),
            )
        try:
            with client_factory(timeout=timeout) as client:

                def send() -> Any:
                    return client.post(
                        f"{self.base_url}/chat/completions",
                        headers={
                            "Authorization": f"Bearer {api_key}",
                            "Content-Type": "application/json",
                        },
                        json=payload,
                    )

                r = send()
                # Some models (glm-5.4) only run with thinking on and refuse the field before answering.
                if r.status_code in (400, 422) and _drop_refused_thinking(payload, r.text):
                    r = send()
                latency = (time.perf_counter() - started) * 1000
                if r.status_code >= 400:
                    return http_error_response(r, provider=self.name, model=model, latency_ms=latency)
                data = r.json()
                choice = (data.get("choices") or [{}])[0]
                text = choice.get("message", {}).get("content") or ""
                # REALUSE-CORR-001: without finish_reason a cut-off answer looked finished.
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

    def _generate_stream(
        self,
        payload: dict[str, Any],
        api_key: str,
        model: str,
        timeout: float,
        client_factory: Any,
        started: float,
        on_chunk: Any,
        should_stop: Any,
    ) -> ModelResponse:
        import time

        payload["stream"] = True
        payload["stream_options"] = {"include_usage": True}
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        url = f"{self.base_url}/chat/completions"

        parts: list[str] = []

        def fail(error: str, code: ProviderErrorCode) -> ModelResponse:
            # streamed tells the router the person already saw text, so no other model may answer after it.
            return ModelResponse(
                text="".join(parts),
                provider=self.name,
                model=model,
                status="error",
                error=error,
                error_code=code.value,
                latency_ms=(time.perf_counter() - started) * 1000,
                metadata={"api": "chat.completions", "streamed": bool(parts)},
            )

        try:
            with client_factory(timeout=timeout) as client:
                retry_plain = False
                retry_thinking = False
                with client.stream("POST", url, headers=headers, json=payload) as response:
                    if response.status_code >= 400:
                        response.read()
                        if response.status_code in (400, 422) and _drop_refused_thinking(payload, response.text):
                            retry_thinking = True
                        elif response.status_code == 400:
                            # The server refused the streaming call. One ordinary completion still answers.
                            retry_plain = True
                        else:
                            return http_error_response(
                                response,
                                provider=self.name,
                                model=model,
                                latency_ms=(time.perf_counter() - started) * 1000,
                            )
                    elif "text/event-stream" not in (response.headers.get("content-type") or ""):
                        response.read()
                        return self._from_completion(response.json(), model, (time.perf_counter() - started) * 1000)
                    else:
                        return self._read_deltas(response, model, started, on_chunk, should_stop, parts)
                if retry_thinking:
                    return self._generate_stream(
                        payload, api_key, model, timeout, client_factory, started, on_chunk, should_stop
                    )
                if retry_plain:
                    plain = {k: v for k, v in payload.items() if k not in ("stream", "stream_options")}
                    fallen = client.post(url, headers=headers, json=plain)
                    latency = (time.perf_counter() - started) * 1000
                    if fallen.status_code >= 400:
                        return http_error_response(fallen, provider=self.name, model=model, latency_ms=latency)
                    return self._from_completion(fallen.json(), model, latency)
                return fail("empty stream", ProviderErrorCode.UNKNOWN)
        except httpx.TimeoutException:
            return fail("request timed out", ProviderErrorCode.TIMEOUT)
        except httpx.HTTPError as exc:
            return fail(redact(str(exc)), transport_code(exc))
        except Exception as exc:
            return fail(redact(str(exc)), ProviderErrorCode.UNKNOWN)

    def _from_completion(self, data: dict[str, Any], model: str, latency: float) -> ModelResponse:
        choice = (data.get("choices") or [{}])[0]
        finish_reason = choice.get("finish_reason")
        return ModelResponse(
            text=choice.get("message", {}).get("content") or "",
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

    def _read_deltas(
        self, response: Any, model: str, started: float, on_chunk: Any, should_stop: Any, parts: list[str]
    ) -> ModelResponse:
        """`parts` belongs to the caller, which reports it when this raises after text was sent."""
        import threading
        import time

        usage = None
        finish = None
        ended = False
        stopped = False
        done = threading.Event()

        def watch() -> None:
            while not done.wait(0.05):
                if should_stop is not None and should_stop():
                    try:
                        response.close()
                    except (OSError, httpx.HTTPError):
                        return
                    return

        if should_stop is not None:
            threading.Thread(target=watch, name="sai-stream-stop", daemon=True).start()
        try:
            for raw in response.iter_lines():
                if should_stop is not None and should_stop():
                    stopped = True
                    break
                line = raw.decode() if isinstance(raw, bytes) else raw
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    ended = True
                    break
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue
                if obj.get("error"):
                    failed = stream_error_response(
                        obj, provider=self.name, model=model, latency_ms=(time.perf_counter() - started) * 1000
                    )
                    failed.text = "".join(parts)
                    failed.usage = usage
                    failed.metadata = {
                        **(failed.metadata or {}),
                        "api": "chat.completions",
                        "streamed": bool(parts),
                    }
                    return failed
                if isinstance(obj.get("usage"), dict):
                    usage = obj["usage"]
                choices = obj.get("choices") or []
                choice = choices[0] if choices else {}
                piece = (choice.get("delta") or {}).get("content") or ""
                if piece:
                    parts.append(piece)
                    on_chunk(piece)
                    if should_stop is not None and should_stop():
                        stopped = True
                        break
                if choice.get("finish_reason"):
                    finish = choice["finish_reason"]
        except httpx.HTTPError:
            # Closing the response is how a stop cuts the provider call.
            if should_stop is not None and should_stop():
                stopped = True
            elif not parts:
                raise
        finally:
            done.set()
        if not (stopped or ended or finish):
            if should_stop is not None and should_stop():
                stopped = True
            else:
                raise httpx.RemoteProtocolError("stream ended early")
        meta: dict[str, Any] = {"api": "chat.completions", "streamed": bool(parts) or stopped}
        if stopped:
            meta["stopped"] = True
        return ModelResponse(
            text="".join(parts),
            provider=self.name,
            model=model,
            mock=False,
            status="ok",
            latency_ms=(time.perf_counter() - started) * 1000,
            usage=usage,
            finish_reason=None if stopped else finish,
            truncated=False if stopped else is_truncated_finish(finish),
            metadata=meta,
        )

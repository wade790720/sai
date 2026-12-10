"""One classifier for provider HTTP failures (RUNTIME-SETTINGS-002).

DashScope answers an exhausted free tier with HTTP 403 and
`AllocationQuota.FreeTierOnly`, so a status-only mapping reported a good key
as AUTH_FAILED. The native error code and type are read first, the message
second, the status only when neither says anything.
"""

from __future__ import annotations

from typing import Any, Optional

import httpx

from sai.models.schema import ModelResponse, ProviderErrorCode
from sai.models.secrets import redact

E = ProviderErrorCode

_NATIVE_RULES: tuple[tuple[tuple[str, ...], E], ...] = (
    # Bare "quota" is last: DashScope's rate-limit code is Throttling.RateQuota,
    # and matching "quota" first classified that burst as an exhausted allocation.
    (("allocationquota", "insufficient_quota"), E.QUOTA_EXHAUSTED),
    (("billing", "arrearage", "credit", "payment_required"), E.BILLING_REQUIRED),
    (("rate_limit", "throttl"), E.RATE_LIMITED),
    (("quota",), E.QUOTA_EXHAUSTED),
    (("authentication", "invalid_api_key", "invalidapikey", "unauthorized"), E.AUTH_FAILED),
    (("model_not_found", "not_found"), E.INVALID_MODEL),
    (("overloaded", "server_error", "api_error", "internalerror"), E.PROVIDER_ERROR),
)

# Billing before quota: "credit balance is too low" is money, not allocation.
_MESSAGE_RULES: tuple[tuple[tuple[str, ...], E], ...] = (
    (("credit balance", "no credits", "billing", "purchase credits"), E.BILLING_REQUIRED),
    (("quota", "exhausted"), E.QUOTA_EXHAUSTED),
    (("rate limit", "too many requests"), E.RATE_LIMITED),
    (("invalid api key", "incorrect api key", "invalid x-api-key"), E.AUTH_FAILED),
)


_KEY_NATIVE = ("invalid_api_key", "invalidapikey", "arrearage", "billing")


def refuses_the_key(code: str | None, status: int | None, native_code: str | None) -> bool:
    """An AUTH_FAILED or BILLING_REQUIRED that every model of the provider would answer the same:
    a 401, or a native code naming the key or the account. A bare 403 can refuse one model."""
    if code not in (E.AUTH_FAILED.value, E.BILLING_REQUIRED.value):
        return False
    return status == 401 or any(n in (native_code or "").lower() for n in _KEY_NATIVE)


def classify(status: int, native_code: str = "", message: str = "") -> ProviderErrorCode:
    native = native_code.lower()
    for needles, code in _NATIVE_RULES:
        if native and any(n in native for n in needles):
            return code
    text = message.lower()
    for needles, code in _MESSAGE_RULES:
        if any(n in text for n in needles):
            return code
    if "model" in text and any(
        n in text for n in ("not found", "does not exist", "not exist", "invalid model", "not supported")
    ):
        if "parameter" not in text:
            return E.INVALID_MODEL
    if status in (401, 403):
        return E.AUTH_FAILED
    if status == 404:
        return E.INVALID_MODEL
    if status == 429:
        return E.RATE_LIMITED
    if status in (400, 413, 422):
        return E.INVALID_REQUEST
    return E.PROVIDER_ERROR


def _native(r: httpx.Response) -> tuple[str, str]:
    """(native code, safe message) from the three error shapes Sai talks to:
    OpenAI/DashScope `{"error": {"code", "type", "message"}}`, Anthropic
    `{"error": {"type", "message"}}`, and bare `{"code", "message"}`."""
    # Redact before the cut: a key cut in two no longer looks like a key.
    try:
        payload = r.json()
    except Exception:
        return "", redact(r.text)[:300]
    err: Any = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(err, str):
        return "", redact(err)[:300]
    if not isinstance(err, dict):
        err = payload if isinstance(payload, dict) else {}
    parts = [str(err.get(k) or "") for k in ("code", "type")]
    native = next((p for p in parts if p), "")
    message = str(err.get("message") or r.text)
    return native, redact(message)[:300]


def _retry_after(r: httpx.Response) -> Optional[float]:
    raw = r.headers.get("retry-after")
    try:
        return max(0.0, float(raw)) if raw else None
    except ValueError:
        return None


def classify_response(r: httpx.Response) -> tuple[ProviderErrorCode, str]:
    """(category, redacted message) for one HTTP error body."""
    native, message = _native(r)
    return classify(r.status_code, native, message), message or f"HTTP {r.status_code}"


def http_error_response(
    r: httpx.Response, *, provider: str, model: str, latency_ms: float
) -> ModelResponse:
    """The normalized failure for any HTTP status >= 400. Keeps the native
    code and a redacted native message beside the category, because the
    category alone cannot answer "what exactly did the provider say"."""
    code, message = classify_response(r)
    native, _message = _native(r)
    meta: dict[str, Any] = {"http_status": r.status_code, "native_code": native or None}
    retry = _retry_after(r)
    if retry is not None:
        meta["retry_after_s"] = retry
    return ModelResponse(
        text="",
        provider=provider,
        model=model,
        status="error",
        error=message or f"HTTP {r.status_code}",
        error_code=code.value,
        latency_ms=latency_ms,
        metadata=meta,
    )

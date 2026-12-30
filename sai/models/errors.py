"""One classifier for provider HTTP failures (RUNTIME-SETTINGS-002).

DashScope answers an exhausted free tier with HTTP 403 and
`AllocationQuota.FreeTierOnly`, so a status-only mapping reported a good key
as AUTH_FAILED. The native error code and type are read first, the message
second, the status only when neither says anything.

A 5xx is the exception: the request may have been served and paid for, whatever its
message says. Only a native quota or rate-limit code still counts as a refusal there.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from sai.models.base import CertificateFileError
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


#: The native codes that still refuse a request at a 5xx status.
_LIMIT_CODES = (E.QUOTA_EXHAUSTED, E.RATE_LIMITED)

_EXHAUSTED_SUBJECT = (
    r"(?:credits?|resources?|token limit|(?:daily|monthly) (?:limit|allowance)"
    r"|free tier(?: of the [a-z0-9 ._-]+?)?|allocation|allowance)"
)

# A retired model, said either way round. The word model is required: "service no longer
# available" alone is an outage, not a model to skip. model_provider and multi-model are not the
# word model, and the retirement must sit in the model's own sentence. The \A lookahead reads the whole
# message: a deprecated parameter of a live model is a bad request. "Deprecated" alone is left out:
# a deprecated model is still served, and only a retired one fails the next call too.
RETIRED = r"(?:retired|decommissioned|end[ -]of[ -]life|no longer (?:available|supported))"
_MODEL_WORD = r"(?<![a-z0-9_-])models?(?![a-z0-9_-])"
_RETIRED_MODEL = (
    r"\A(?![\s\S]*parameter)[\s\S]*?(?<![a-z0-9])(?:"
    + _MODEL_WORD
    + r"""(?:(?![.!?;]["' ])[^\n]){0,120}?"""
    + RETIRED
    + "|"
    + RETIRED
    + " "
    + _MODEL_WORD
    + ")"
)

# First match wins. Billing before quota: "credit balance is too low" is money, not allocation.
# "exhausted" alone says nothing about a quota (context exhausted, retries exhausted), so it needs its
# subject. Each phrase matches as whole words, so "generate limit" is not "rate limit".
_MESSAGE_PHRASES: tuple[tuple[str, E], ...] = (
    ("credit balance", E.BILLING_REQUIRED),
    ("no credits", E.BILLING_REQUIRED),
    ("out of credits", E.BILLING_REQUIRED),
    ("purchase credits", E.BILLING_REQUIRED),
    ("insufficient (?:balance|credits?|funds)", E.BILLING_REQUIRED),
    ("balance is insufficient", E.BILLING_REQUIRED),
    ("billing", E.BILLING_REQUIRED),
    ("quota(?:s|exceeded)?", E.QUOTA_EXHAUSTED),
    (_EXHAUSTED_SUBJECT + "(?: has been| have been| is| are| was)? exhausted", E.QUOTA_EXHAUSTED),
    ("exhausted (?:its|your|the) (?:daily |monthly )?(?:allowance|credits?)", E.QUOTA_EXHAUSTED),
    ("rate[ _-]?limit(?:s|ed|ing)?", E.RATE_LIMITED),
    ("too many requests", E.RATE_LIMITED),
    ("invalid api key", E.AUTH_FAILED),
    ("incorrect api key", E.AUTH_FAILED),
    ("invalid x-api-key", E.AUTH_FAILED),
    (_RETIRED_MODEL, E.INVALID_MODEL),
)

_MESSAGE_RULES = tuple(
    (re.compile(r"(?<![a-z0-9])(?:" + phrase + r")(?![a-z0-9])"), code) for phrase, code in _MESSAGE_PHRASES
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
    stated = next((code for needles, code in _NATIVE_RULES if any(n in native for n in needles)), None)
    if status >= 500 and stated not in _LIMIT_CODES:
        return E.PROVIDER_ERROR
    if stated is not None:
        return stated
    text = message.lower()
    for pattern, code in _MESSAGE_RULES:
        if pattern.search(text):
            return code
    if "model" in text and any(
        n in text for n in ("not found", "does not exist", "not exist", "invalid model", "not supported")
    ):
        if "parameter" not in text:
            return E.INVALID_MODEL
    if status in (401, 403):
        return E.AUTH_FAILED
    if status == 402:
        return E.BILLING_REQUIRED
    if status in (404, 410):
        return E.INVALID_MODEL
    if status == 429:
        return E.RATE_LIMITED
    if status in (400, 413, 422):
        return E.INVALID_REQUEST
    return E.PROVIDER_ERROR


def transport_code(exc: httpx.HTTPError) -> ProviderErrorCode:
    """The code of a request that got no answer for another reason than time."""
    return E.CERTIFICATE_FILE if isinstance(exc, CertificateFileError) else E.NETWORK


def _native(r: httpx.Response) -> tuple[str, str]:
    """(native code, safe message) from the three error shapes Sai talks to:
    OpenAI/DashScope `{"error": {"code", "type", "message"}}`, Anthropic
    `{"error": {"type", "message"}}`, and bare `{"code", "message"}`."""
    try:
        payload = r.json()
    except Exception:
        return "", redact(r.text)[:300]
    return _native_of(payload, r.text)


def _native_of(payload: Any, raw: str) -> tuple[str, str]:
    err: Any = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(err, str):
        return "", redact(err)[:300]
    if not isinstance(err, dict):
        err = payload if isinstance(payload, dict) else {}
    parts = [str(err.get(k) or "") for k in ("code", "type")]
    native = next((p for p in parts if p), "")
    message = str(err.get("message") or raw)
    return native, redact(message)[:300]


def _retry_after(r: httpx.Response) -> float | None:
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


def stream_error_response(event: dict[str, Any], *, provider: str, model: str, latency_ms: float) -> ModelResponse:
    """The normalized failure for an error event inside a stream whose HTTP status was 200. Some
    providers put the status they would have answered in the event."""
    native, message = _native_of(event, str(event.get("error")))
    err = event.get("error")
    fields = err if isinstance(err, dict) else event
    stated = [str(fields.get(k)) for k in ("status_code", "status", "code")]
    status = next((int(v) for v in stated if re.fullmatch(r"[45]\d\d", v)), 0)
    return ModelResponse(
        text="",
        provider=provider,
        model=model,
        status="error",
        error=message or "the stream reported an error",
        error_code=classify(status, native, message).value,
        latency_ms=latency_ms,
        metadata={"http_status": status or None, "native_code": native or None},
    )

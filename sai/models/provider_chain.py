"""LIB-GRANT-CHAIN-001 (ADR-087): one library request walks one provider's model chain.

A library call (reorganize, Library jobs, essence) names a provider, never another one.
It tries the models of that provider in order and moves to the next model only when
the provider refused this model before answering: quota used up, rate limited, the
model unavailable, or the route cooling down after one of those refusals (no call was
made). Any other error ends the walk, because the request may have been served. It
never reaches mock.

JOB-RETRY-TIMEOUT-001: timeout / 5xx / disconnect may already have been billed. The
walk stops (they are not CHAIN_SWITCH). A later retry of the same job must wait for
the next round after cooldown — see may_have_been_served / next_round_not_before —
and must never hop to the next model while the timed-out route is still cooling.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from sai.models.schema import Capability, ProviderErrorCode

#: The provider refused this model before answering: the next model may answer.
CHAIN_SWITCH = frozenset({
    ProviderErrorCode.QUOTA_EXHAUSTED.value,
    ProviderErrorCode.RATE_LIMITED.value,
    ProviderErrorCode.INVALID_MODEL.value,
})
CHAIN_USED_UP = "model_chain_used_up"

#: The request may already have been served — stop; next round after cooldown, no model hop.
#: Same set ModelRouter / route_health treat as transient (TIMEOUT, NETWORK, PROVIDER_ERROR).
MAY_HAVE_BEEN_SERVED = frozenset({
    ProviderErrorCode.TIMEOUT.value,
    ProviderErrorCode.NETWORK.value,
    ProviderErrorCode.PROVIDER_ERROR.value,
})

#: Match route_health._TRANSIENT for TIMEOUT/NETWORK/PROVIDER_ERROR — shared next-round wait.
_NEXT_ROUND_WAIT = (15, 120)  # base, cap — seconds; exponential on consecutive failures


def answer_route(router: Any, *, task_type: str, capability: str) -> tuple[Optional[str], Optional[str]]:
    """(provider, model) of the engine that is actually answering now.

    ModelRouter.active_answer_route(chain=True): the chat route order, configured, enabled,
    and with a model in its chain that is not cooling down and not stuck on a lasting
    failure (payment, key, quota, model). When network engines exist but none can answer,
    there is no engine: nothing is sent. Only when no network engine is set up at all
    (sandbox, development) is the local mock used. A router without these methods (tests)
    uses the first eligible one.
    """
    if router is None:
        return None, None
    names = router.eligible_providers(task_type=task_type, capability=capability) \
        if hasattr(router, "eligible_providers") else []
    for method in ("active_answer_route", "predicted_answer_route"):
        if not hasattr(router, method):
            continue
        # ADR-087: a provider whose first model is used up still answers from its chain.
        found = router.active_answer_route(chain=True) if method == "active_answer_route" \
            else getattr(router, method)()
        if found and found.get("provider"):
            return str(found["provider"]), (str(found["model"]) if found.get("model") else None)
        if any(n != "mock" for n in names):
            return None, None  # network engines exist, none can answer now
        break
    if not names:
        return None, None
    name = next((n for n in names if n != "mock"), "mock" if "mock" in names else None)
    if name is None:
        return None, None
    model = getattr((getattr(router, "providers", None) or {}).get(name), "model", None)
    return name, (str(model) if model else None)


def provider_chain(router: Any, provider: Optional[str], capability: Optional[str] = None) -> list[str]:
    """The models a library request may use at this provider, in order.

    The capability's own chain, else the provider's GENERAL chain (a library request
    uses the same models the chat does). A router without chains: the provider's model.
    """
    if not provider:
        return []
    if hasattr(router, "model_chain"):
        chain = list(router.model_chain(provider, capability))
        if len(chain) < 2 and capability not in (None, Capability.GENERAL.value):
            general = list(router.model_chain(provider, Capability.GENERAL.value))
            if len(general) > len(chain):
                chain = general
        return [m for m in chain if m]
    model = getattr((getattr(router, "providers", None) or {}).get(provider), "model", None)
    return [str(model)] if model else []


def switches(response: Any) -> bool:
    """True when the next model of the same provider may be tried.

    Only a refusal-before-answer (CHAIN_SWITCH), including a cooldown whose last
    error was one of those. A cooldown left by TIMEOUT / NETWORK / PROVIDER_ERROR
    does not switch — that earlier request may already have been served
    (JOB-RETRY-TIMEOUT-001); the caller waits for the next round instead.
    """
    return getattr(response, "error_code", None) in CHAIN_SWITCH


def may_have_been_served(code_or_text: Optional[str]) -> bool:
    """True when a failure reason is timeout / network / provider 5xx-class.

    Accepts a bare code or a growth/world error string such as
    ``growth phase failed: GrowthError: TIMEOUT at alpha: …``.
    Shared by cognition-job next-round deferral and activate-growth callers.
    """
    if not code_or_text:
        return False
    text = str(code_or_text)
    if text in MAY_HAVE_BEEN_SERVED:
        return True
    for code in MAY_HAVE_BEEN_SERVED:
        if (
            text.startswith(f"{code} at ")
            or f" {code} at " in text
            or f": {code} at " in text
            or f": {code}:" in text
            or text.endswith(f": {code}")
        ):
            return True
    return False


def served_error_code(code_or_text: Optional[str]) -> Optional[str]:
    """The MAY_HAVE_BEEN_SERVED code inside a reason string, else None."""
    if not code_or_text:
        return None
    text = str(code_or_text)
    if text in MAY_HAVE_BEEN_SERVED:
        return text
    for code in MAY_HAVE_BEEN_SERVED:
        if may_have_been_served(text) and (
            text.startswith(code) or f" {code} " in f" {text} " or f": {code}" in text
        ):
            return code
    return None


def next_round_wait_s(code: str = ProviderErrorCode.TIMEOUT.value, *, consecutive_failures: int = 1) -> float:
    """Seconds until a next-round retry may run — same transient backoff as route_health."""
    base, cap = _NEXT_ROUND_WAIT
    n = max(1, int(consecutive_failures))
    return float(min(cap, base * 2 ** (n - 1)))


def next_round_not_before(
    code: str = ProviderErrorCode.TIMEOUT.value,
    *,
    consecutive_failures: int = 1,
    now: Optional[float] = None,
) -> str:
    """UTC ISO timestamp when a may-have-been-served job may be scanned again."""
    wait = next_round_wait_s(code, consecutive_failures=consecutive_failures)
    ts = (time.time() if now is None else now) + wait
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="microseconds")


def walk(router: Any, request: Any, *, provider: str, models: list[str], task_type: str,
         before: Optional[Callable[[Optional[str]], Optional[str]]] = None) -> tuple[Any, list[dict[str, Any]], Optional[str]]:
    """Try each model of `provider` in order. Returns (last response, attempts, stop reason).

    `before(model)` runs before every model; a non-empty answer stops the walk with that
    reason and sends nothing more. The response is None only when the first check stopped it.
    An exception from the router is raised to the caller: the request may have been served.
    """
    response: Any = None
    attempts: list[dict[str, Any]] = []
    for model in models or [None]:
        if before is not None:
            stop = before(model)
            if stop:
                return response, attempts, stop
        response = router.generate_request(
            request, task_type=task_type, provider=provider, allow_fallback=False,
            only_providers=frozenset({provider}), **({"model": model} if model else {}),
        )
        ok = getattr(response, "status", "ok") == "ok" and not getattr(response, "error", None)
        attempts.append({"model": getattr(response, "model", None) or model, "ok": ok,
                         **({} if ok else {"error_code": getattr(response, "error_code", None)})})
        if ok or not switches(response):
            return response, attempts, None
    return response, attempts, None


def used_up(response: Any, attempts: list[dict[str, Any]]) -> bool:
    """A chain of two or more models was tried and each one refused before answering.

    One model refusing is the provider's error, as before ADR-087."""
    return response is not None and len(attempts) > 1 and not attempts[-1]["ok"] and switches(response)


def library_call(router: Any, request: Any, *, task_type: str) -> Any:
    """Essence: the answering provider's chain, never another provider, never a fallback to mock.

    The response's metadata carries "chain_attempts" (each model tried) and, when every
    model refused, "chain_used_up". A router without active_answer_route (a test double)
    is called as before ADR-087.
    """
    if not hasattr(router, "active_answer_route"):
        return router.generate_request(request, task_type=task_type)
    from sai.models.schema import ModelResponse

    provider, _model = answer_route(router, task_type=task_type, capability=request.capability)
    if provider is None:
        return ModelResponse(text="", provider=None, model=None, status="error", error="no engine can answer now",
                             error_code=ProviderErrorCode.NOT_CONFIGURED.value, metadata={"chain_attempts": []})
    models = provider_chain(router, provider, request.capability)
    response, attempts, _stop = walk(router, request, provider=provider, models=models, task_type=task_type)
    meta = dict(getattr(response, "metadata", None) or {})
    meta["chain_attempts"] = attempts
    if used_up(response, attempts):
        meta["chain_used_up"] = True
    response.metadata = meta
    return response


__all__ = [
    "CHAIN_SWITCH",
    "CHAIN_USED_UP",
    "MAY_HAVE_BEEN_SERVED",
    "answer_route",
    "library_call",
    "may_have_been_served",
    "next_round_not_before",
    "next_round_wait_s",
    "provider_chain",
    "served_error_code",
    "switches",
    "used_up",
    "walk",
]

"""LIB-GRANT-CHAIN-001 (ADR-087): one library request walks one provider's model chain.

A library call bound to a grant (reorganize, Library jobs) names a provider, never another one.
An unbound call (essence) walks the providers in the Settings order instead (library_call, ADR-132).
Inside one provider it tries the models of that provider in order and moves to the next model only when
the provider refused this model before answering: quota used up, rate limited, the
model unavailable, or the route cooling down after one of those refusals (no call was
made). Any other error ends the walk, because the request may have been served. It
never reaches mock.

JOB-RETRY-TIMEOUT-001: timeout / 5xx / disconnect may already have been billed. The
walk stops (they are not CHAIN_SWITCH). A later retry of the same job must wait for
the next round after cooldown, see may_have_been_served / next_round_not_before,
and must never hop to the next model while the timed-out route is still cooling.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from sai.models.model_sweep import LOCAL
from sai.models.schema import ProviderErrorCode

#: The provider refused this model before answering: the next model may answer.
CHAIN_SWITCH = frozenset({
    ProviderErrorCode.QUOTA_EXHAUSTED.value,
    ProviderErrorCode.RATE_LIMITED.value,
    ProviderErrorCode.INVALID_MODEL.value,
})
#: The whole provider refused or was unreachable before anything was sent: an unbound call
#: may try the next provider (ADR-132).
PROVIDER_REFUSED = CHAIN_SWITCH | {
    ProviderErrorCode.BILLING_REQUIRED.value,
    ProviderErrorCode.AUTH_FAILED.value,
    ProviderErrorCode.NOT_CONFIGURED.value,
}
CHAIN_USED_UP = "model_chain_used_up"
#: LIB-REORG-NOTJSON-RETRY-001: answer arrived but was not usable JSON.
NOT_JSON = "not_json"
_EMPTY = ProviderErrorCode.EMPTY_ANSWER.value
#: Same-model not_json retry when the provider has no JSON-object mode.
JSON_ONLY_HINT = "只回 JSON"

#: Library purposes share one route: the Owner's Settings order (ADR-102)
#: without the providers in `library_leaves_out` (config/models.yaml).
LIBRARY_ROUTE = "library"
#: Used when config/models.yaml has no `library_leaves_out`; an empty list there leaves nothing out.
LIBRARY_LEAVES_OUT = ("local_openai_compatible",)
LIBRARY_USES = frozenset(
    {
        LIBRARY_ROUTE,
        "library_reorg",
        "library_reorg_names",
        "library_refine",
        "library_handbook",
        "library_auto_growth",
        "library_understand",
        "essence",
    }
)


def routing_task_type(task_type: str) -> str:
    """Map a library purpose onto the shared `library` route; leave others alone."""
    return LIBRARY_ROUTE if task_type in LIBRARY_USES else task_type

#: The request may already have been served, stop; next round after cooldown, no model hop.
MAY_HAVE_BEEN_SERVED = frozenset({
    ProviderErrorCode.TIMEOUT.value,
    ProviderErrorCode.NETWORK.value,
    ProviderErrorCode.PROVIDER_ERROR.value,
})

_NEXT_ROUND_WAIT = (15, 120)


def answer_route(
    router: Any,
    *,
    task_type: str,
    capability: str,
    exclude: frozenset[str] = frozenset(),
    wait: bool = True,
) -> tuple[str | None, str | None]:
    """(provider, model) of the engine that is actually answering now.

    The order is the Owner's Settings order (ADR-102); library uses pass over
    `library_leaves_out`. Filters: configured, enabled, not cooling down, and not
    stuck on a lasting failure (payment, key, quota, model).
    When network engines exist but none can answer, there is no engine: nothing is sent.
    Only when no network engine is set up at all (development) is the local
    mock used, and only by a call that has tried nothing yet. A router without these
    methods (tests) uses the first eligible one.
    `exclude` names providers this call already tried; they are never returned.
    `wait`: right after a start, wait for the model check (ModelRouter.eligible_providers), so never under a lock.
    """
    if router is None:
        return None, None
    route_key = routing_task_type(task_type)
    unknown = wait and hasattr(router, "hidden") and router.hidden(LOCAL)
    names = router.eligible_providers(wait=wait) if hasattr(router, "eligible_providers") else []
    if unknown and LOCAL in names:  # it waited, and after a wait only the local model may be added
        exclude |= frozenset(router.providers) - {LOCAL}
    for method in ("active_answer_route", "predicted_answer_route"):
        if not hasattr(router, method):
            continue
        # ADR-087: a provider whose first model is used up still answers from its chain.
        # The task type tells a library route to pass over library_leaves_out.
        if method == "active_answer_route":
            found = router.active_answer_route(
                chain=True, task_type=route_key, capability=capability, exclude=exclude, wait=wait
            )
        else:
            found = getattr(router, method)()
        if found and found.get("provider"):
            return str(found["provider"]), (str(found["model"]) if found.get("model") else None)
        if exclude or any(n != "mock" for n in names):
            return None, None
        break
    if not names:
        return None, None
    name = next((n for n in names if n != "mock"), "mock" if "mock" in names else None)
    if name is None:
        return None, None
    model = getattr((getattr(router, "providers", None) or {}).get(name), "model", None)
    return name, (str(model) if model else None)


def provider_chain(router: Any, provider: str | None, capability: str | None = None) -> list[str]:
    """The models a library request may use at this provider, in order.

    Delegates to ModelRouter.model_chain (MODEL-CHAIN-002): the capability's own
    chain, else the provider's GENERAL chain; a one-model own chain is never
    widened by GENERAL. A router without chains: the provider's model.
    """
    if not provider:
        return []
    if hasattr(router, "model_chain"):
        return [m for m in router.model_chain(provider, capability) if m]
    model = getattr((getattr(router, "providers", None) or {}).get(provider), "model", None)
    return [str(model)] if model else []


def switches(response: Any) -> bool:
    """True when the next model of the same provider may be tried.

    Only a refusal-before-answer (CHAIN_SWITCH), including a cooldown whose last
    error was one of those. A cooldown left by TIMEOUT / NETWORK / PROVIDER_ERROR
    does not switch. That earlier request may already have been served
    (JOB-RETRY-TIMEOUT-001); the caller waits for the next round instead.
    """
    return getattr(response, "error_code", None) in CHAIN_SWITCH


def may_have_been_served(code_or_text: str | None) -> bool:
    """True when a failure reason is timeout / network / provider 5xx-class.

    Accepts a bare code or a growth/world error string such as
    ``growth phase failed: GrowthError: TIMEOUT at alpha: …``.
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


def served_error_code(code_or_text: str | None) -> str | None:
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
    """Seconds until a next-round retry may run."""
    base, cap = _NEXT_ROUND_WAIT
    n = max(1, int(consecutive_failures))
    return float(min(cap, base * 2 ** (n - 1)))


def next_round_not_before(
    code: str = ProviderErrorCode.TIMEOUT.value,
    *,
    consecutive_failures: int = 1,
    now: float | None = None,
) -> str:
    """UTC ISO timestamp when a may-have-been-served job may be scanned again."""
    wait = next_round_wait_s(code, consecutive_failures=consecutive_failures)
    ts = (time.time() if now is None else now) + wait
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="microseconds")


def supports_json_mode(router: Any, provider: str) -> bool:
    """True when Chat Completions forwards response_format json_object (OpenAI-compatible).

    Anthropic Messages and the OpenAI Responses adapter ignore it; those get a prompt hint.
    """
    p = (getattr(router, "providers", None) or {}).get(provider)
    if p is None:
        return False
    from sai.models.providers.openai_compatible import OpenAICompatibleProvider

    return isinstance(p, OpenAICompatibleProvider)


def stricter_json_request(request: Any, *, provider: str, router: Any) -> Any:
    """Same-model not_json retry: JSON mode when supported, else append 「只回 JSON」."""
    from sai.models.schema import ModelRequest

    meta = dict(getattr(request, "metadata", None) or {})
    prompt = getattr(request, "prompt", "") or ""
    if supports_json_mode(router, provider):
        extra = dict(meta.get("extra_body") or {})
        extra["response_format"] = {"type": "json_object"}
        meta["extra_body"] = extra
    else:
        prompt = f"{prompt.rstrip()}\n{JSON_ONLY_HINT}"
    return ModelRequest(
        prompt=prompt,
        system=getattr(request, "system", None),
        capability=getattr(request, "capability", None) or "GENERAL",
        temperature=getattr(request, "temperature", None),
        max_tokens=getattr(request, "max_tokens", None),
        metadata=meta,
        images=list(getattr(request, "images", None) or []),
    )


def _known_refusal(router: Any, provider: str, model: str | None) -> Any:
    """The answer for a model that route health already refuses, with no network call, or None.
    A CHAIN_SWITCH code (quota, billing, auth, invalid model) lets a walk move on; any other is a cooldown."""
    from sai.models.schema import ModelResponse

    refuse = router.route_refusal(provider, model) if model and hasattr(router, "route_refusal") else None
    if not refuse or model is None:
        return None
    switch = refuse in CHAIN_SWITCH
    return ModelResponse(
        text="",
        provider=provider,
        model=model,
        status="error",
        error=f"{provider}:{model} skipped ({refuse})"
        if switch
        else f"{provider}:{model} is cooling down after {refuse}",
        error_code=refuse,
        metadata={"skipped_known": True} if switch else {"cooldown": True, "skipped_known": True},
    )


def skipped_attempt(router: Any, provider: str, model: str | None, code: str | None) -> dict[str, Any]:
    """The attempts row of a model passed over with no request. `error_code` is its last failure; `outcome` says
    whether it was cooling down or carries a lasting refusal, in the words of the router's own attempt list."""
    health = getattr(router, "health", None)
    cooling = health is not None and health.cooling(provider, model) is not None
    outcome = "SKIPPED_COOLDOWN" if cooling else "SKIPPED_REFUSED"
    return {"model": model, "ok": False, "error_code": code, "skipped_known": True, "outcome": outcome}


def walk(
    router: Any,
    request: Any,
    *,
    provider: str,
    models: list[str],
    task_type: str,
    before: Callable[[str | None], str | None] | None = None,
    past_empty: bool = False,
) -> tuple[Any, list[dict[str, Any]], str | None]:
    """Try each model of `provider` in order. Returns (last response, attempts, stop reason).

    `before(model)` runs before every model; a non-empty answer stops the walk with that
    reason and sends nothing more. The response is None only when the first check stopped it.
    An exception from the router is raised to the caller: the request may have been served.
    `past_empty` also moves on after an empty answer that the output limit did not cut (unbound calls only).

    A model already refused by route health (lasting quota / billing / auth / invalid model,
    or still cooling) is recorded and skipped with no network call when that refusal is a
    CHAIN_SWITCH code, so the walk can reach an open model of the same house. Live TIMEOUT /
    NETWORK / PROVIDER_ERROR after a real call still stop the walk (JOB-RETRY-TIMEOUT-001).
    """
    response: Any = None
    attempts: list[dict[str, Any]] = []
    chain = list(models) if models else [None]
    if routing_task_type(task_type) == LIBRARY_ROUTE and any(chain):
        chain = order_models_for_library_walk(router, provider, [m for m in chain if m]) or chain
    for model in chain:
        if before is not None:
            stop = before(model)
            if stop:
                return response, attempts, stop
        known = _known_refusal(router, provider, model)
        if known is not None:
            response = known
            attempts.append(skipped_attempt(router, provider, model, known.error_code))
            if known.error_code in CHAIN_SWITCH:
                continue
            return response, attempts, None
        response = router.generate_request(
            request, task_type=task_type, provider=provider, allow_fallback=False,
            only_providers=frozenset({provider}), **({"model": model} if model else {}),
        )
        ok = getattr(response, "status", "ok") == "ok" and not getattr(response, "error", None)
        attempts.append({"model": getattr(response, "model", None) or model, "ok": ok,
                         **({} if ok else {"error_code": getattr(response, "error_code", None)})})
        empty = past_empty and getattr(response, "error_code", None) == _EMPTY and not response.truncated
        if ok or not (empty or switches(response)):
            return response, attempts, None
    return response, attempts, None


def _not_json_grant_stop(attempts: list[dict[str, Any]], stop: str) -> str:
    if attempts and attempts[-1].get("error_code") == NOT_JSON and stop in (
        "calls_used_up", "token_budget", "cost_budget",
    ):
        return NOT_JSON
    return stop


def walk_json(
    router: Any,
    request: Any,
    *,
    provider: str,
    models: list[str],
    task_type: str,
    parse_fn: Callable[[str], Any],
    before: Callable[[str | None], str | None] | None = None,
    charge: Callable[[], str | None] | None = None,
) -> tuple[Any, list[dict[str, Any]], str | None, Any]:
    """Library reorg walk: parse JSON; on not_json retry once, then next model (LIB-REORG-NOTJSON-RETRY-001).

    Returns (last response, attempts, stop reason, parsed). `parsed` is set only on success.
    `before(model)` runs before the first call to each model (grant revoke/expiry, ADR-087).
    `charge()` runs before every billable call after the first (same-model not_json retry and
    the first call of a model reached after not_json). Quota switches do not charge again.
    timeout / 5xx / disconnect end the walk with no model switch (ADR-087). An empty answer is not_json.
    A model that route health already refuses gets no call, as in walk.
    """
    response: Any = None
    attempts: list[dict[str, Any]] = []
    next_billable = False
    chain = list(models) if models else [None]
    i = 0
    while i < len(chain):
        model = chain[i]
        if before is not None:
            stop = before(model)
            if stop:
                return response, attempts, stop, None
        known = _known_refusal(router, provider, model)
        if known is not None:  # as in walk: no call and no charge for a model known to refuse
            response = known
            attempts.append(skipped_attempt(router, provider, model, known.error_code))
            if known.error_code in CHAIN_SWITCH:
                i += 1
                continue
            return response, attempts, None, None
        if next_billable and charge is not None:
            stop = charge()
            if stop:
                return response, attempts, _not_json_grant_stop(attempts, stop), None
        response = router.generate_request(
            request, task_type=task_type, provider=provider, allow_fallback=False,
            only_providers=frozenset({provider}), **({"model": model} if model else {}),
        )
        next_billable = False
        ok = getattr(response, "status", "ok") == "ok" and not getattr(response, "error", None)
        attempts.append({"model": getattr(response, "model", None) or model, "ok": ok,
                         **({} if ok else {"error_code": getattr(response, "error_code", None)})})
        if not ok and getattr(response, "error_code", None) != _EMPTY:
            if switches(response):
                i += 1  # quota: next model unpaid (ADR-087)
                continue
            return response, attempts, None, None
        got = parse_fn(getattr(response, "text", "") or "")
        if got is not None:
            return response, attempts, None, got
        attempts[-1]["error_code"] = NOT_JSON
        attempts[-1]["ok"] = False
        if charge is not None:
            stop = charge()
            if stop:
                return response, attempts, _not_json_grant_stop(attempts, stop), None
        retry_req = stricter_json_request(request, provider=provider, router=router)
        response = router.generate_request(
            retry_req, task_type=task_type, provider=provider, allow_fallback=False,
            only_providers=frozenset({provider}), **({"model": model} if model else {}),
        )
        ok = getattr(response, "status", "ok") == "ok" and not getattr(response, "error", None)
        attempts.append({"model": getattr(response, "model", None) or model, "ok": ok,
                         **({} if ok else {"error_code": getattr(response, "error_code", None)})})
        if not ok and getattr(response, "error_code", None) != _EMPTY:
            if switches(response):
                i += 1
                continue
            return response, attempts, None, None
        got = parse_fn(getattr(response, "text", "") or "")
        if got is not None:
            return response, attempts, None, got
        attempts[-1]["error_code"] = NOT_JSON
        attempts[-1]["ok"] = False
        next_billable = True
        i += 1
    if response is not None and attempts and attempts[-1].get("error_code") == NOT_JSON:
        return response, attempts, NOT_JSON, None
    return response, attempts, None, None


def used_up(response: Any, attempts: list[dict[str, Any]]) -> bool:
    """A chain of two or more models was tried and each one refused before answering.

    One model refusing is the provider's error, as before ADR-087."""
    return response is not None and len(attempts) > 1 and not attempts[-1]["ok"] and switches(response)


def order_models_for_library_walk(router: Any, provider: str, models: list[str]) -> list[str]:
    """Prefer recently successful models of this house before never-tried / degraded ones.

    LIB-LIBRARY-TIMEOUT-001: within one provider's chain, try AVAILABLE routes first so a
    long essence call does not burn the 120s floor on an untried free-tier sibling ahead
    of a model that already answered. Lasting refusals stay in the list; walk skips them.
    """
    available: list[str] = []
    unknown: list[str] = []
    rest: list[str] = []
    for model in models:
        if not model:
            continue
        refuse = router.route_refusal(provider, model) if hasattr(router, "route_refusal") else None
        if refuse:
            rest.append(model)
            continue
        if hasattr(router, "route_available") and router.route_available(provider, model):
            available.append(model)
        else:
            unknown.append(model)
    return available + unknown + rest


#: Not a failure: a later model of the provider answered last time, so the walk tries that one first.
ANSWERED_LAST = "ANSWERED_LAST"
#: Why each (provider, model) of the route did not answer in this run, in route order; None for no reason.
Refusals = dict[tuple[str, str], str | None]


def note_refusals(router: Any, request: Any, task_type: str, refusals: Refusals) -> None:
    """Read before each call: a refused model may recover while another one writes."""
    if hasattr(router, "route_refusals"):
        for key, reason in router.route_refusals(routing_task_type(task_type), request.capability).items():
            if reason != ANSWERED_LAST or not refusals.get(key):
                refusals[key] = reason or refusals.get(key)


def note_failures(attempts: list[dict[str, Any]], provider: str, refusals: Refusals) -> None:
    """The failed calls of one walk of `provider`."""
    for attempt in attempts:
        if not attempt["ok"]:
            key = (provider, attempt["model"] or "")
            if key not in refusals:
                # The subscription's default model is "" in the route, and a failed call reports another name for it.
                key = next((k for k in refusals if k[0] == key[0]), key)
            refusals[key] = attempt["error_code"]


def passed_over(refusals: Refusals, provider: str, model: str) -> list[dict[str, Any]]:
    """The models before (provider, model) in the route that did not answer, in order: {provider, from, reason}.

    ANSWERED_LAST counts only when no model was refused or failed, and only inside the provider that answered.
    """
    answered = (provider, model)
    out: list[dict[str, Any]] = []
    for (name, m), reason in refusals.items():
        if (name, m) == answered or (name == provider and answered not in refusals):
            break
        if reason:
            out.append({"provider": name, "from": m, "reason": reason})
    refused = [miss for miss in out if miss["reason"] != ANSWERED_LAST]
    return refused or [miss for miss in out if miss["provider"] == provider]


def bound_call(
    router: Any, request: Any, *, provider: str, models: list[str], task_type: str, refusals: Refusals
) -> Any:
    """One request to `provider` only (ADR-087), with the metadata and `refusals` of library_call."""
    note_refusals(router, request, task_type, refusals)
    response, attempts, _stop = walk(router, request, provider=provider, models=models, task_type=task_type)
    note_failures(attempts, provider, refusals)
    meta = dict(getattr(response, "metadata", None) or {})
    meta["chain_attempts"] = attempts
    if used_up(response, attempts):
        meta["chain_used_up"] = True
    response.metadata = meta
    return response


def library_call(router: Any, request: Any, *, task_type: str, refusals: Refusals | None = None) -> Any:
    """Essence, unbound to a grant: the Settings order, provider by provider, never mock (ADR-132).

    Each provider walks its own chain. When that provider refused before answering (every model
    used up, rate limited or unavailable, or billing or the key refused), the call moves to the
    next provider the order allows, in the same call. An empty answer moves to the next model and then the
    next provider, unless the output limit cut it: the caller asks the same provider again with more room.
    A router that is `bound` to a grant ends on an empty answer (ADR-087). An outcome-unknown error ends the call.
    The response's metadata carries "chain_attempts" (each provider and model tried) and, when the
    last provider's whole chain refused, "chain_used_up". `refusals` collects why models of the route
    did not answer. A router without active_answer_route (a test double) is called directly.
    """
    if not hasattr(router, "active_answer_route"):
        return router.generate_request(request, task_type=task_type)
    from sai.models.schema import ModelResponse

    refusals = {} if refusals is None else refusals
    attempts: list[dict[str, Any]] = []
    tried: set[str] = set()
    response: Any = None
    walked: list[dict[str, Any]] = []
    while True:
        note_refusals(router, request, task_type, refusals)
        provider, _model = answer_route(
            router,
            task_type=task_type,
            capability=request.capability,
            exclude=frozenset(tried),
        )
        if provider is None or provider in tried:
            break
        tried.add(provider)
        models = order_models_for_library_walk(
            router,
            provider,
            provider_chain(router, provider, request.capability),
        )
        response, walked, _stop = walk(
            router,
            request,
            provider=provider,
            models=models,
            task_type=task_type,
            past_empty=not getattr(router, "bound", False),
        )
        note_failures(walked, provider, refusals)
        attempts.extend({"provider": provider, **a} for a in walked)
        code = getattr(response, "error_code", None)
        if code not in PROVIDER_REFUSED and (code != _EMPTY or response.truncated):
            break
    if response is None:
        return ModelResponse(
            text="",
            provider=None,
            model=None,
            status="error",
            error="no engine can answer now",
            error_code=ProviderErrorCode.NOT_CONFIGURED.value,
            metadata={"chain_attempts": []},
        )
    meta = dict(getattr(response, "metadata", None) or {})
    meta["chain_attempts"] = attempts
    if used_up(response, walked):
        meta["chain_used_up"] = True
    response.metadata = meta
    return response


__all__ = [
    "ANSWERED_LAST",
    "CHAIN_SWITCH",
    "CHAIN_USED_UP",
    "JSON_ONLY_HINT",
    "LIBRARY_ROUTE",
    "LIBRARY_USES",
    "MAY_HAVE_BEEN_SERVED",
    "NOT_JSON",
    "PROVIDER_REFUSED",
    "Refusals",
    "answer_route",
    "bound_call",
    "library_call",
    "may_have_been_served",
    "next_round_not_before",
    "next_round_wait_s",
    "order_models_for_library_walk",
    "passed_over",
    "provider_chain",
    "routing_task_type",
    "served_error_code",
    "skipped_attempt",
    "stricter_json_request",
    "supports_json_mode",
    "switches",
    "used_up",
    "walk",
    "walk_json",
]

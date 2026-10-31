"""LIB-GRANT-CHAIN-001 (ADR-087): one library request walks one provider's model chain.

A library call (reorganize, Library jobs, essence) names a provider, never another one.
It tries the models of that provider in order and moves to the next model only when
the provider refused this model before answering: quota used up, rate limited, the
model unavailable, or the route cooling down (no call was made). Any other error ends
the walk, because the request may have been served. It never reaches mock.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from sai.models.schema import Capability, ProviderErrorCode

#: The provider refused this model before answering: the next model may answer.
CHAIN_SWITCH = frozenset({
    ProviderErrorCode.QUOTA_EXHAUSTED.value,
    ProviderErrorCode.RATE_LIMITED.value,
    ProviderErrorCode.INVALID_MODEL.value,
})
CHAIN_USED_UP = "model_chain_used_up"

#: LIB-ROUTING-RULE-001: these purposes share routing_rules.library (qwen first).
LIBRARY_ROUTE = "library"
LIBRARY_USES = frozenset({
    LIBRARY_ROUTE,
    "library_reorg",
    "library_activate_growth",
    "library_understand",
    "essence",
})


def routing_task_type(task_type: str) -> str:
    """Map a library purpose onto the shared `library` routing rule; leave others alone."""
    return LIBRARY_ROUTE if task_type in LIBRARY_USES else task_type


def answer_route(router: Any, *, task_type: str, capability: str) -> tuple[Optional[str], Optional[str]]:
    """(provider, model) of the engine that is actually answering now.

    Library uses resolve via routing_rules.library (LIB-ROUTING-RULE-001). Chat and
    other task types keep the chat / capability order. Filters: configured, enabled,
    not cooling down, and not stuck on a lasting failure (payment, key, quota, model).
    When network engines exist but none can answer, there is no engine: nothing is sent.
    Only when no network engine is set up at all (sandbox, development) is the local
    mock used. A router without these methods (tests) uses the first eligible one.
    """
    if router is None:
        return None, None
    route_key = routing_task_type(task_type)
    names = router.eligible_providers(task_type=route_key, capability=capability) \
        if hasattr(router, "eligible_providers") else []
    for method in ("active_answer_route", "predicted_answer_route"):
        if not hasattr(router, method):
            continue
        # ADR-087: a provider whose first model is used up still answers from its chain.
        # LIB-ROUTING-RULE-001: pass task_type so library order is used, not chat GENERAL.
        if method == "active_answer_route":
            found = router.active_answer_route(chain=True, task_type=route_key)
        else:
            found = getattr(router, method)()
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
    """True when the next model of the same provider may be tried."""
    meta = getattr(response, "metadata", None) or {}
    return getattr(response, "error_code", None) in CHAIN_SWITCH or bool(meta.get("cooldown"))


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
    "CHAIN_SWITCH", "CHAIN_USED_UP", "LIBRARY_ROUTE", "LIBRARY_USES",
    "answer_route", "library_call", "provider_chain", "routing_task_type", "switches",
    "used_up", "walk",
]

"""ModelRouter status: route checks, the predicted and active answer route."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, cast

from sai.models.base import configured_now
from sai.models.egress import egress_host, stays_here
from sai.models.model_sweep import LOCAL
from sai.models.provider_chain import ANSWERED_LAST, LIBRARY_LEAVES_OUT, LIBRARY_ROUTE
from sai.models.route_health import check_reason
from sai.models.routing_state import RouterState
from sai.models.schema import (
    ModelRequest,
    ModelResponse,
    ProviderErrorCode,
)
from sai.models.usage import normalize_total_tokens, normalize_usage


def _reported_tokens(usage: dict[str, Any] | None) -> dict[str, int] | None:
    if not usage:
        return None
    prompt, completion, _cached = normalize_usage(usage)
    total = normalize_total_tokens(usage)
    return {
        "input_tokens": prompt,
        "output_tokens": completion,
        "total_tokens": total if total is not None else prompt + completion,
    }


class RouterStatus(RouterState):
    def check_route(self, name: str, model: str | None = None) -> dict[str, Any]:
        """Test one route with the smallest real request. Clears that route's
        cooldown first. A person pressing Test is the manual recheck."""
        p = self.providers.get(name)
        if p is None:
            raise KeyError(name)
        model_name = cast(str, model or getattr(p, "model", name))
        result_base = {"provider": name, "model": model_name}
        if not configured_now(p):
            return {
                **result_base,
                "ok": False,
                "error_code": ProviderErrorCode.NOT_CONFIGURED.value,
                "message": "no credential configured",
                "cooldown_until": None,
                "reason": None,
                "usage": None,
            }
        state = self.health.get(name, model_name)
        if state is not None:
            state.cooldown_until = None
        # 16 is the Responses API minimum for max_output_tokens. The system message
        # makes a model that rejects the system role (DashScope's qwen-mt-*) fail here.
        req = ModelRequest(prompt="Reply with: ok", system="You are a health check.", max_tokens=16)
        try:
            result = p.generate_request(req, model=model_name)
        except Exception as exc:
            from sai.models.secrets import redact

            result = ModelResponse(
                text="",
                provider=name,
                model=model_name,
                status="error",
                error=redact(str(exc)),
                error_code=ProviderErrorCode.UNKNOWN.value,
            )
        ok = result.status == "ok" and not result.error
        meta = result.metadata or {}
        if ok:
            self._record_success(name, model_name, result)
        else:
            self._record_failure(name, model_name, result, source=p)
        snap = self.health.get(name, model_name)
        cooldown_until = None
        if snap is not None:
            cooldown_until = snap.to_dict(self.health._clock()).get("cooldown_until")
        return {
            **result_base,
            "ok": ok,
            "latency_ms": result.latency_ms,
            "error_code": None if ok else result.error_code,
            "native_code": None if ok else meta.get("native_code"),
            "http_status": meta.get("http_status"),
            "message": None if ok else result.error,
            "cooldown_until": cooldown_until,
            "reason": None if ok else check_reason(result.error_code),
            "usage": _reported_tokens(result.usage),
        }

    def predicted_answer_route(self) -> dict[str, Any] | None:
        """RUNTIME-CHAT-003D: the engine the next chat turn would try first
        (configured, enabled, a chain model route_refusal allows, as chat picks it) and the host that would receive
        the prompt. Calls no provider: disclosing where text would go must not
        itself send anything."""
        for name in self._drop_no_fallback(self._settings_order()):
            p = self.providers.get(name)
            if name == "mock" or p is None or self.hidden(name):
                continue
            if not configured_now(p):
                continue
            model = getattr(p, "model", None)
            if self.route_disabled(name) or all(self.route_refusal(name, m) for m in self.model_chain(name)):
                continue
            return {
                "provider": name,
                "model": model,
                "egress_host": egress_host(self, name),
                "local": stays_here(self, name),
                "external": not self.answer_reach(None)["local"],
            }
        return None

    def answer_reach(self, task_type: str | None) -> dict[str, Any]:
        """Every host a call of this task type may send to, in order, as it can move on to the next provider.
        `local`: the text stays on this computer whichever of them answers."""
        names = list(self._answering_providers(task_type))
        return {
            "egress_hosts": [egress_host(self, name) for name in names],
            "local": bool(names) and all(stays_here(self, name) for name in names),
        }

    def _left_out(self, task_type: str | None) -> list[str]:
        if task_type != LIBRARY_ROUTE:
            return []
        left_out = self.config.get("library_leaves_out", LIBRARY_LEAVES_OUT) or []
        return [left_out] if isinstance(left_out, str) else list(left_out)

    def _answering_providers(self, task_type: str | None) -> Iterator[str]:
        """The providers a call of this task type may reach, in order: never mock, and none that is off, has no key or
        is hidden."""
        left_out = self._left_out(task_type)
        for name in self._drop_no_fallback([n for n in self._settings_order() if n not in left_out]):
            p = self.providers.get(name)
            if name == "mock" or p is None or self.hidden(name) or not configured_now(p):
                continue
            if not self.route_disabled(name):
                yield name

    def route_refusals(self, task_type: str, capability: str) -> dict[tuple[str, str], str | None]:
        """Each (provider, model) a call of this task type may reach, in order, with why it gets no call now, or None.

        ANSWERED_LAST: nothing refuses the model, but order_models_for_library_walk puts a later one of its provider first.
        """
        out: dict[tuple[str, str], str | None] = {}
        for name in self._answering_providers(task_type):
            chain = self.model_chain(name, capability)
            # active_answer_route also passes over a provider whose every tried model last failed.
            depleted = self.provider_chain_depleted(name, chain)
            for m in chain:
                state = self.health.get(name, m) if depleted else None
                out[(name, m)] = self.route_refusal(name, m) or (state.last_error_code if state else None)
            later_answered = False
            for m in reversed(chain):
                if out[(name, m)] is None:
                    if self.route_available(name, m):
                        later_answered = True
                    elif later_answered:
                        out[(name, m)] = ANSWERED_LAST
        return out

    def active_answer_route(
        self,
        *,
        chain: bool = False,
        task_type: str | None = None,
        capability: str | None = None,
        exclude: frozenset[str] = frozenset(),
        wait: bool = False,
    ) -> dict[str, Any] | None:
        """The engine that is actually answering now (Owner 2026-10-28: 哪個模型有啟動送哪個).

        Skips routes that route_refusal refuses, because a lasting failure comes back
        after its cooldown and fails again. Calls no provider.

        Order: the Owner's Settings order (ADR-102). `task_type` "library" passes over the providers in
        `library_leaves_out` (config/models.yaml).

        LIB-GRANT-CHAIN-001 (ADR-087): with chain=True a provider is usable when any model
        of its chain for `capability` is (model_chain, the list the call then walks), and the
        result names that model and the chain. The first
        provider in the order that is not depleted wins; a past success never outranks the
        order (SAI-583, ADR-132). A depleted one answers only when no other can.
        Providers in `exclude` are skipped: a walk across providers never returns to one it
        already tried, whatever that provider's health says by then.
        `wait` as in eligible_providers.
        """
        def usable(name: str, model: str | None) -> bool:
            return self.route_refusal(name, model) is None

        def make_entry(name: str, models: list[Any], found: list[Any], avail: list[Any]) -> dict[str, Any]:
            return {
                "provider": name,
                "model": (avail or found)[0],
                "egress_host": egress_host(self, name),
                "external": not stays_here(self, name),
                **({"chain": list(models)} if chain else {}),
            }

        may_wait = wait and self.hidden(LOCAL) and LOCAL not in (*exclude, *self._left_out(task_type))
        depleted_fallback: dict[str, Any] | None = None
        for name in self._answering_providers(task_type):
            if name in exclude:
                continue
            models = self.model_chain(name, capability) if chain else [getattr(self.providers[name], "model", None)]
            found = [m for m in models if usable(name, m)]
            if not found:
                continue
            if not chain:
                return make_entry(name, models, found, [])
            avail = [m for m in found if self.route_available(name, m)]
            entry = make_entry(name, models, found, avail)
            if not self.provider_chain_depleted(name, list(models)):
                return entry
            if depleted_fallback is None:
                depleted_fallback = entry
        if depleted_fallback is None and may_wait and self.local_came_up():
            only_local = frozenset(self.providers) - {LOCAL}
            return self.active_answer_route(chain=chain, task_type=task_type, capability=capability, exclude=only_local)
        return depleted_fallback

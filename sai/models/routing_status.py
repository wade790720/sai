"""ModelRouter status: route checks, the predicted and active answer route, provider status maps."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Any, cast

from sai.models.provider_chain import ANSWERED_LAST
from sai.models.route_health import check_reason
from sai.models.routing_select import CAPABILITY_ROUTES
from sai.models.routing_state import RouterState
from sai.models.schema import (
    Capability,
    ModelRequest,
    ModelResponse,
    ProviderErrorCode,
    ProviderStatus,
)
from sai.models.secrets import scrub_secrets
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
        if hasattr(p, "configured") and not p.configured():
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
        from urllib.parse import urlsplit

        for name in self._seed_with_subscription(CAPABILITY_ROUTES[Capability.GENERAL.value]):
            p = self.providers.get(name)
            if name == "mock" or p is None:
                continue
            if hasattr(p, "configured") and not p.configured():
                continue
            model = getattr(p, "model", None)
            if self.route_disabled(name) or all(self.route_refusal(name, m) for m in self.model_chain(name)):
                continue
            base = getattr(p, "base_url", None) or {"anthropic": "https://api.anthropic.com"}.get(name, "")
            host = urlsplit(str(base)).hostname
            return {
                "provider": name,
                "model": model,
                "egress_host": host,
                "external": host not in (None, "127.0.0.1", "localhost", "::1"),
            }
        return None

    def _answering_providers(self, task_type: str | None) -> Iterator[str]:
        """The providers a call of this task type may reach, in order: never mock, and none that is off or has no key."""
        rules = (self.config.get("routing_rules", {}) or {}) if task_type else {}
        order = list(rules.get(task_type) or rules.get("default") or CAPABILITY_ROUTES[Capability.GENERAL.value])
        for name in self._seed_with_subscription(order):
            p = self.providers.get(name)
            if name == "mock" or p is None or (hasattr(p, "configured") and not p.configured()):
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
    ) -> dict[str, Any] | None:
        """The engine that is actually answering now (Owner 2026-10-28: 哪個模型有啟動送哪個).

        Skips routes that route_refusal refuses, because a lasting failure comes back
        after its cooldown and fails again. Calls no provider.

        Order: routing_rules[task_type] (else default) when task_type is given, else the
        GENERAL capability order, then the Owner's Settings order (ADR-102).

        LIB-GRANT-CHAIN-001 (ADR-087): with chain=True a provider is usable when any model
        of its chain for `capability` is (model_chain, the list the call then walks), and the
        result names that model and the chain. The first
        provider in the order that is not depleted wins; a past success never outranks the
        order (SAI-583, ADR-132). A depleted one answers only when no other can.
        Providers in `exclude` are skipped: a walk across providers never returns to one it
        already tried, whatever that provider's health says by then.
        """
        from urllib.parse import urlsplit

        def usable(name: str, model: str | None) -> bool:
            return self.route_refusal(name, model) is None

        def make_entry(name: str, models: list[Any], found: list[Any], avail: list[Any]) -> dict[str, Any]:
            p = self.providers[name]
            base = getattr(p, "base_url", None) or {"anthropic": "https://api.anthropic.com"}.get(name, "")
            host = urlsplit(str(base)).hostname
            return {
                "provider": name,
                "model": (avail or found)[0],
                "egress_host": host,
                "external": host not in (None, "127.0.0.1", "localhost", "::1"),
                **({"chain": list(models)} if chain else {}),
            }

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
        return depleted_fallback

    def provider_statuses(self, *, live: bool = False) -> dict[str, Any]:
        """Status map for the CLI and Settings. Never includes keys."""
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        out: dict[str, Any] = {}
        for name, provider in self.providers.items():
            model = getattr(provider, "model", None)
            if live and hasattr(provider, "smoke_check") and provider.configured():
                smoke = provider.smoke_check()
                status = ProviderStatus(
                    provider=name,
                    enabled=provider.enabled() if hasattr(provider, "enabled") else True,
                    configured=provider.configured(),
                    available=smoke.status == "ok",
                    model=smoke.model or model,
                    last_check=now,
                    latency_ms=smoke.latency_ms,
                    error_code=smoke.error_code,
                    safe_message=smoke.error,
                    capabilities=provider.declared_capabilities() if hasattr(provider, "declared_capabilities") else [],
                )
            else:
                status = provider.status_snapshot(model=model)
                status.last_check = now
            out[name] = status.to_safe_dict()
        return cast(dict[str, Any], scrub_secrets({"providers": out, "active": self.route_model().name}))

    def status(self) -> dict[str, Any]:
        """Backward-compatible status used by doctor / orchestrator."""
        providers: dict[str, Any] = {}
        for name, provider in self.providers.items():
            try:
                providers[name] = {
                    "available": provider.available(),
                    "configured": provider.configured() if hasattr(provider, "configured") else provider.available(),
                    "enabled": provider.enabled() if hasattr(provider, "enabled") else True,
                    "model": getattr(provider, "model", None),
                }
            except Exception as exc:
                from sai.models.secrets import redact

                providers[name] = {"available": False, "error": redact(str(exc))}
        active = self.route_model()
        return cast(dict[str, Any], scrub_secrets({"providers": providers, "active": active.name}))

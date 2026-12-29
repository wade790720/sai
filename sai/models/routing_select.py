"""ModelRouter selection: which providers and models a request may try, and in what order."""

from __future__ import annotations

import threading
import time
from typing import Any, cast

from sai.models.base import configured_now
from sai.models.egress import stays_here
from sai.models.model_sweep import LOCAL
from sai.models.provider_keys import _ORDER, billing
from sai.models.route_health import PASSING_FAILURES
from sai.models.routing_state import RouterState
from sai.models.schema import (
    Capability,
    ProviderErrorCode,
)


class RouterSelect(RouterState):
    def model_chain(self, name: str, capability: str | None = None) -> list[str]:
        """MODEL-CHAIN-001/002: the models of one provider to try for a capability, in order.

        `providers.<name>.model_chain` in config/models.yaml, keyed by Capability
        value. A capability without a chain uses the GENERAL chain, and without that
        `[model]`. A capability with its own chain, even of one model, never falls
        back to GENERAL (MODEL-CHAIN-002 / GRANT-CHAIN N3). The current model leads
        the GENERAL chain. A model chosen in Settings or the environment also leads
        any other chain that lists it.
        """
        p = self.providers.get(name)
        model = getattr(p, "model", name) if p is not None else name
        cap = capability or Capability.GENERAL.value
        chains = ((self.config.get("providers") or {}).get(name) or {}).get("model_chain") or {}

        def clean(raw: Any) -> list[str]:
            out: list[str] = []
            for m in raw if isinstance(raw, list) else []:
                if isinstance(m, str) and m.strip() and m.strip() not in out:
                    out.append(m.strip())
            return out

        own = clean(chains.get(cap))
        used_general = False
        if not own and cap != Capability.GENERAL.value:
            own = clean(chains.get(Capability.GENERAL.value))
            used_general = bool(own)
        if not own:
            return [model]
        chain = own
        if cap == Capability.GENERAL.value or used_general or (model in chain and self.model_source(name) != "config"):
            chain = [model] + [m for m in chain if m != model]
        return chain

    def route_forced(self, name: str) -> bool:
        return name in self._forced

    def route_disabled(self, name: str) -> bool:
        if name in self._forced:
            return not self._forced[name]
        stored = self.settings.get(name).get("enabled")
        return (name in self._default_off) if stored is None else stored is False

    def hidden(self, name: str) -> bool:
        """A local model that has never answered counts as not installed: Settings
        does not list it and the automatic chain skips it until its first answer."""
        return name == LOCAL and not self.health.ever_succeeded(name)

    def local_came_up(self, limit_s: float | None = None, should_stop: Any | None = None) -> bool:
        """For a caller that found no model while the local one was hidden: waits for the model check that is asking
        it now (ModelSweep.wait_for_local) and says whether the local model may be used. After a wait only the
        local model may be added."""
        if LOCAL not in self.providers or self.route_disabled(LOCAL) or not self._wait_names_no_other_host():
            return False
        if self.model_sweep is not None:
            self.model_sweep.wait_for_local(limit_s, should_stop)
        return not self.hidden(LOCAL)

    def _wait_names_no_other_host(self) -> bool:
        """The custom service can run on another computer. A screen that already names another service does not name that
        host, so nothing waits for it then."""
        return stays_here(self, LOCAL) or not any(name != LOCAL for name in self._answering_providers(None))

    def subscription_on(self, name: str) -> bool:
        return name == "codex_subscription" and name in self.providers and not self.route_disabled(name)

    def _owner_sorted(self, names: list[str]) -> list[str]:
        # Orders saved while the subscription was pinned first leave it out; Settings showed it on top.
        order = self.settings.get_chain()["order"] or _ORDER
        rank = {n: i for i, n in enumerate(order if "codex_subscription" in order else ["codex_subscription", *order])}
        return sorted(names, key=lambda n: rank.get(n, len(rank)))

    def fallback_allowed(self, name: str) -> bool:
        saved: bool | None = self.settings.get_chain()["fallback"].get(name)
        if saved is not None:
            return saved
        return self.settings.chain_saved() or name == "mock" or billing(name) != "paid"

    def _can_lead(self, name: str) -> bool:
        p = self.providers.get(name)
        if p is None or name == "mock" or self.route_disabled(name):
            return False
        return configured_now(p)

    def _drop_no_fallback(self, names: list[str]) -> list[str]:
        lead = next((i for i, n in enumerate(names) if self._can_lead(n)), len(names))
        return [n for i, n in enumerate(names) if i <= lead or self.fallback_allowed(n)]

    def privacy_allowed(self, privacy_requirement: str) -> set[str] | None:
        """Providers permitted under a privacy requirement, or None when the
        configuration declares no constraint for it."""
        privacy = self.config.get("privacy_preference", {}).get(privacy_requirement, {})
        allow = privacy.get("allow")
        return set(allow) if allow else None

    def provider_available(self, name: str) -> bool:
        """Whether this provider can accept work now.

        Cached for AVAILABILITY_TTL_S per provider object, so replacing an entry
        in `router.providers` probes again.
        """
        provider = self.providers.get(name)
        if provider is None or self.route_disabled(name):
            return False
        now = time.monotonic()
        cached = self._availability_cache.get(name)
        if cached is not None:
            stamped, probed, result = cached
            if probed is provider and now - stamped < self.AVAILABILITY_TTL_S:
                return result
        return self._probe(name, provider)

    def cached_available(self, name: str) -> bool | None:
        """The last probe result without waiting for a new one.

        Returns the cached value even when it is stale, or None when there is
        none. A stale or missing value starts one background probe per provider.
        """
        provider = self.providers.get(name)
        if provider is None:
            return None
        cached = self._availability_cache.get(name)
        result = cached[2] if cached is not None and cached[1] is provider else None
        fresh = (
            result is not None and time.monotonic() - cast(tuple[float, Any, bool], cached)[0] < self.AVAILABILITY_TTL_S
        )
        if not fresh:
            with self._probing_lock:
                if name in self._probing:
                    return result
                self._probing.add(name)

            def run() -> None:
                try:
                    self._probe(name, provider)
                finally:
                    with self._probing_lock:
                        self._probing.discard(name)

            threading.Thread(target=run, name=f"sai-probe-{name}", daemon=True).start()
        return result

    def provider_eligible(self, name: str, *, privacy_requirement: str) -> bool:
        """The single place that decides whether a provider may be executed.

        AUDIT-CORR-001-D F09: eligible means privacy-allowed and available. A
        privacy-allowed local provider whose available() was False used to be
        called anyway.
        """
        allow = self.privacy_allowed(privacy_requirement)
        if allow is not None and name not in allow:
            return False
        return self.provider_available(name)

    def _settings_order(self) -> list[str]:
        """Every built-in provider this router has, and mock, in the Settings order (ADR-102). The subscription counts
        only while it is on. A provider the saved order does not name comes last, in the built-in order. Asks no
        provider anything."""
        subscription = self.subscription_on("codex_subscription")
        return self._owner_sorted(
            [n for n in (*_ORDER, "mock") if n in self.providers and (subscription or n != "codex_subscription")]
        )

    def _fallback_chain(
        self, *, provider: str | None, privacy_requirement: str, fallback_rule: bool = True
    ) -> list[str]:
        """The providers one call may try, in order. Asks no provider anything: the execution loop checks
        availability, so only providers it reaches pay for the live probe."""
        chain = [n for n in self._settings_order() if not self.hidden(n)]
        if provider and provider in self.providers:
            chain = [provider] + [n for n in chain if n != provider]

        # AUDIT-CORR-001 F09: a local_only request used to fall back to a cloud
        # provider. Nothing excluded here comes back, as fallback or as explicit
        # preference.
        allow = self.privacy_allowed(privacy_requirement)
        if allow is not None:
            chain = [name for name in chain if name in allow]
        return self._drop_no_fallback(chain) if fallback_rule else chain

    def eligible_providers(self, *, privacy_requirement: str = "balanced", wait: bool = False) -> list[str]:
        """The Settings order of the providers that could serve now (present, on, eligible). Sends no request
        to a model.

        Not the fallback rule: callers ask whether a provider the person named
        (a Library consent, a report's model pick) can still serve.

        `wait`: a consent preview waits for the model check of a start (local_came_up). It can take LOCAL_WAIT_S, so
        never under a lock."""
        local_hidden = self.hidden(LOCAL)
        chain = self._fallback_chain(provider=None, privacy_requirement=privacy_requirement, fallback_rule=False)
        found = [
            name
            for name in chain
            if name in self.providers
            and not self.route_disabled(name)
            and self.provider_eligible(name, privacy_requirement=privacy_requirement)
        ]
        nothing = all(name == "mock" for name in found)
        if wait and nothing and local_hidden and self.local_came_up():
            local = self.provider_eligible(LOCAL, privacy_requirement=privacy_requirement)
            return [LOCAL, *found] if local else found
        return found

    def route_refusal(self, name: str, model: str | None) -> str | None:
        """Error code when this (provider, model) must not be called now, else None (RouteHealth.refusal).
        The ChatGPT subscription's usage limit resets on its own, so it only cools down (Owner, 2026-12-10).
        ``model=""`` is a real key (Codex's configured default); only ``None`` skips the check."""
        return None if model is None else self.health.refusal(name, model, lasting=name != "codex_subscription")

    def route_available(self, name: str, model: str | None) -> bool:
        """True when Sai last saw this route succeed (success at/after any failure).

        The subscription, when on, is also open before its first call and after the
        cooldown of a passing failure: a route that is not chosen never succeeds again,
        so it would lose its place to a later provider for good.
        """
        if model is None:
            return False
        state = self.health.get(name, model)
        succeeded, failed = (state.last_success_at, state.last_failure_at) if state else (None, None)
        open_until_refused = state is None or failed is None or state.last_error_code in PASSING_FAILURES
        if self.subscription_on(name) and open_until_refused:
            return self.route_refusal(name, model) is None
        return succeeded is not None and succeeded >= (failed or 0)

    def provider_chain_depleted(self, name: str, models: list[Any]) -> bool:
        """True when every *observed* model of this chain last failed and either is refused now or answered MALFORMED.

        Never-tried models do not count, so they cannot keep a failing provider
        preferred over one with an open route. Any other failure that route_refusal no
        longer refuses counts as open, whether its cooldown ran out, a new key or a
        Settings save lifted it, or it never had one (INVALID_REQUEST), so the provider
        takes its place in the order again (SAI-583). MALFORMED alone keeps the provider
        behind until the route answers (SAI-524).
        """
        observed = 0
        for model in models:
            if model is None:
                continue
            state = self.health.get(name, str(model))
            if state is None:
                continue
            if state.last_success_at is None and state.last_failure_at is None:
                continue
            observed += 1
            if (state.last_success_at or 0) >= (state.last_failure_at or 0):
                return False
            if (
                state.last_error_code != ProviderErrorCode.MALFORMED.value
                and self.route_refusal(name, str(model)) is None
            ):
                return False
        return observed > 0

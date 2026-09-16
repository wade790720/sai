"""ModelRouter — provider-neutral selection + minimal fallback (RUNTIME-001)."""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any, Optional

from sai.models.providers import (
    AnthropicProvider,
    HermesProvider,
    MockProvider,
    OpenAICompatibleProvider,
    OpenAIProvider,
)
from sai.models.schema import (
    CONFIGURATION_ERRORS,
    NO_FALLBACK_ERRORS,
    Capability,
    ModelRequest,
    ModelResponse,
    ProviderErrorCode,
    ProviderStatus,
)
from sai.models.secrets import get_api_key, load_dotenv_once, scrub_secrets
from sai.paths import load_models_config

# Capability → preferred provider order (declared preferences, not learned scores)
CAPABILITY_ROUTES: dict[str, list[str]] = {
    Capability.GENERAL.value: [
        "anthropic",
        "openai",
        "kimi",
        "llama4",
        "qwen",
        "local_openai_compatible",
        "mock",
    ],
    Capability.REASONING.value: [
        "anthropic",
        "openai",
        "kimi",
        "llama4",
        "qwen",
        "local_openai_compatible",
        "mock",
    ],
    Capability.CODING.value: [
        "openai",
        "anthropic",
        "kimi",
        "qwen",
        "llama4",
        "local_openai_compatible",
        "mock",
    ],
    Capability.KNOWLEDGE_EXTRACTION.value: ["anthropic", "openai", "kimi", "qwen", "mock"],
    Capability.VISUAL_DESIGN.value: ["anthropic", "openai", "mock"],
    Capability.FAST.value: [
        "llama4",
        "openai",
        "kimi",
        "qwen",
        "local_openai_compatible",
        "mock",
        "anthropic",
    ],
}


class ModelRouter:
    # How long a provider availability probe is trusted. Short enough that a
    # local endpoint coming up is noticed promptly, long enough that routing
    # does not put an HTTP round trip in front of every request.
    AVAILABILITY_TTL_S = 30.0

    def __init__(self, config: Optional[dict[str, Any]] = None) -> None:
        load_dotenv_once()
        self.config = config or load_models_config()
        self.providers: dict[str, Any] = {"mock": MockProvider()}
        # name -> (monotonic stamp, provider object id, result)
        self._availability_cache: dict[str, tuple[float, int, bool]] = {}
        self._init_providers()

    def _init_providers(self) -> None:
        providers_cfg = self.config.get("providers", {})

        local = providers_cfg.get("local_openai_compatible", {})
        if local.get("enabled", True):
            key_env = local.get("api_key_env", "SAI_LOCAL_API_KEY")
            self.providers["local_openai_compatible"] = OpenAICompatibleProvider(
                name="local_openai_compatible",
                base_url=os.environ.get(
                    "SAI_LOCAL_BASE_URL", local.get("base_url", "http://127.0.0.1:11434/v1")
                ),
                model=os.environ.get("SAI_LOCAL_MODEL", local.get("model", "qwen2.5:7b")),
                api_key=os.environ.get(key_env, os.environ.get("SAI_LOCAL_API_KEY", "ollama")),
                timeout=float(local.get("timeout_seconds", 30)),
                enabled=True,
            )

        # Legacy Chat Completions cloud path (optional)
        cloud = providers_cfg.get("cloud_openai_compatible", {})
        if cloud.get("enabled", False):
            key_env = cloud.get("api_key_env", "OPENAI_API_KEY")
            api_key = get_api_key(key_env) or ""
            if api_key:
                self.providers["cloud_openai_compatible"] = OpenAICompatibleProvider(
                    name="cloud_openai_compatible",
                    base_url=cloud.get("base_url", "https://api.openai.com/v1"),
                    model=cloud.get("model", "gpt-4o-mini"),
                    api_key=api_key,
                    timeout=float(cloud.get("timeout_seconds", 60)),
                    enabled=True,
                )

        hermes_cfg = providers_cfg.get("hermes", {})
        if hermes_cfg.get("enabled", False):
            self.providers["hermes"] = HermesProvider(enabled=True)

        anthropic_cfg = providers_cfg.get("anthropic", {})
        if anthropic_cfg.get("enabled", True):
            self.providers["anthropic"] = AnthropicProvider(
                model=os.environ.get(
                    "ANTHROPIC_MODEL",
                    anthropic_cfg.get("model", "claude-sonnet-5"),
                ),
                health_model=os.environ.get(
                    "ANTHROPIC_HEALTH_MODEL",
                    anthropic_cfg.get("health_model", "claude-haiku-4-5-20251001"),
                ),
                api_key_env=anthropic_cfg.get("api_key_env", "ANTHROPIC_API_KEY"),
                timeout=float(anthropic_cfg.get("timeout_seconds", 60)),
                enabled=True,
            )

        openai_cfg = providers_cfg.get("openai", {})
        if openai_cfg.get("enabled", True):
            self.providers["openai"] = OpenAIProvider(
                model=os.environ.get("OPENAI_MODEL", openai_cfg.get("model", "gpt-5.6-terra")),
                health_model=os.environ.get(
                    "OPENAI_HEALTH_MODEL",
                    openai_cfg.get("health_model", "gpt-5.6-luna"),
                ),
                api_key_env=openai_cfg.get("api_key_env", "OPENAI_API_KEY"),
                base_url=os.environ.get(
                    "OPENAI_BASE_URL",
                    openai_cfg.get("base_url", "https://api.openai.com/v1"),
                ),
                timeout=float(openai_cfg.get("timeout_seconds", 60)),
                enabled=True,
            )

        # Named OpenAI-compatible cloud slots (Kimi K3, Llama 4 / Groq, Qwen / DashScope, …)
        for name in ("kimi", "llama4", "qwen"):
            cfg = providers_cfg.get(name) or {}
            if not cfg.get("enabled", False):
                continue
            if cfg.get("type", "openai_compatible") != "openai_compatible":
                continue
            key_env = str(cfg.get("api_key_env") or "")
            api_key = get_api_key(key_env) if key_env else None
            # Aliases
            if name == "kimi" and not api_key:
                api_key = get_api_key("KIMI_API_KEY")
            if name == "qwen" and not api_key:
                api_key = get_api_key("QWEN_API_KEY")
            defaults = {
                "kimi": ("https://api.moonshot.ai/v1", "kimi-k3"),
                "llama4": (
                    "https://api.groq.com/openai/v1",
                    "meta-llama/llama-4-scout-17b-16e-instruct",
                ),
                "qwen": (
                    "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
                    "qwen-plus",
                ),
            }
            base_default, model_default = defaults[name]
            self.providers[name] = OpenAICompatibleProvider(
                name=name,
                base_url=os.environ.get(
                    f"{name.upper()}_BASE_URL",
                    cfg.get("base_url", base_default),
                ),
                model=os.environ.get(f"{name.upper()}_MODEL", cfg.get("model", model_default)),
                api_key=api_key or "",
                timeout=float(cfg.get("timeout_seconds", 60)),
                enabled=True,
            )

    def route_model(
        self,
        task_type: str = "default",
        latency_requirement: str = "medium",
        privacy_requirement: str = "balanced",
        complexity: str = "low",
        *,
        capability: Optional[str] = None,
        provider: Optional[str] = None,
    ) -> Any:
        if provider:
            p = self.providers.get(provider)
            if p is not None:
                return p
            return self.providers["mock"]

        rules = self.config.get("routing_rules", {})
        order = list(rules.get(task_type) or rules.get("default") or ["mock"])

        if capability and capability in CAPABILITY_ROUTES:
            order = list(CAPABILITY_ROUTES[capability]) + [p for p in order if p not in CAPABILITY_ROUTES[capability]]

        if complexity == "high" and "complex_reasoning" in rules:
            order = list(rules["complex_reasoning"]) + [p for p in order if p not in rules["complex_reasoning"]]

        privacy = self.config.get("privacy_preference", {}).get(privacy_requirement, {})
        allow = set(privacy.get("allow") or order)

        latency = self.config.get("latency_preference", {}).get(latency_requirement, {})
        prefer = list(latency.get("prefer") or [])

        # AUDIT-CORR-001 F09: privacy is a HARD constraint. `candidates` was
        # correctly filtered and then `candidates + order` appended the
        # unfiltered order straight back, so local_only could select a cloud
        # provider after all.
        candidates = [p for p in prefer + order if p in allow]
        seen: set[str] = set()
        ordered: list[str] = []
        for c in candidates:
            if c not in seen:
                seen.add(c)
                ordered.append(c)

        # Same availability predicate as the fallback chain — checking it in
        # one path and forgetting the other is how F09 survived (AUDIT-CORR-001-D).
        for name in ordered:
            if self.provider_available(name):
                return self.providers[name]
        return self.providers["mock"]

    def privacy_allowed(self, privacy_requirement: str) -> Optional[set[str]]:
        """Providers permitted under a privacy requirement, or None when the
        configuration declares no constraint for it."""
        privacy = self.config.get("privacy_preference", {}).get(privacy_requirement, {})
        allow = privacy.get("allow")
        return set(allow) if allow else None

    def provider_available(self, name: str) -> bool:
        """Is this provider actually able to accept work right now?

        Cached for AVAILABILITY_TTL_S. Not an optimisation detail: for the
        OpenAI-compatible providers `available()` is a live HTTP probe with a
        2s timeout, so asking once per candidate per request would put several
        seconds of network wait in front of every single model call when a
        local endpoint is not listening. The cache is keyed by provider object
        identity too, so swapping `router.providers` (as tests do) is a miss
        rather than a stale hit.
        """
        provider = self.providers.get(name)
        if provider is None:
            return False
        now = time.monotonic()
        cached = self._availability_cache.get(name)
        if cached is not None:
            stamped, obj_id, result = cached
            if obj_id == id(provider) and now - stamped < self.AVAILABILITY_TTL_S:
                return result
        try:
            result = bool(provider.available())
        except Exception:  # noqa: BLE001 — an exploding probe is not available
            result = False
        self._availability_cache[name] = (now, id(provider), result)
        return result

    def _no_eligible_provider(
        self, privacy_requirement: str, allow: Optional[set[str]]
    ) -> ModelResponse:
        """The normalized failure for 'nothing may serve this request'.

        One helper because there are two ways to get here — the privacy
        allowlist emptied the chain, or every candidate turned out to be
        unavailable — and both must fail identically rather than one of them
        quietly falling through to mock.
        """
        return ModelResponse(
            text="",
            provider=None,
            model=None,
            status="error",
            error=(
                "no provider is both permitted by privacy_requirement="
                f"{privacy_requirement!r} and currently available"
            ),
            # NOT_CONFIGURED is the existing normalized code for "no
            # configured provider can serve this" and is already a member of
            # CONFIGURATION_ERRORS.
            error_code=ProviderErrorCode.NOT_CONFIGURED.value,
            metadata={
                "degraded": True,
                "privacy_requirement": privacy_requirement,
                # None when the configuration declares no constraint for this
                # requirement — the chain was then empty purely because
                # nothing is available.
                "privacy_allowed": sorted(allow) if allow is not None else None,
                "attempted_providers": [],
            },
        )

    def provider_eligible(self, name: str, *, privacy_requirement: str) -> bool:
        """The single place that decides whether a provider may be executed.

        AUDIT-CORR-001-D F09: eligibility is privacy AND availability. Being
        present in the registry is not the same as being able to serve a
        request — a local provider that was privacy-allowed but whose
        available() returned False stayed in the executable fallback chain and
        generate_request() called it anyway. Both conditions are checked here
        so no caller can satisfy one and forget the other.
        """
        allow = self.privacy_allowed(privacy_requirement)
        if allow is not None and name not in allow:
            return False
        return self.provider_available(name)

    def _fallback_chain(
        self,
        *,
        provider: Optional[str],
        task_type: str,
        capability: Optional[str],
        latency_requirement: str,
        privacy_requirement: str,
        complexity: str,
    ) -> list[str]:
        primary = self.route_model(
            task_type=task_type,
            latency_requirement=latency_requirement,
            privacy_requirement=privacy_requirement,
            complexity=complexity,
            capability=capability,
            provider=provider,
        )
        chain = [primary.name]
        # Ordered fallback candidates (preferred Anthropic → OpenAI for cloud)
        for name in (
            "anthropic",
            "openai",
            "kimi",
            "llama4",
            "qwen",
            "local_openai_compatible",
            "mock",
        ):
            if name not in chain and name in self.providers:
                chain.append(name)
        if provider and provider in self.providers:
            # Explicit preference first, then remaining fallbacks
            rest = [n for n in chain if n != provider]
            chain = [provider] + rest

        # AUDIT-CORR-001 F09: this list was hardcoded and unfiltered, so a
        # local_only request fell back to Anthropic/OpenAI. A provider excluded
        # by privacy filtering must never be reintroduced — not as a fallback,
        # not as an explicit preference. If nothing is eligible the caller gets
        # an empty chain and must surface unavailability rather than leak.
        #
        # Availability is deliberately NOT checked here. For the
        # OpenAI-compatible providers available() is a live HTTP probe, and
        # filtering the whole chain up front pays that probe for candidates
        # that will never be reached. The execution loop checks eligibility
        # immediately before calling, which gives the same guarantee - no
        # ineligible provider is ever invoked - at the cost of at most one
        # probe per provider actually considered.
        allow = self.privacy_allowed(privacy_requirement)
        if allow is not None:
            chain = [name for name in chain if name in allow]
        return chain

    def generate(
        self,
        prompt: str,
        task_type: str = "default",
        latency_requirement: str = "medium",
        privacy_requirement: str = "balanced",
        complexity: str = "low",
        *,
        provider: Optional[str] = None,
        capability: Optional[str] = None,
        allow_fallback: bool = True,
        system: Optional[str] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        **kwargs: Any,
    ) -> ModelResponse:
        request = ModelRequest(
            prompt=prompt,
            system=system,
            capability=capability or Capability.GENERAL.value,
            temperature=temperature,
            max_tokens=max_tokens,
            metadata=dict(kwargs.get("metadata") or {}),
        )
        return self.generate_request(
            request,
            task_type=task_type,
            latency_requirement=latency_requirement,
            privacy_requirement=privacy_requirement,
            complexity=complexity,
            provider=provider,
            allow_fallback=allow_fallback,
        )

    def generate_request(
        self,
        request: ModelRequest,
        *,
        task_type: str = "default",
        latency_requirement: str = "medium",
        privacy_requirement: str = "balanced",
        complexity: str = "low",
        provider: Optional[str] = None,
        allow_fallback: bool = True,
        model: Optional[str] = None,
        on_attempt: Optional[Any] = None,
    ) -> ModelResponse:
        chain = self._fallback_chain(
            provider=provider,
            task_type=task_type,
            capability=request.capability,
            latency_requirement=latency_requirement,
            privacy_requirement=privacy_requirement,
            complexity=complexity,
        )
        # AUDIT-CORR-001 F09: no eligible provider is an explicit
        # unavailability, not a quiet hop to mock. Falling through here would
        # defeat the constraint the caller asked for.
        allow = self.privacy_allowed(privacy_requirement)
        if not chain:
            return self._no_eligible_provider(privacy_requirement, allow)

        preferred = chain[0] if chain else "mock"
        last: Optional[ModelResponse] = None
        attempted: list[str] = []
        config_failure: Optional[tuple[str, str]] = None  # (provider, code)

        for name in chain:
            p = self.providers.get(name)
            if p is None:
                continue
            # AUDIT-CORR-001-D F09: privacy-allowed is not the same as able to
            # serve a request. An unavailable provider used to stay in the
            # chain and get called anyway; it is now skipped without a single
            # generation call.
            #
            # Skipping is not silence (RUNTIME-002): the caller's preferred
            # provider still did not serve this request, so the response stays
            # degraded exactly as it would have if we had called it and got
            # NOT_CONFIGURED back. Not being configured is precisely why it
            # was skipped.
            if not self.provider_eligible(name, privacy_requirement=privacy_requirement):
                if config_failure is None:
                    config_failure = (name, ProviderErrorCode.NOT_CONFIGURED.value)
                continue
            attempted.append(name)
            model_name = model or getattr(p, "model", name)
            if on_attempt is not None:
                try:
                    on_attempt(
                        {
                            "phase": "start",
                            "provider": name,
                            "model": model_name,
                            "preferred_provider": preferred,
                            "attempted_providers": list(attempted),
                        }
                    )
                except Exception:  # noqa: BLE001
                    pass
            try:
                gen_kwargs = {}
                if model:
                    gen_kwargs["model"] = model
                if hasattr(p, "generate_request"):
                    result = p.generate_request(request, **gen_kwargs)
                else:
                    result = p.generate(request.prompt, **gen_kwargs)
            except Exception as exc:  # noqa: BLE001
                from sai.models.secrets import redact

                result = ModelResponse(
                    text="",
                    provider=name,
                    model=getattr(p, "model", name),
                    status="error",
                    error=redact(str(exc)),
                    error_code=ProviderErrorCode.UNKNOWN.value,
                )

            code = result.error_code
            if code and code in {e.value for e in CONFIGURATION_ERRORS} and config_failure is None:
                config_failure = (name, code)

            meta = dict(result.metadata or {})
            meta["preferred_provider"] = preferred
            meta["attempted_providers"] = list(attempted)
            meta["final_provider"] = result.provider
            if result.status == "ok" and not result.error:
                if config_failure is not None and result.provider != config_failure[0]:
                    meta["degraded"] = True
                    meta["failure_code"] = config_failure[1]
                    meta["failed_provider"] = config_failure[0]
                else:
                    meta["degraded"] = False
                result.metadata = meta
                if on_attempt is not None:
                    try:
                        on_attempt(
                            {
                                "phase": "end",
                                "provider": name,
                                "model": result.model,
                                "ok": True,
                                "error_code": None,
                                "latency_ms": result.latency_ms,
                                "preferred_provider": preferred,
                                "attempted_providers": list(attempted),
                            }
                        )
                    except Exception:  # noqa: BLE001
                        pass
                return result

            meta["degraded"] = bool(config_failure)
            if config_failure:
                meta["failure_code"] = config_failure[1]
                meta["failed_provider"] = config_failure[0]
            result.metadata = meta

            if on_attempt is not None:
                try:
                    on_attempt(
                        {
                            "phase": "end",
                            "provider": name,
                            "model": result.model,
                            "ok": False,
                            "error_code": result.error_code,
                            "error": result.error,
                            "latency_ms": result.latency_ms,
                            "preferred_provider": preferred,
                            "attempted_providers": list(attempted),
                        }
                    )
                except Exception:  # noqa: BLE001
                    pass

            last = result
            if not allow_fallback:
                return result
            if code and code in {e.value for e in NO_FALLBACK_ERRORS}:
                return result
            # TRANSIENT + CONFIGURATION (+ UNKNOWN): try next when allow_fallback
            # NOT_CONFIGURED / AUTH_FAILED / INVALID_MODEL still hop, but degraded metadata is set above

        if last is not None:
            meta = dict(last.metadata or {})
            meta["preferred_provider"] = preferred
            meta["attempted_providers"] = list(attempted)
            meta["final_provider"] = last.provider
            if config_failure:
                meta["degraded"] = True
                meta["failure_code"] = config_failure[1]
                meta["failed_provider"] = config_failure[0]
            last.metadata = meta
            return last
        # Every candidate was skipped as ineligible (AUDIT-CORR-001-D F09):
        # that is the same unavailability as an empty chain, and must not
        # become a silent hop to mock outside the allowlist.
        if not attempted:
            return self._no_eligible_provider(privacy_requirement, allow)
        return self.providers["mock"].generate(request.prompt)

    def provider_statuses(self, *, live: bool = False) -> dict[str, Any]:
        """Safe status map for CLI / future Settings. Never includes keys."""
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
                    capabilities=provider.declared_capabilities()
                    if hasattr(provider, "declared_capabilities")
                    else [],
                )
            else:
                status = provider.status_snapshot(model=model)
                status.last_check = now
            out[name] = status.to_safe_dict()
        return scrub_secrets({"providers": out, "active": self.route_model().name})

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
            except Exception as exc:  # noqa: BLE001
                from sai.models.secrets import redact

                providers[name] = {"available": False, "error": redact(str(exc))}
        active = self.route_model()
        return scrub_secrets({"providers": providers, "active": active.name})

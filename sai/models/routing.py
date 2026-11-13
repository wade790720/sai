"""ModelRouter — provider-neutral selection + minimal fallback (RUNTIME-001)."""

from __future__ import annotations

import logging
import inspect
import os
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional

from sai.models.providers import (
    AnthropicProvider,
    CodexCliProvider,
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
from sai.models.provider_keys import billing
from sai.models.provider_settings import ProviderSettingsStore
from sai.models.route_health import DEFAULT_TIMEOUT_COOLDOWN_S, RouteHealth, check_reason
from sai.models.secrets import get_api_key, get_api_keys, load_dotenv_once, scrub_secrets
from sai.models.call_log import CallLog
from sai.models.usage import UsageLedger, normalize_total_tokens, normalize_usage
from sai.paths import load_models_config


def _reported_tokens(usage: Optional[dict[str, Any]]) -> Optional[dict[str, int]]:
    """Token counts the provider reported for this one call. No price table."""
    if not usage:
        return None
    prompt, completion, _cached = normalize_usage(usage)
    total = normalize_total_tokens(usage)
    return {
        "input_tokens": prompt,
        "output_tokens": completion,
        "total_tokens": total if total is not None else prompt + completion,
    }


# Capability → preferred provider order (declared preferences, not learned scores)
CAPABILITY_ROUTES: dict[str, list[str]] = {
    Capability.GENERAL.value: [
        "anthropic",
        "openai",
        "kimi",
        "groq",
        "qwen",
        "local_openai_compatible",
        "mock",
    ],
    Capability.REASONING.value: [
        "anthropic",
        "openai",
        "kimi",
        "groq",
        "qwen",
        "local_openai_compatible",
        "mock",
    ],
    Capability.CODING.value: [
        "openai",
        "anthropic",
        "kimi",
        "qwen",
        "groq",
        "local_openai_compatible",
        "mock",
    ],
    Capability.KNOWLEDGE_EXTRACTION.value: ["anthropic", "openai", "kimi", "qwen", "mock"],
    Capability.VISUAL_DESIGN.value: ["anthropic", "openai", "mock"],
    Capability.FAST.value: [
        "groq",
        "openai",
        "kimi",
        "qwen",
        "local_openai_compatible",
        "mock",
        "anthropic",
    ],
}


# MODEL-CHAIN-001: a failure that belongs to the key, not the model, skips
# the rest of that provider's chain.
_SKIP_PROVIDER = {ProviderErrorCode.AUTH_FAILED.value, ProviderErrorCode.NOT_CONFIGURED.value}


def _accepts_kwarg(fn: Any, name: str) -> bool:
    """True when `fn` takes keyword `name` (or **kwargs). Adapters that do not are called without it."""
    if fn is None:
        return False
    try:
        params = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == name or p.kind is inspect.Parameter.VAR_KEYWORD for p in params)


class ModelRouter:
    # How long a provider availability probe is trusted. Short enough that a
    # local endpoint coming up is noticed promptly, long enough that routing
    # does not put an HTTP round trip in front of every request.
    AVAILABILITY_TTL_S = 30.0

    def __init__(
        self,
        config: Optional[dict[str, Any]] = None,
        *,
        settings: Optional[ProviderSettingsStore] = None,
        usage: Optional[UsageLedger] = None,
        health: Optional[RouteHealth] = None,
        calls: Optional[CallLog] = None,
    ) -> None:
        load_dotenv_once()
        self.config = config or load_models_config()
        self.providers: dict[str, Any] = {"mock": MockProvider()}
        # name -> (monotonic stamp, provider object id, result)
        self._availability_cache: dict[str, tuple[float, int, bool]] = {}
        # Names with a background probe running, so a burst of status calls
        # starts one probe per provider, not one per call.
        self._probing: set[str] = set()
        self._probing_lock = threading.Lock()
        # name -> on/off the environment fixed; Settings cannot change it.
        self._forced: dict[str, bool] = {}
        # Providers that stay off until Settings turns them on.
        self._default_off: set[str] = set()
        # RUNTIME-SETTINGS-002. All three default to memory-only, so a router
        # built in a test never reads or writes the person's real settings.
        self.settings = settings or ProviderSettingsStore()
        self.usage = usage or UsageLedger()
        self.health = health or RouteHealth()
        self.health.timeout_cooldown_s = self._seconds("timeout_cooldown_seconds", DEFAULT_TIMEOUT_COOLDOWN_S)
        # Wall time for deadlines; a test swaps in a fake clock.
        self.clock: Any = time.monotonic
        # One row per attempt (run, stage, provider, model, ok, latency, tokens); memory-only unless the server gives a path.
        self.calls = calls or CallLog()
        # name -> where its model came from, for the Settings page
        self.model_sources: dict[str, dict[str, Optional[str]]] = {}
        # The last route that actually answered: what "active" means.
        self.last_success: Optional[dict[str, Any]] = None
        self._init_providers()
        self.apply_settings()

    def _pick_model(self, name: str, env_var: str, config_model: str) -> str:
        env_model = (os.environ.get(env_var) or "").strip() or None
        self.model_sources[name] = {
            "env_var": env_var,
            "env_model": env_model,
            "config_model": config_model,
        }
        return env_model or config_model

    def apply_settings(self) -> None:
        """Settings > environment > config. Called at start and after every
        Settings change, so a model switch lands on the next request with no
        restart: only `provider.model` changes, never a key."""
        for name, provider in self.providers.items():
            src = self.model_sources.get(name)
            if src is None or not hasattr(provider, "model"):
                continue
            chosen = self.settings.get(name).get("model")
            provider.model = chosen or src["env_model"] or src["config_model"]

    def model_source(self, name: str) -> str:
        if self.settings.get(name).get("model"):
            return "settings"
        src = self.model_sources.get(name) or {}
        return "environment" if src.get("env_model") else "config"

    #: Default floor for library / essence / reorg / understand long calls (seconds).
    DEFAULT_LIBRARY_CALL_TIMEOUT_S = 120.0

    def library_call_timeout_seconds(self, task_type: Optional[str] = None) -> Optional[float]:
        """Seconds for one library-purpose provider call, else None (keep adapter default).

        LIB-LIBRARY-TIMEOUT-001: config `library_call_timeout_seconds` (default 120).
        Only LIBRARY_USES purposes (library, essence, reorg, …) get the floor; growth
        extraction (`knowledge_extraction`, conversation and source activation) gets
        `growth_call_timeout_seconds` (default 180) and domain reports their own; chat and
        Settings「測試連線」keep each provider's own timeout_seconds.
        """
        from sai.models.provider_chain import routing_task_type

        if task_type == "domain_report":
            # A report article is one long answer (up to 8,000 tokens); 120 s timed out on a real run.
            raw = self.config.get("domain_report_call_timeout_seconds", 300)
        elif task_type == "knowledge_extraction":
            # One growth call on a thinking model took about 96 s (4.5k answer tokens); 60 s voided every run.
            raw = self.config.get("growth_call_timeout_seconds", 180)
        elif not task_type or routing_task_type(task_type) != "library":
            return None
        else:
            raw = self.config.get("library_call_timeout_seconds", self.DEFAULT_LIBRARY_CALL_TIMEOUT_S)
        try:
            value = float(raw)
        except (TypeError, ValueError):
            value = self.DEFAULT_LIBRARY_CALL_TIMEOUT_S
        return value if value > 0 else None

    def _seconds(self, key: str, default: float) -> float:
        try:
            value = float(self.config.get(key, default))
        except (TypeError, ValueError):
            return default
        return value if value > 0 else default

    def chat_deadline_seconds(self) -> float:
        """Total wait for a turn's answer across the whole model chain (config `chat_deadline_seconds`)."""
        return self._seconds("chat_deadline_seconds", 180.0)

    def librarian_deadline_seconds(self) -> float:
        """Most the Librarian may add after an answer (config `librarian_deadline_seconds`)."""
        return self._seconds("librarian_deadline_seconds", 20.0)

    def model_chain(self, name: str, capability: Optional[str] = None) -> list[str]:
        """MODEL-CHAIN-001/002: the models of one provider to try for a capability, in order.

        `providers.<name>.model_chain` in config/models.yaml, keyed by Capability
        value. A capability with no chain of its own uses that provider's GENERAL
        chain (primary still first). GENERAL missing too is `[model]`. A capability
        that HAS a chain — even one model — is never overridden by GENERAL
        (MODEL-CHAIN-002 / GRANT-CHAIN N3). The provider's current model
        (Settings > environment > config) leads the GENERAL chain (and a GENERAL
        fallback); a model chosen in Settings or the environment also moves to
        the front of any other chain that lists it.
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
        if (
            cap == Capability.GENERAL.value
            or used_general
            or (model in chain and self.model_source(name) != "config")
        ):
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
        """A local model that has never answered is not installed: Settings does
        not list it and the automatic chain does not try it. It appears after
        its first answer (the model check probes it at every round)."""
        return name == "local_openai_compatible" and not self.health.ever_succeeded(name)

    def pinned_first(self, name: str) -> bool:
        """The ChatGPT subscription leads whenever it is on: it answers on the
        Owner's plan, and every provider after it can cost money per call."""
        return name == "codex_subscription" and name in self.providers and not self.route_disabled(name)

    def _owner_sorted(self, names: list[str]) -> list[str]:
        """The Owner's order from Settings, after the provider that is pinned first.
        Providers the order does not name keep their built-in order after the named
        ones. The saved order is only read here, so a file that places the
        subscription lower still loads and is never rewritten."""
        rank = {n: i for i, n in enumerate(self.settings.get_chain()["order"])}
        return sorted(names, key=lambda n: (not self.pinned_first(n), rank.get(n, len(rank))))  # stable sort

    def fallback_allowed(self, name: str) -> bool:
        saved = self.settings.get_chain()["fallback"].get(name)
        if saved is not None:
            return saved
        # Nothing saved yet: a used-up free quota or plan must not move the person
        # onto a pay-per-use model without asking. A saved chain keeps its old
        # default. Mock answers only when asked for by name, so it is never billed.
        return self.settings.chain_saved() or name == "mock" or billing(name) != "paid"

    def _can_lead(self, name: str) -> bool:
        p = self.providers.get(name)
        if p is None or name == "mock" or self.route_disabled(name):
            return False
        return not hasattr(p, "configured") or bool(p.configured())

    def _drop_no_fallback(self, names: list[str]) -> list[str]:
        """A provider that is not allowed as fallback is used only when it leads:
        the first provider that is switched on and has its credential. A provider
        without a key cannot answer, so it must not hold the lead from one that can.
        Providers ahead of the lead stay, so their skip is still reported."""
        lead = next((i for i, n in enumerate(names) if self._can_lead(n)), len(names))
        return [n for i, n in enumerate(names) if i <= lead or self.fallback_allowed(n)]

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
                model=self._pick_model(
                    "local_openai_compatible", "SAI_LOCAL_MODEL", local.get("model", "qwen2.5:7b")
                ),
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

        # SAI_CODEX_SUBSCRIPTION: 0 = not registered (no Settings card), 1 = forced on,
        # unset = registered and switched in Settings, off until then. When on, it
        # leads every chain: the point is to answer from the Owner's ChatGPT plan.
        codex_cfg = providers_cfg.get("codex_subscription") or {}
        codex_flag = (os.environ.get("SAI_CODEX_SUBSCRIPTION") or "").strip().lower()
        if codex_flag not in ("0", "false", "off"):
            self.providers["codex_subscription"] = CodexCliProvider(
                model=self._pick_model("codex_subscription", "SAI_CODEX_MODEL", str(codex_cfg.get("model") or "")),
                command=codex_cfg.get("command") or None,
                timeout=float(codex_cfg.get("timeout_seconds", 180)),
                enabled=True,
            )
            if codex_flag in ("1", "true", "on"):
                self._forced["codex_subscription"] = True
            elif not codex_cfg.get("default_on", False):
                self._default_off.add("codex_subscription")

        hermes_cfg = providers_cfg.get("hermes", {})
        if hermes_cfg.get("enabled", False):
            self.providers["hermes"] = HermesProvider(enabled=True)

        anthropic_cfg = providers_cfg.get("anthropic", {})
        if anthropic_cfg.get("enabled", True):
            self.providers["anthropic"] = AnthropicProvider(
                model=self._pick_model(
                    "anthropic", "ANTHROPIC_MODEL", anthropic_cfg.get("model", "claude-sonnet-5")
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
                model=self._pick_model(
                    "openai", "OPENAI_MODEL", openai_cfg.get("model", "gpt-5.6-terra")
                ),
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

        # Named OpenAI-compatible cloud slots (Kimi K3, Groq, Qwen / DashScope,
        # NVIDIA NIM, Cerebras — PROVIDERS-FREE-TIER-001)
        for name in ("kimi", "groq", "qwen", "nvidia", "cerebras"):
            cfg = providers_cfg.get(name) or {}
            if not cfg.get("enabled", False):
                continue
            if cfg.get("type", "openai_compatible") != "openai_compatible":
                continue
            key_env = str(cfg.get("api_key_env") or "")
            # PROVIDERS-FREE-TIER-001: NAME, NAME_2 … NAME_9, rotated on quota / rate limit.
            api_keys = get_api_keys(key_env) if key_env else []
            # Aliases
            if name == "kimi" and not api_keys:
                api_keys = get_api_keys("KIMI_API_KEY")
            if name == "qwen" and not api_keys:
                api_keys = get_api_keys("QWEN_API_KEY")
            defaults = {
                "kimi": ("https://api.moonshot.ai/v1", "kimi-k3"),
                # RUNTIME-SETTINGS-GROQ-001: was the llama4 slot pinned to Llama 4
                # Scout, which Groq retired. The slot is the provider now; the
                # model is whatever Groq serves (the picker lists it live).
                "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
                "qwen": (
                    "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
                    "qwen-plus",
                ),
                "nvidia": ("https://integrate.api.nvidia.com/v1", "meta/llama-3.3-70b-instruct"),
                "cerebras": ("https://api.cerebras.ai/v1", "gpt-oss-120b"),
            }
            base_default, model_default = defaults[name]
            self.providers[name] = OpenAICompatibleProvider(
                name=name,
                base_url=os.environ.get(
                    f"{name.upper()}_BASE_URL",
                    cfg.get("base_url", base_default),
                ),
                model=self._pick_model(name, f"{name.upper()}_MODEL", cfg.get("model", model_default)),
                api_keys=api_keys,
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
            # Unknown name: do not answer from mock. The normal rules below
            # pick a real route. A typo must not be saved as a mock answer.

        rules = self.config.get("routing_rules", {})
        order = list(rules.get(task_type) or rules.get("default") or ["mock"])

        # LIB-ROUTING-RULE-001: library order is authoritative; do not prepend
        # CAPABILITY_ROUTES (FAST would put groq ahead of qwen), latency prefer,
        # or complex_reasoning — those exist for chat, not library consent.
        library = task_type == "library"
        if capability and capability in CAPABILITY_ROUTES and not library:
            order = list(CAPABILITY_ROUTES[capability]) + [p for p in order if p not in CAPABILITY_ROUTES[capability]]

        if not library and complexity == "high" and "complex_reasoning" in rules:
            order = list(rules["complex_reasoning"]) + [p for p in order if p not in rules["complex_reasoning"]]

        privacy = self.config.get("privacy_preference", {}).get(privacy_requirement, {})
        allow = set(privacy.get("allow") or order)

        latency = self.config.get("latency_preference", {}).get(latency_requirement, {})
        prefer = [] if library else list(latency.get("prefer") or [])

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
        if provider is None or self.route_disabled(name):
            return False
        now = time.monotonic()
        cached = self._availability_cache.get(name)
        if cached is not None:
            stamped, obj_id, result = cached
            if obj_id == id(provider) and now - stamped < self.AVAILABILITY_TTL_S:
                return result
        return self._probe(name, provider)

    def _probe(self, name: str, provider: Any) -> bool:
        try:
            result = bool(provider.available())
        except Exception:  # noqa: BLE001 — an exploding probe is not available
            result = False
        self._availability_cache[name] = (time.monotonic(), id(provider), result)
        return result

    def cached_available(self, name: str) -> Optional[bool]:
        """The last probe result without waiting for a new one.

        For status readers that must answer at once (the startup screen waits
        on /v1/status). Returns the cached value even when it is stale, or
        None when there is none yet. A stale or missing value starts one probe
        in a daemon thread; each provider gets its own thread, so the probes
        run in parallel.
        """
        provider = self.providers.get(name)
        if provider is None:
            return None
        cached = self._availability_cache.get(name)
        result = cached[2] if cached is not None and cached[1] == id(provider) else None
        fresh = result is not None and time.monotonic() - cached[0] < self.AVAILABILITY_TTL_S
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
        fallback_rule: bool = True,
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
            "groq",
            "qwen",
            "nvidia",
            "cerebras",
            "local_openai_compatible",
            "mock",
        ):
            if name not in chain and name in self.providers:
                chain.append(name)
        # The subscription is not in the built-in list: it joins only when on,
        # and the sort puts it first.
        if self.pinned_first("codex_subscription") and "codex_subscription" not in chain:
            chain.append("codex_subscription")
        chain = [n for n in self._owner_sorted(chain) if not self.hidden(n)]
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
        # After the privacy filter, so local_only still leads with the local model.
        return self._drop_no_fallback(chain) if fallback_rule else chain

    def eligible_providers(
        self, *, task_type: str = "default", capability: Optional[str] = None,
        privacy_requirement: str = "balanced",
    ) -> list[str]:
        """The routing order of providers that could serve now (present, on, eligible). Calls nothing.

        Not the fallback rule: callers ask whether a provider the person named
        (a Library consent, a report's model pick) can still serve."""
        chain = self._fallback_chain(
            provider=None, task_type=task_type, capability=capability, latency_requirement="medium",
            privacy_requirement=privacy_requirement, complexity="low", fallback_rule=False,
        )
        return [
            name for name in chain
            if name in self.providers and not self.route_disabled(name)
            and self.provider_eligible(name, privacy_requirement=privacy_requirement)
        ]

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
        only_providers: Optional[frozenset[str]] = None,
        deadline_s: Optional[float] = None,
    ) -> ModelResponse:
        started_at = self.clock()
        chain = self._fallback_chain(
            provider=provider,
            task_type=task_type,
            capability=request.capability,
            latency_requirement=latency_requirement,
            privacy_requirement=privacy_requirement,
            complexity=complexity,
        )
        # #25: an explicit pin with fallback off constrains the candidate set,
        # including skips before any attempt. Intersect the existing chain so
        # privacy exclusions and absent/unknown providers cannot be reintroduced.
        if provider is not None and not allow_fallback:
            chain = [name for name in chain if name == provider]
        # LIBRARY-REORG-001 / ADR-081: a consent names its provider. No other
        # provider is ever tried, whatever is skipped (disabled, no key, quota).
        if only_providers is not None:
            chain = [name for name in chain if name in only_providers]
        # MODEL-CHAIN-002: mock answers only when the caller asked for it
        # (provider="mock", only_providers includes mock, or SaiCore prefer_mock
        # which pins provider). An exhausted real chain returns an error.
        explicit_mock = provider == "mock" or (
            only_providers is not None and "mock" in only_providers
        )
        if not explicit_mock:
            chain = [name for name in chain if name != "mock"]
        # AUDIT-CORR-001 F09: no eligible provider is an explicit
        # unavailability, not a quiet hop to mock. Falling through here would
        # defeat the constraint the caller asked for.
        allow = self.privacy_allowed(privacy_requirement)
        if not chain:
            return self._no_eligible_provider(privacy_requirement, allow)

        # RUNTIME-SETTINGS-002.5: the turn is judged against the first route it
        # can actually try. A route still cooling down from an EARLIER turn gets
        # no call on this one (and Settings already shows the next route), so
        # answering past it is not this turn's fallback — unless the caller
        # asked for that provider by name. Same predicate as the loop below.
        def models_of(n: str) -> list[str]:
            # MODEL-CHAIN-001: an explicit model, or no fallback, is one model only.
            if model:
                return [model]
            return self.model_chain(n, request.capability)[: None if allow_fallback else 1]

        preferred = chain[0]
        if not provider:
            preferred = next(
                (
                    n
                    for n in chain
                    if n in self.providers
                    and n != "mock"  # a development answer is never the route itself
                    and not self.route_disabled(n)
                    and self.provider_eligible(n, privacy_requirement=privacy_requirement)
                    and any(self.health.cooling(n, m) is None for m in models_of(n))
                ),
                chain[0],
            )
        last: Optional[ModelResponse] = None
        attempted: list[str] = []  # providers actually called over the network
        config_failure: Optional[tuple[str, str]] = None  # (provider, code)
        # RUNTIME-SETTINGS-002: every hop, in order, with its own reason. The
        # old metadata kept one (provider, code) pair — the first
        # *configuration* failure — so a chain where Anthropic ran out of
        # credit and Kimi merely had no key reported "NOT_CONFIGURED / kimi".
        attempts: list[dict[str, Any]] = []
        root: Optional[dict[str, Any]] = None  # first real reason the chain moved on
        config_codes = {e.value for e in CONFIGURATION_ERRORS}
        # MODEL-CHAIN-001: each move to the next model of the same provider.
        switches: list[dict[str, Any]] = []

        def switch(name: str, frm: str, to: Optional[str], reason: Optional[str]) -> None:
            nonlocal arrived
            arrived = None
            if to is not None:
                arrived = {"provider": name, "from": frm, "to": to, "reason": reason}
                switches.append(arrived)

        def finish(result: ModelResponse, *, ok: bool) -> ModelResponse:
            meta = dict(result.metadata or {})
            meta["preferred_provider"] = preferred
            meta["attempted_providers"] = list(attempted)
            meta["final_provider"] = result.provider
            meta["attempts"] = [dict(a) for a in attempts]
            if switches:
                meta["model_switches"] = [dict(s) for s in switches]
            degraded = config_failure is not None and (
                not ok or result.provider != config_failure[0]
            )
            if ok and result.provider == preferred:
                degraded = False  # answered first try; skipped routes stay in `attempts`
            meta["degraded"] = degraded
            if degraded:
                cause = root or {"provider": config_failure[0], "error_code": config_failure[1]}
                meta["failure_code"] = cause.get("error_code")
                meta["failed_provider"] = cause.get("provider")
            result.metadata = meta
            return result

        for name in chain:
            p = self.providers.get(name)
            if p is None:
                continue
            models = models_of(name)
            model_name = models[0]
            hop: dict[str, Any] = {"provider": name, "model": model_name}
            if self.route_disabled(name):
                # Turned off by the person. Not a failure, not a root cause.
                attempts.append({**hop, "outcome": "SKIPPED_DISABLED"})
                continue
            # AUDIT-CORR-001-D F09: privacy-allowed is not the same as able to
            # serve a request. An unavailable provider is skipped without a
            # single generation call — and the skip is not silence
            # (RUNTIME-002): it still marks the answer degraded.
            if not self.provider_eligible(name, privacy_requirement=privacy_requirement):
                attempts.append(
                    {
                        **hop,
                        "outcome": "SKIPPED_UNAVAILABLE",
                        "error_code": ProviderErrorCode.NOT_CONFIGURED.value,
                    }
                )
                if config_failure is None:
                    config_failure = (name, ProviderErrorCode.NOT_CONFIGURED.value)
                # A missing key further down the chain is not why the
                # preferred provider did not answer; only the preferred
                # provider's own absence is a root cause.
                if root is None and name == preferred:
                    root = attempts[-1]
                continue

            # MODEL-CHAIN-001: provider outside, its models inside. A provider
            # without a model_chain has one model, so this runs once, as before.
            arrived: Optional[dict[str, Any]] = None
            for i, model_name in enumerate(models):
                hop = {"provider": name, "model": model_name}
                nxt = models[i + 1] if i + 1 < len(models) else None
                # A route known to be failing is skipped with no network call.
                # This is what stops two out-of-credit providers costing ~2.5s in
                # front of every single answer.
                cooling = self.health.cooling(name, model_name)
                if cooling is not None:
                    code = cooling.last_error_code
                    attempts.append(
                        {
                            **hop,
                            "outcome": "SKIPPED_COOLDOWN",
                            "error_code": code,
                            "native_code": cooling.last_provider_error_code,
                            "message": cooling.last_safe_error_message,
                            "cooldown_until": cooling.to_dict(time.time())["cooldown_until"],
                        }
                    )
                    if root is None:
                        root = attempts[-1]
                    if code in config_codes and config_failure is None:
                        config_failure = (name, code)
                    last = ModelResponse(
                        text="",
                        provider=name,
                        model=model_name,
                        status="error",
                        error=f"{name}:{model_name} is cooling down after {code}",
                        error_code=code,
                        metadata={"cooldown": True},
                    )
                    if not allow_fallback:
                        return finish(last, ok=False)
                    switch(name, model_name, nxt, code)
                    continue

                remaining: Optional[float] = None
                if deadline_s is not None:
                    remaining = deadline_s - (self.clock() - started_at)
                    if remaining <= 0:
                        attempts.append({**hop, "outcome": "SKIPPED_DEADLINE", "error_code": ProviderErrorCode.TIMEOUT.value})
                        last = ModelResponse(
                            text="",
                            provider=name,
                            model=model_name,
                            status="error",
                            error=f"no answer within the {deadline_s:.0f}s deadline",
                            error_code=ProviderErrorCode.TIMEOUT.value,
                            metadata={"deadline_exceeded": True, "deadline_s": deadline_s},
                        )
                        return finish(last, ok=False)

                if name not in attempted:
                    attempted.append(name)
                if on_attempt is not None:
                    try:
                        on_attempt(
                            {
                                "phase": "start",
                                "provider": name,
                                "model": model_name,
                                "preferred_provider": preferred,
                                "attempted_providers": list(attempted),
                                **({"model_switch": dict(arrived)} if arrived else {}),
                            }
                        )
                    except Exception:  # noqa: BLE001
                        pass
                call_started = time.perf_counter()
                cut_short = False
                try:
                    gen_kwargs: dict[str, Any] = {}
                    if model:
                        gen_kwargs["model"] = model
                    elif len(models) > 1:
                        gen_kwargs["model"] = model_name  # a chain names each model; one model keeps the old call
                    # LIB-LIBRARY-TIMEOUT-001: library / essence long JSON jobs get a floor
                    # above the chat/ping timeout so a free-tier model that passed「測試連線」
                    # is less likely to die mid-extract at 60s.
                    call_timeout = self.library_call_timeout_seconds(task_type)
                    # The deadline shortens a call to what is left of it.
                    if remaining is not None:
                        full = call_timeout if call_timeout is not None else getattr(p, "timeout", None)
                        if full is None or remaining < float(full):
                            call_timeout, cut_short = remaining, True
                    if call_timeout is not None and _accepts_kwarg(getattr(p, "generate_request", None), "timeout"):
                        gen_kwargs["timeout"] = call_timeout
                    if hasattr(p, "generate_request"):
                        result = p.generate_request(request, **gen_kwargs)
                    else:
                        result = p.generate(request.prompt, **gen_kwargs)
                except Exception as exc:  # noqa: BLE001
                    from sai.models.secrets import redact

                    result = ModelResponse(
                        text="",
                        provider=name,
                        model=model_name,
                        status="error",
                        error=redact(str(exc)),
                        error_code=ProviderErrorCode.UNKNOWN.value,
                    )

                code = result.error_code
                ok = result.status == "ok" and not result.error
                rmeta = result.metadata or {}
                self._log_call(name, model_name, result, ok, task_type, request,
                               wall_ms=(time.perf_counter() - call_started) * 1000)
                if ok:
                    self._record_success(name, model_name, result)
                    # Real traffic only — a Settings "Test" is not an answer.
                    self.last_success = {
                        "provider": name,
                        "model": model_name,
                        "latency_ms": result.latency_ms,
                        "at": time.time(),
                    }
                    attempts.append({**hop, "outcome": "SUCCESS", "latency_ms": result.latency_ms})
                else:
                    # A timeout our deadline caused says nothing about the model:
                    # cooling it would skip a healthy model for minutes.
                    if not (cut_short and code == ProviderErrorCode.TIMEOUT.value):
                        self._record_failure(name, model_name, result)
                    attempts.append(
                        {
                            **hop,
                            "outcome": "FAILED",
                            "error_code": code,
                            "native_code": rmeta.get("native_code"),
                            "http_status": rmeta.get("http_status"),
                            "message": result.error,
                            "latency_ms": result.latency_ms,
                        }
                    )
                    if root is None:
                        root = attempts[-1]
                    if code in config_codes and config_failure is None:
                        config_failure = (name, code)

                if on_attempt is not None:
                    try:
                        on_attempt(
                            {
                                "phase": "end",
                                "provider": name,
                                "model": result.model,
                                "ok": ok,
                                "error_code": None if ok else code,
                                "error": None if ok else result.error,
                                "latency_ms": result.latency_ms,
                                "preferred_provider": preferred,
                                "attempted_providers": list(attempted),
                            }
                        )
                    except Exception:  # noqa: BLE001
                        pass

                if ok:
                    return finish(result, ok=True)
                last = result
                if not allow_fallback:
                    return finish(result, ok=False)
                if code and code in {e.value for e in NO_FALLBACK_ERRORS}:
                    return finish(result, ok=False)
                if len(models) > 1 and code == ProviderErrorCode.INVALID_REQUEST.value:
                    return finish(result, ok=False)  # the request itself is wrong; another model will not fix it
                if code in _SKIP_PROVIDER:
                    break  # the key, not the model: the rest of this chain shares it
                switch(name, model_name, nxt, code)
                # TRANSIENT + CONFIGURATION (+ UNKNOWN): try the next model, then the next route.

        if last is not None:
            return finish(last, ok=False)
        # Every candidate was skipped as ineligible (AUDIT-CORR-001-D F09), or
        # MODEL-CHAIN-002 removed the silent mock hop: same explicit failure.
        return self._no_eligible_provider(privacy_requirement, allow)

    def _log_call(self, name: str, model_name: str, result: ModelResponse, ok: bool, task_type: str,
                  request: ModelRequest, *, wall_ms: Optional[float] = None) -> None:
        """Bookkeeping only: a failure to record never changes the call's outcome."""
        try:
            cap = getattr(request, "capability", None)
            self.calls.record(
                provider=name, model=result.model or model_name, ok=ok, error_code=result.error_code,
                latency_ms=result.latency_ms if result.latency_ms is not None else wall_ms, usage=result.usage, mock=bool(getattr(result, "mock", False)),
                task_type=task_type, capability=getattr(cap, "value", cap),
            )
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).warning("model call log: could not record a call", exc_info=True)

    def _record_success(self, name: str, model_name: str, result: ModelResponse) -> None:
        self.health.record_success(name, model_name, result.latency_ms)
        if not result.mock:
            self.usage.record(name, model_name, result.usage)

    def _record_failure(self, name: str, model_name: str, result: ModelResponse) -> None:
        meta = result.metadata or {}
        self.health.record_failure(
            name,
            model_name,
            code=result.error_code,
            native_code=meta.get("native_code"),
            message=result.error,
            latency_ms=result.latency_ms,
            retry_after_s=meta.get("retry_after_s"),
        )

    def check_route(self, name: str, model: Optional[str] = None) -> dict[str, Any]:
        """Test one route with the smallest real request. Clears that route's
        cooldown first — a person pressing Test is the manual recheck."""
        p = self.providers.get(name)
        if p is None:
            raise KeyError(name)
        model_name = model or getattr(p, "model", name)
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
        # 16 is the Responses API minimum; every other adapter accepts it.
        # Real calls carry a system message, so the check does too: a model
        # that rejects the system role (DashScope's qwen-mt-*) must fail here.
        req = ModelRequest(prompt="Reply with: ok", system="You are a health check.", max_tokens=16)
        try:
            result = p.generate_request(req, model=model_name)
        except Exception as exc:  # noqa: BLE001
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
            self._record_failure(name, model_name, result)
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

    # -- vision (RUNTIME-CHAT-003C) ---------------------------------------------------

    def vision_models(self, provider: str) -> list[str]:
        """Models of `provider` VERIFIED to read images (config vision_models).
        Declared per model from a live probe, never inferred from the brand."""
        return list(((self.config.get("providers") or {}).get(provider) or {}).get("vision_models") or [])

    def can_see(self, provider: str, model: Optional[str]) -> bool:
        p = self.providers.get(provider)
        return bool(p is not None and getattr(p, "supports_images", False) and model in self.vision_models(provider))

    def vision_routes(self) -> list[dict[str, Any]]:
        """The declared vision routes, in order, each with whether it may be
        used now and the host an image would be sent to. Fallback routes are
        listed only when the config explicitly allows them (a fallback sends
        the person's image to a second company)."""
        from urllib.parse import urlsplit

        cfg = self.config.get("vision") or {}
        if not cfg.get("enabled", False):
            return []
        routes = list(cfg.get("routes") or [])
        if not cfg.get("allow_fallback", False):
            routes = routes[:1]
        out: list[dict[str, Any]] = []
        for r in routes:
            name, model = str(r.get("provider") or ""), str(r.get("model") or "")
            p = self.providers.get(name)
            reason: Optional[str] = None
            if p is None or (hasattr(p, "configured") and not p.configured()):
                reason = ProviderErrorCode.NOT_CONFIGURED.value
            elif not self.can_see(name, model):
                reason = ProviderErrorCode.VISION_UNSUPPORTED.value
            elif self.route_disabled(name):
                reason = "DISABLED"
            elif self.health.cooling(name, model):
                reason = "COOLING_DOWN"
            host = urlsplit(str(getattr(p, "base_url", "") or "")).hostname if p is not None else None
            out.append({"provider": name, "model": model, "egress_host": host, "eligible": reason is None,
                        "reason": reason})
        return out

    def _seed_with_subscription(self, names: list[str]) -> list[str]:
        """CAPABILITY_ROUTES / routing_rules lists omit codex_subscription. When the
        ChatGPT subscription is on, append it so _owner_sorted / pinned_first can
        lead — same inject _fallback_chain and the library path already use
        (ADR-102 / SAI-363). Without this, predicted_answer_route and chat-shaped
        active_answer_route skip the subscription and land on the next free-tier
        house (often qwen), while Settings next_route and generate_request lead
        with Codex.
        """
        order = list(names)
        if self.pinned_first("codex_subscription") and "codex_subscription" not in order:
            order.append("codex_subscription")
        return self._drop_no_fallback(self._owner_sorted(order))

    def predicted_answer_route(self) -> Optional[dict[str, Any]]:
        """RUNTIME-CHAT-003D: the engine the next ordinary chat turn would try
        first (configured, enabled, not cooling down) and the host that would
        receive the prompt — including any text derived from an image. A
        prediction: a failing engine hands the turn to the next one."""
        from urllib.parse import urlsplit

        # The declared order only: no availability probe — disclosing where
        # text WOULD go must not itself reach out to any provider.
        for name in self._seed_with_subscription(CAPABILITY_ROUTES[Capability.GENERAL.value]):
            p = self.providers.get(name)
            if name == "mock" or p is None:
                continue
            if hasattr(p, "configured") and not p.configured():
                continue
            model = getattr(p, "model", None)
            if self.route_disabled(name) or self.health.cooling(name, model):
                continue
            base = getattr(p, "base_url", None) or {"anthropic": "https://api.anthropic.com"}.get(name, "")
            host = urlsplit(str(base)).hostname
            return {"provider": name, "model": model, "egress_host": host,
                    "external": host not in (None, "127.0.0.1", "localhost", "::1")}
        return None

    #: Account / quota / model refusals that keep failing after a short cooldown.
    LASTING_ROUTE_ERRORS = frozenset({
        ProviderErrorCode.BILLING_REQUIRED.value,
        ProviderErrorCode.AUTH_FAILED.value,
        ProviderErrorCode.QUOTA_EXHAUSTED.value,
        ProviderErrorCode.INVALID_MODEL.value,
    })

    def route_refusal(self, name: str, model: Optional[str]) -> Optional[str]:
        """Error code when this (provider, model) must not be called now, else None.

        Cooling (any prior failure still in its wait) and lasting account/quota/model
        refusals that no success has followed. Used by active_answer_route and by the
        library model-chain walk so a known-dead free-tier model is not hit again
        before the walk can reach an open model (or the next house).

        ``model=""`` is a real key (Codex's configured default). Only ``None`` means
        "no model named" and skips the check.
        """
        if model is None:
            return None
        cooling = self.health.cooling(name, model)
        if cooling is not None:
            return getattr(cooling, "last_error_code", None) or ProviderErrorCode.PROVIDER_ERROR.value
        state = self.health.get(name, model)
        if (
            state is not None
            and state.last_error_code in self.LASTING_ROUTE_ERRORS
            and (state.last_failure_at or 0) > (state.last_success_at or 0)
        ):
            return state.last_error_code
        return None

    def route_available(self, name: str, model: Optional[str]) -> bool:
        """True when Sai last saw this route succeed (success at/after any failure).

        ``model=""`` is Codex's configured default (config ``model: ""``). Health
        records successes under that key. A never-tried empty default still counts
        as an open route: otherwise ``active_answer_route(chain=True)`` prefers a
        later free-tier house with any past AVAILABLE model over a pinned
        subscription that has no named-model success (SAI-363 residual).
        """
        if model is None:
            return False
        state = self.health.get(name, model)
        if model == "":
            if state is None or (
                state.last_success_at is None and state.last_failure_at is None
            ):
                return True
            return (state.last_success_at or 0) >= (state.last_failure_at or 0)
        if state is None or state.last_success_at is None:
            return False
        return (state.last_success_at or 0) >= (state.last_failure_at or 0)

    def provider_chain_depleted(self, name: str, models: list[Any]) -> bool:
        """True when every *observed* model of this chain last failed.

        Never-tried models do not keep a half-dead house preferred while another
        configured house still has an open route (library / essence selection).
        """
        observed = 0
        for model in models:
            if not model:
                continue
            state = self.health.get(name, str(model))
            if state is None:
                continue
            if state.last_success_at is None and state.last_failure_at is None:
                continue
            observed += 1
            if (state.last_success_at or 0) >= (state.last_failure_at or 0):
                return False
        return observed > 0

    def active_answer_route(
        self, *, chain: bool = False, task_type: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """The engine that is actually answering now (Owner 2026-10-28: 哪個模型有啟動送哪個).

        Same filters as predicted_answer_route (configured, enabled, not cooling down), and
        it also skips a route whose latest outcome is a lasting failure that no success has
        followed: an account that needs payment, a rejected key, a used-up quota or an
        invalid model. Those routes come back after their cooldown and fail again, so the
        chat really answers from the next one. Calls no provider.

        Order: with task_type, routing_rules[task_type] (else default); without task_type,
        the chat GENERAL capability order — unchanged for ordinary chat. Library uses pass
        task_type="library". The YAML list is the seed; Owner Settings order then applies
        (ADR-102). The ChatGPT subscription is absent from that YAML list, so when it is
        on it is appended here before sorting — the same inject _fallback_chain already
        does — otherwise pinned_first cannot surface it (SAI-363).

        LIB-GRANT-CHAIN-001 (ADR-087): with chain=True a provider is usable when any model
        of its GENERAL chain is. The result names that model and the whole chain.

        When chain=True, prefer a provider that still has an AVAILABLE model (last call
        succeeded). If every observed model of a house last failed, skip that house while
        another configured house still has an open model — never-tried siblings of
        exhausted free-tier codes no longer trap library / essence on a dead chain.
        """
        from urllib.parse import urlsplit

        def usable(name: str, model: Optional[str]) -> bool:
            return self.route_refusal(name, model) is None

        if task_type:
            rules = self.config.get("routing_rules", {}) or {}
            order = list(
                rules.get(task_type)
                or rules.get("default")
                or CAPABILITY_ROUTES[Capability.GENERAL.value]
            )
        else:
            order = list(CAPABILITY_ROUTES[Capability.GENERAL.value])
        # YAML / CAPABILITY_ROUTES omit the subscription; inject when on (ADR-102).
        order = self._seed_with_subscription(order)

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

        proven: Optional[dict[str, Any]] = None
        healthy_fallback: Optional[dict[str, Any]] = None
        depleted_fallback: Optional[dict[str, Any]] = None
        for name in order:
            p = self.providers.get(name)
            if name == "mock" or p is None:
                continue
            if hasattr(p, "configured") and not p.configured():
                continue
            if self.route_disabled(name):
                continue
            models = self.model_chain(name) if chain else [getattr(p, "model", None)]
            found = [m for m in models if usable(name, m)]
            if not found:
                continue
            if not chain:
                return make_entry(name, models, found, [])
            avail = [m for m in found if self.route_available(name, m)]
            entry = make_entry(name, models, found, avail)
            if avail and proven is None:
                proven = entry
            if self.provider_chain_depleted(name, list(models)):
                if depleted_fallback is None:
                    depleted_fallback = entry
            elif healthy_fallback is None:
                healthy_fallback = entry
        if not chain:
            return None
        return proven or healthy_fallback or depleted_fallback

    def generate_vision(self, request: ModelRequest, *, provider: str, model: str) -> ModelResponse:
        """One call to one declared vision route — no fallback here; the caller
        walks the routes and records every attempt it makes."""
        if not request.images or not self.can_see(provider, model):
            return ModelResponse(text="", provider=provider, model=model, status="error",
                                 error="route is not declared vision-capable",
                                 error_code=ProviderErrorCode.VISION_UNSUPPORTED.value)
        try:
            result = self.providers[provider].generate_request(request, model=model)
        except Exception as exc:  # noqa: BLE001
            from sai.models.secrets import redact

            result = ModelResponse(text="", provider=provider, model=model, status="error",
                                   error=redact(str(exc)), error_code=ProviderErrorCode.UNKNOWN.value)
        if result.status == "ok" and not result.error:
            self._record_success(provider, model, result)
        else:
            self._record_failure(provider, model, result)
        return result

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

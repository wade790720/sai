"""ModelRouter settings: provider construction, the model each provider uses, timeouts and deadlines."""

from __future__ import annotations

import os
from collections.abc import Iterable
from typing import Any

from sai.models.providers import (
    AnthropicProvider,
    CodexCliProvider,
    HermesProvider,
    MockProvider,
    OpenAICompatibleProvider,
    OpenAIProvider,
)
from sai.models.routing_state import RouterState
from sai.models.secrets import get_api_key, get_api_keys


class RouterConfig(RouterState):
    def _pick_model(self, name: str, env_var: str, config_model: str) -> str:
        env_model = (os.environ.get(env_var) or "").strip() or None
        self.model_sources[name] = {
            "env_var": env_var,
            "env_model": env_model,
            "config_model": config_model,
        }
        return env_model or config_model

    def apply_settings(self) -> None:
        """Settings > environment > config. Call after every Settings change: the
        next request uses the new model with no restart. Only `provider.model`
        changes, never a key. Waits for a key reload, so the model lands on the providers in use."""
        with self._reload_lock:
            self._apply_models(self.providers)

    def _apply_models(self, providers: dict[str, Any]) -> None:
        for name, provider in providers.items():
            src = self.model_sources.get(name)
            if src is None or not hasattr(provider, "model"):
                continue
            chosen = self.settings.get(name).get("model")
            provider.model = chosen or src["env_model"] or src["config_model"]

    def reload_keys(self, forgive: Iterable[str] = ()) -> None:
        """Build the providers again from the keys saved now and swap them in as one dict. A call already
        running keeps the provider it holds; the next call gets the new one.

        `forgive` names the providers that got a new key: their refusals are lifted in the same step
        as the swap (RouteHealth.forgive), so a failure of the old key cannot land between the two."""
        with self._reload_lock:
            providers = self._build_providers()
            self._apply_models(providers)
            self.providers = providers
            self._availability_cache.clear()
            for name in forgive:
                self.health.forgive(name)

    def model_source(self, name: str) -> str:
        if self.settings.get(name).get("model"):
            return "settings"
        src = self.model_sources.get(name) or {}
        return "environment" if src.get("env_model") else "config"

    DEFAULT_LIBRARY_CALL_TIMEOUT_S = 120.0

    def library_call_timeout_seconds(self, task_type: str | None = None) -> float | None:
        """Seconds for one library-purpose provider call, else None (keep adapter default).

        LIB-LIBRARY-TIMEOUT-001: library purposes use `library_call_timeout_seconds`,
        `library_reorg_names` uses `library_naming_call_timeout_seconds`,
        `knowledge_extraction` uses `growth_call_timeout_seconds` and `library_refine`
        uses `refine_call_timeout_seconds`. Chat and Settings「測試連線」keep each provider's own
        timeout_seconds.
        """
        from sai.models.provider_chain import routing_task_type

        if task_type == "library_refine":
            raw = self.config.get("refine_call_timeout_seconds", 300)
        elif task_type == "knowledge_extraction":
            raw = self.config.get("growth_call_timeout_seconds", 180)
        elif task_type == "library_reorg_names":
            raw = self.config.get("library_naming_call_timeout_seconds", 300)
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

    def _build_providers(self) -> dict[str, Any]:
        providers: dict[str, Any] = {"mock": MockProvider()}
        providers_cfg = self.config.get("providers", {})

        local = providers_cfg.get("local_openai_compatible", {})
        if local.get("enabled", True):
            key_env = local.get("api_key_env", "SAI_LOCAL_API_KEY")
            providers["local_openai_compatible"] = OpenAICompatibleProvider(
                name="local_openai_compatible",
                base_url=os.environ.get("SAI_LOCAL_BASE_URL", local.get("base_url", "http://127.0.0.1:11434/v1")),
                model=self._pick_model("local_openai_compatible", "SAI_LOCAL_MODEL", local.get("model", "qwen2.5:7b")),
                api_key=os.environ.get(key_env, os.environ.get("SAI_LOCAL_API_KEY", "ollama")),
                timeout=float(local.get("timeout_seconds", 30)),
                enabled=True,
            )

        cloud = providers_cfg.get("cloud_openai_compatible", {})
        if cloud.get("enabled", False):
            key_env = cloud.get("api_key_env", "OPENAI_API_KEY")
            api_key = get_api_key(key_env) or ""
            if api_key:
                providers["cloud_openai_compatible"] = OpenAICompatibleProvider(
                    name="cloud_openai_compatible",
                    base_url=cloud.get("base_url", "https://api.openai.com/v1"),
                    model=cloud.get("model", "gpt-4o-mini"),
                    api_key=api_key,
                    timeout=float(cloud.get("timeout_seconds", 60)),
                    enabled=True,
                )

        codex_cfg = providers_cfg.get("codex_subscription") or {}
        codex_flag = (os.environ.get("SAI_CODEX_SUBSCRIPTION") or "").strip().lower()
        if codex_flag not in ("0", "false", "off"):
            providers["codex_subscription"] = CodexCliProvider(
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
            providers["hermes"] = HermesProvider(enabled=True)

        anthropic_cfg = providers_cfg.get("anthropic", {})
        if anthropic_cfg.get("enabled", True):
            providers["anthropic"] = AnthropicProvider(
                model=self._pick_model("anthropic", "ANTHROPIC_MODEL", anthropic_cfg.get("model", "claude-sonnet-5")),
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
            providers["openai"] = OpenAIProvider(
                model=self._pick_model("openai", "OPENAI_MODEL", openai_cfg.get("model", "gpt-5.6-terra")),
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

        for name in ("kimi", "groq", "qwen", "nvidia", "cerebras"):
            cfg = providers_cfg.get(name) or {}
            if not cfg.get("enabled", False):
                continue
            if cfg.get("type", "openai_compatible") != "openai_compatible":
                continue
            key_env = str(cfg.get("api_key_env") or "")
            # PROVIDERS-FREE-TIER-001: the adapter moves to the next key when one is refused.
            api_keys = get_api_keys(key_env) if key_env else []
            if name == "kimi" and not api_keys:
                api_keys = get_api_keys("KIMI_API_KEY")
            if name == "qwen" and not api_keys:
                api_keys = get_api_keys("QWEN_API_KEY")
            defaults = {
                "kimi": ("https://api.moonshot.ai/v1", "kimi-k3"),
                # RUNTIME-SETTINGS-GROQ-001: the slot is the provider, not a model;
                # the picker lists what Groq serves.
                "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
                "qwen": (
                    "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
                    "qwen-plus",
                ),
                "nvidia": ("https://integrate.api.nvidia.com/v1", "nvidia/nemotron-3.5-lightning-30b-a3b"),
                "cerebras": ("https://api.cerebras.ai/v1", "gpt-oss-120b"),
            }
            base_default, model_default = defaults[name]
            providers[name] = OpenAICompatibleProvider(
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
        return providers

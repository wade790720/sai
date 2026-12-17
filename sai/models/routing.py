"""ModelRouter: provider-neutral selection + minimal fallback (RUNTIME-001)."""

from __future__ import annotations

import threading
import time
from typing import Any, Optional

from sai.models.call_log import CallLog
from sai.models.provider_settings import ProviderSettingsStore
from sai.models.route_health import DEFAULT_TIMEOUT_COOLDOWN_S, RouteHealth
from sai.models.routing_config import RouterConfig
from sai.models.routing_dispatch import RouterDispatch
from sai.models.routing_select import CAPABILITY_ROUTES, RouterSelect
from sai.models.routing_status import RouterStatus
from sai.models.secrets import load_dotenv_once
from sai.models.usage import UsageLedger
from sai.paths import load_models_config

__all__ = ["CAPABILITY_ROUTES", "ModelRouter"]


class ModelRouter(RouterConfig, RouterSelect, RouterDispatch, RouterStatus):
    AVAILABILITY_TTL_S = 30.0
    RECENT_ANSWER_S = 300.0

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
        self._availability_cache: dict[str, tuple[float, Any, bool]] = {}
        self._probing: set[str] = set()
        self._probing_lock = threading.Lock()
        self._reload_lock = threading.Lock()
        self._forced: dict[str, bool] = {}
        self._default_off: set[str] = set()
        # RUNTIME-SETTINGS-002: all three default to memory-only, so a router built
        # in a test never touches the person's real settings.
        self.settings = settings or ProviderSettingsStore()
        self.usage = usage or UsageLedger()
        self.health = health or RouteHealth()
        self.health.timeout_cooldown_s = self._seconds("timeout_cooldown_seconds", DEFAULT_TIMEOUT_COOLDOWN_S)
        self.clock: Any = time.monotonic
        self.calls = calls or CallLog()
        self.model_sources: dict[str, dict[str, Optional[str]]] = {}
        self.last_success: Optional[dict[str, Any]] = None
        self.providers = self._build_providers()
        self.apply_settings()

    def _probe(self, name: str, provider: Any) -> bool:
        try:
            result = bool(provider.available())
        except Exception:
            result = False
        # One slow probe must not stop a provider that has just answered: a real outage
        # fails the next call, and that failure ends this exception.
        if not result and self.health.answered_within(name, self.RECENT_ANSWER_S):
            result = all(getattr(provider, check, bool)() for check in ("enabled", "configured"))
        # The provider itself, not its id: a freed provider's id can be given to the next one.
        self._availability_cache[name] = (time.monotonic(), provider, result)
        return result

"""The state ModelRouter's mixins share, declared once so each mixin passes mypy --strict on its own.

ModelRouter.__init__ sets every attribute. The methods under TYPE_CHECKING are the ones a mixin
calls on another mixin or on ModelRouter itself; they do not exist at run time, and mypy checks
that each real method still matches its line here.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any, ClassVar

from sai.models.call_log import CallLog
from sai.models.provider_settings import ProviderSettingsStore
from sai.models.route_health import RouteHealth
from sai.models.usage import UsageLedger

if TYPE_CHECKING:
    from sai.models.schema import ModelResponse


class RouterState:
    AVAILABILITY_TTL_S: ClassVar[float]
    RECENT_ANSWER_S: ClassVar[float]

    config: dict[str, Any]
    providers: dict[str, Any]
    _availability_cache: dict[str, tuple[float, Any, bool]]
    _probing: set[str]
    _probing_lock: threading.Lock
    _reload_lock: threading.Lock
    _forced: dict[str, bool]
    _default_off: set[str]
    settings: ProviderSettingsStore
    usage: UsageLedger
    health: RouteHealth
    clock: Any
    calls: CallLog
    model_sources: dict[str, dict[str, str | None]]
    last_success: dict[str, Any] | None

    if TYPE_CHECKING:
        # routing.py
        def _probe(self, name: str, provider: Any) -> bool: ...

        # routing_config.py
        def model_source(self, name: str) -> str: ...
        def library_call_timeout_seconds(self, task_type: str | None = None) -> float | None: ...

        # routing_select.py
        def model_chain(self, name: str, capability: str | None = None) -> list[str]: ...
        def route_disabled(self, name: str) -> bool: ...
        def _owner_sorted(self, names: list[str]) -> list[str]: ...
        def route_model(
            self,
            task_type: str = "default",
            latency_requirement: str = "medium",
            privacy_requirement: str = "balanced",
            complexity: str = "low",
            *,
            capability: str | None = None,
            provider: str | None = None,
        ) -> Any: ...
        def privacy_allowed(self, privacy_requirement: str) -> set[str] | None: ...
        def provider_eligible(self, name: str, *, privacy_requirement: str) -> bool: ...
        def _fallback_chain(
            self,
            *,
            provider: str | None,
            task_type: str,
            capability: str | None,
            latency_requirement: str,
            privacy_requirement: str,
            complexity: str,
            fallback_rule: bool = True,
        ) -> list[str]: ...
        def _seed_with_subscription(self, names: list[str]) -> list[str]: ...
        def route_refusal(self, name: str, model: str | None) -> str | None: ...
        def route_available(self, name: str, model: str | None) -> bool: ...
        def provider_chain_depleted(self, name: str, models: list[Any]) -> bool: ...

        # routing_dispatch.py
        def _record_success(self, name: str, model_name: str, result: ModelResponse) -> None: ...
        def _record_failure(self, name: str, model_name: str, result: ModelResponse, *, source: Any = None) -> None: ...

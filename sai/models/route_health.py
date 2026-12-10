"""Per-route health and cooldown (RUNTIME-SETTINGS-002).

A route is (provider, model), never provider alone. The case that forced it:
one DashScope key, `qwen-plus` out of free allocation, `qwen-plus-latest`
answering fine. A provider-level cooldown would have switched off the one
model that worked.

Persisted when given a path (the live runtime: data/settings/route_health.json):
the Settings model picker shows what each model last did. A free quota the
console calls "Exhausted" is invisible to Sai until a call meets it, and
forgetting it on every restart would make the picker lie
(RUNTIME-SETTINGS-MODELS-002). Tests and throwaway routers stay in memory.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from sai.models.errors import refuses_the_key
from sai.models.schema import ProviderErrorCode, error_category

_log = logging.getLogger(__name__)

E = ProviderErrorCode

_BLOCKING = {
    E.AUTH_FAILED.value: 6 * 3600,
    E.BILLING_REQUIRED.value: 30 * 60,
    E.QUOTA_EXHAUSTED.value: 30 * 60,
    E.INVALID_MODEL.value: 60 * 60,
}
_TRANSIENT = {
    E.RATE_LIMITED.value: (20, 300),
    E.NETWORK.value: (15, 120),
    E.PROVIDER_ERROR.value: (15, 120),
    E.UNKNOWN.value: (15, 120),
}
PASSING_FAILURES = frozenset({E.TIMEOUT.value, *_TRANSIENT})
#: Refusals that come back after the cooldown: a route keeps them until it answers again.
LASTING = frozenset(_BLOCKING)
DEFAULT_TIMEOUT_COOLDOWN_S = 300.0

_CHECK_REASON = {
    E.RATE_LIMITED.value: "rate_limit",
    E.QUOTA_EXHAUSTED.value: "quota",
    E.BILLING_REQUIRED.value: "quota",
    E.AUTH_FAILED.value: "auth",
}


def check_reason(code: Optional[str]) -> Optional[str]:
    """rate_limit / quota / auth / provider_error. None when nothing failed."""
    if not code or code == E.NOT_CONFIGURED.value:
        return None
    return _CHECK_REASON.get(code, "provider_error")


def _iso(ts: Optional[float]) -> Optional[str]:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


@dataclass
class RouteState:
    provider: str
    model: str
    last_success_at: Optional[float] = None
    last_failure_at: Optional[float] = None
    last_checked_at: Optional[float] = None
    last_latency_ms: Optional[float] = None
    last_error_code: Optional[str] = None
    last_provider_error_code: Optional[str] = None
    last_safe_error_message: Optional[str] = None
    cooldown_until: Optional[float] = None
    consecutive_failures: int = 0
    unverified_since: Optional[float] = None
    #: The last failure refused the key or the account (errors.refuses_the_key), not this model alone.
    key_refused: bool = False

    def health(self, now: float) -> str:
        cooling = self.cooldown_until is not None and self.cooldown_until > now
        if cooling and self.last_error_code in _BLOCKING:
            return "BLOCKED"
        if cooling:
            return "DEGRADED"
        if self.unverified_since is not None:
            return "UNVERIFIED"
        if self.last_success_at is None and self.last_failure_at is None:
            return "UNKNOWN"
        if (self.last_success_at or 0) >= (self.last_failure_at or 0):
            return "AVAILABLE"
        return "DEGRADED"

    def to_dict(self, now: float) -> dict[str, Any]:
        d = asdict(self)
        for k in ("last_success_at", "last_failure_at", "last_checked_at", "cooldown_until", "unverified_since"):
            d[k] = _iso(d[k])
        if self.cooldown_until is None or self.cooldown_until <= now:
            d["cooldown_until"] = None
        d["health"] = self.health(now)
        d["last_error_category"] = error_category(self.last_error_code)
        return d


class LostCalls:
    """Decides when a passing failure of one refine run cools its model.

    The count belongs to the run, so an old failure or another caller's failure is never part of it."""

    def __init__(self) -> None:
        self.resending = False
        self._answered = False
        self._lost: set[str] = set()

    def answered(self, model: str) -> None:
        self._answered = True
        self._lost.discard(model)

    def cools(self, model: str, *, retry_after: bool) -> bool:
        if retry_after:
            self._lost.add(model)
            return True
        if self.resending and self._answered:
            # The route works, that one window is slow.
            return False
        second = model in self._lost
        self._lost.add(model)
        return second


class RouteHealth:
    def __init__(self, clock: Callable[[], float] = time.time, *, path: Optional[Path] = None) -> None:
        self._clock = clock
        self.timeout_cooldown_s = DEFAULT_TIMEOUT_COOLDOWN_S
        self._routes: dict[tuple[str, str], RouteState] = {}
        self.path = path
        self._lock = threading.RLock()
        if path is not None:
            try:
                names = {f.name for f in fields(RouteState)}
                for row in json.loads(path.read_text(encoding="utf-8")).get("routes") or []:
                    s = RouteState(**{k: v for k, v in row.items() if k in names})
                    self._routes[(s.provider, s.model)] = s
            except FileNotFoundError:
                pass
            except (OSError, ValueError, TypeError, AttributeError, RecursionError) as exc:
                _log.warning("route health not read from %s, starting fresh (%s)", path, type(exc).__name__)

    def _save(self) -> None:
        if self.path is None:
            return
        with self._lock:
            tmp = self.path.with_suffix(f".{os.getpid()}.tmp")
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(json.dumps({"routes": [asdict(s) for s in self._routes.values()]}), encoding="utf-8")
                tmp.replace(self.path)
            except Exception as exc:  # health is a cache, so a failed save must not fail the model call
                _log.warning("route health not saved to %s (%s)", self.path, type(exc).__name__)
                try:
                    tmp.unlink(missing_ok=True)
                except OSError as cleanup_exc:
                    _log.warning("route health temp file %s not removed (%s)", tmp, type(cleanup_exc).__name__)

    def _get(self, provider: str, model: str) -> RouteState:
        key = (provider, model)
        if key not in self._routes:
            self._routes[key] = RouteState(provider=provider, model=model)
        return self._routes[key]

    def get(self, provider: str, model: str) -> Optional[RouteState]:
        return self._routes.get((provider, model))

    def record_success(self, provider: str, model: str, latency_ms: Optional[float]) -> None:
        with self._lock:
            s = self._get(provider, model)
            now = self._clock()
            s.last_success_at = s.last_checked_at = now
            s.last_latency_ms = latency_ms
            s.cooldown_until = None
            s.consecutive_failures = 0
            s.unverified_since = None
            self._save()

    def key_mark(self, provider: str) -> RouteState | None:
        """The route whose key_refused failure covers every model of this provider, until any of its models
        answers or a new key is saved (forgive)."""
        with self._lock:
            states = [s for (p, _), s in self._routes.items() if p == provider]
            answered = max((s.last_success_at or 0 for s in states), default=0)
            marks = [
                s
                for s in states
                if s.key_refused and s.unverified_since is None and (s.last_failure_at or 0) > answered
            ]
            return max(marks, key=lambda s: s.last_failure_at or 0) if marks else None

    def forgive(self, provider: str) -> None:
        """A new key for this provider: lift its cooldowns and lasting refusals. Its routes read UNVERIFIED
        until the next call or the model check."""
        with self._lock:
            now = self._clock()
            for (p, _), s in self._routes.items():
                if p == provider:
                    s.cooldown_until = None
                    s.consecutive_failures = 0
                    s.unverified_since = now
            self._save()

    def ever_succeeded(self, provider: str) -> bool:
        """Has any model of this provider ever answered? Survives restarts when persisted."""
        with self._lock:
            return any(s.last_success_at for (p, _), s in self._routes.items() if p == provider)

    def answered_within(self, provider: str, seconds: float) -> bool:
        """Was this provider's latest call an answer, no more than `seconds` ago?"""
        with self._lock:
            states = [s for (p, _), s in self._routes.items() if p == provider]
            answered = max((s.last_success_at or 0 for s in states), default=0)
            failed = max((s.last_failure_at or 0 for s in states), default=0)
            return answered >= failed and answered > self._clock() - seconds

    def mark_unverified(self, provider: str, model: str) -> None:
        """The model was saved without a test: not failed, just not seen to work yet."""
        with self._lock:
            self._get(provider, model).unverified_since = self._clock()
            self._save()

    def record_failure(
        self,
        provider: str,
        model: str,
        *,
        code: Optional[str],
        native_code: Optional[str] = None,
        message: Optional[str] = None,
        latency_ms: Optional[float] = None,
        retry_after_s: Optional[float] = None,
        http_status: int | None = None,
    ) -> None:
        if code == E.NOT_CONFIGURED.value:
            return
        with self._lock:
            s = self._get(provider, model)
            now = self._clock()
            s.last_failure_at = s.last_checked_at = now
            s.last_latency_ms = latency_ms
            s.last_error_code = code
            s.last_provider_error_code = native_code
            s.last_safe_error_message = message
            s.key_refused = refuses_the_key(code, http_status, native_code)
            s.consecutive_failures += 1
            s.unverified_since = None
            wait: Optional[float] = None
            if code in _BLOCKING:
                wait = _BLOCKING[code]
            elif code == E.TIMEOUT.value:
                wait = self.timeout_cooldown_s
            elif code in _TRANSIENT:
                base, cap = _TRANSIENT[code]
                wait = min(cap, base * 2 ** (s.consecutive_failures - 1))
            if code == E.RATE_LIMITED.value and retry_after_s is not None:
                _, cap = _TRANSIENT[E.RATE_LIMITED.value]
                wait = min(retry_after_s, cap)
            s.cooldown_until = now + wait if wait else None
            self._save()

    def cooling(self, provider: str, model: str) -> Optional[RouteState]:
        """The route's state when it is in cooldown right now, else None."""
        s = self._routes.get((provider, model))
        if s and s.cooldown_until is not None and s.cooldown_until > self._clock():
            return s
        return None

    def refusal(self, provider: str, model: str, *, lasting: bool = True) -> str | None:
        """Error code while the route cools down. With lasting, also while its provider carries a key mark
        (key_mark), or its own LASTING failure has had no answer and no new key since. Else None."""
        cooling = self.cooling(provider, model)
        if cooling is not None:
            return getattr(cooling, "last_error_code", None) or E.PROVIDER_ERROR.value
        if not lasting:
            return None
        mark = self.key_mark(provider)
        if mark is not None:
            return mark.last_error_code
        s = self._routes.get((provider, model))
        if (
            s
            and s.last_error_code in LASTING
            and not s.key_refused
            and s.unverified_since is None
            and (s.last_failure_at or 0) > (s.last_success_at or 0)
        ):
            return s.last_error_code
        return None

    def clear(self, provider: Optional[str] = None, model: Optional[str] = None) -> None:
        """Lift cooldowns, one route, one provider, or all. History stays, so
        the page can still say what went wrong last time."""
        with self._lock:
            for (p, m), s in self._routes.items():
                if (provider is None or p == provider) and (model is None or m == model):
                    s.cooldown_until = None
                    s.consecutive_failures = 0
            self._save()

    def snapshot(self) -> list[dict[str, Any]]:
        now = self._clock()
        with self._lock:
            return [s.to_dict(now) for s in self._routes.values()]

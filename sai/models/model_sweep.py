"""Check every model in each enabled provider's dropdown, in the background.

The Settings model picker must not say 「尚未檢查」: a person opening it wants
to know which models work. One round checks every model the picker lists for
every enabled, configured provider, with the same small request as 測試連線.

A round runs at runtime start and each time the UI opens. It never repeats on
a timer. Results go to route health, so the picker reads them as before.
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional

LOCAL = "local_openai_compatible"

#: A model that answered within this window is not checked again.
SUCCESS_FRESH_S = 6 * 3600
#: A model that failed is checked again only after this window.
FAILURE_FRESH_S = 30 * 60
#: At most this many checks at once. One provider never has two at once:
#: a burst on one key is what trips a rate limit.
WORKERS = 3


class ModelSweep:
    def __init__(
        self,
        router: Any,
        list_models: Callable[[str, Any], list[str]],
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.router = router
        self.list_models = list_models
        self.clock = clock
        self._lock = threading.Lock()
        self._running = False
        self._pending: dict[str, list[str]] = {}  # provider -> models not yet done this round
        self._started_at: Optional[float] = None
        self._finished_at: Optional[float] = None

    # -- what to check -------------------------------------------------------

    def _due(self, name: str, model: str) -> bool:
        s = self.router.health.get(name, model)
        if s is None or s.unverified_since is not None:
            return True
        now = self.clock()
        ok_at, bad_at = s.last_success_at or 0, s.last_failure_at or 0
        if ok_at and ok_at >= bad_at:
            return now - ok_at >= SUCCESS_FRESH_S
        if bad_at:
            return now - bad_at >= FAILURE_FRESH_S
        return True

    def plan(self) -> dict[str, list[str]]:
        """provider -> models to check, current model first. Disabled or
        unconfigured providers are left out: the round never spends a call
        the Owner has not switched on."""
        log = logging.getLogger(__name__)
        out: dict[str, list[str]] = {}
        r = self.router
        for name in r._owner_sorted(list(r.providers)):
            p = r.providers[name]
            if name == "mock" or r.route_disabled(name):
                continue
            if hasattr(p, "configured") and not p.configured():
                continue
            # A local model that never answered is not installed; only ask whether it is up now.
            if name == LOCAL and not r.health.ever_succeeded(name):
                try:
                    if not p.available():
                        continue
                except Exception:  # noqa: BLE001 - a failed probe means "not running"
                    continue
            try:
                listed = list(self.list_models(name, p))
            except Exception:  # noqa: BLE001 - one provider's list must not stop the round
                log.exception("model list failed: %s", name)
                listed = []
            current = str(getattr(p, "model", "") or "")
            models = ([current] if current else []) + [m for m in listed if m and m != current]
            due = [m for m in models if self._due(name, m)]
            if due:
                out[name] = due
        return out

    # -- running -------------------------------------------------------------

    def start(self) -> bool:
        """Start a round in the background. False when one is already running."""
        with self._lock:
            if self._running:
                return False
            self._running = True
            self._pending = {}
            self._started_at = self.clock()
        threading.Thread(target=self._run, name="model-sweep", daemon=True).start()
        return True

    def _check(self, name: str, model: str) -> None:
        try:
            result = self.router.check_route(name, model)
            if not result["ok"]:
                logging.getLogger(__name__).info(
                    "model check failed: %s/%s %s", name, model, result.get("error_code")
                )
        except Exception:  # noqa: BLE001 - one model's crash must not stop the round
            logging.getLogger(__name__).exception("model check crashed: %s/%s", name, model)
        finally:
            with self._lock:
                left = self._pending.get(name) or []
                if model in left:
                    left.remove(model)

    def _run_provider(self, name: str, models: list[str]) -> None:
        for m in models:
            self._check(name, m)

    def run(self) -> None:
        """One round, in the calling thread. `start` runs it in the background."""
        with self._lock:
            self._running = True
        self._run()

    def _run(self) -> None:
        try:
            plan = self.plan()
            with self._lock:
                self._pending = {n: list(ms) for n, ms in plan.items()}
            with ThreadPoolExecutor(max_workers=WORKERS) as pool:
                # Each provider's current model first: it is the one a turn uses.
                list(pool.map(lambda n: self._check(n, plan[n][0]), list(plan)))
                # Then the rest, one queue per provider, so a provider never has two checks at once.
                list(pool.map(lambda n: self._run_provider(n, plan[n][1:]), list(plan)))
        except Exception:  # noqa: BLE001 - a crash must never reach the runtime
            logging.getLogger(__name__).exception("model sweep crashed")
        finally:
            with self._lock:
                self._running = False
                self._pending = {}
                self._finished_at = self.clock()

    def state(self) -> dict[str, Any]:
        """For the picker: which models are still waiting in this round."""
        from sai.models.route_health import _iso

        with self._lock:
            return {
                "running": self._running,
                "checking": {n: list(ms) for n, ms in self._pending.items() if ms},
                "started_at": _iso(self._started_at),
                "finished_at": _iso(self._finished_at),
            }


__all__ = ["ModelSweep", "SUCCESS_FRESH_S", "FAILURE_FRESH_S", "WORKERS"]

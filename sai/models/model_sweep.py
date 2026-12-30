"""Check every model in each enabled provider's dropdown, in the background.

The Settings model picker shows which models work instead of 「尚未檢查」. One
round sends the same small request as 測試連線 to every model the picker lists
for every enabled, configured provider, except a model the router refuses
(cooling, a refused key, a lasting refusal).

A round runs at runtime start and each time the UI opens, never on a timer.
Results go to route health, which the picker reads.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sai.models.base import configured_now
from sai.models.route_health import LASTING

LOCAL = "local_openai_compatible"

#: A model that answered within this window is not checked again.
SUCCESS_FRESH_S = 6 * 3600
#: A model that failed is checked again only after this window.
FAILURE_FRESH_S = 30 * 60
#: At most this many checks at once. One provider never has two at once:
#: a burst on one key is what trips a rate limit.
WORKERS = 3
#: After a round starts, how long a request may wait for the first check of a local model that never answered.
LOCAL_WAIT_S = 15.0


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
        #: A failure of the local model from before this start says nothing: the person starts it beside Sai.
        self._born = clock()
        self._lock = threading.Lock()
        self._running = False
        self._pending: dict[str, list[str]] = {}
        self._started_at: float | None = None
        self._finished_at: float | None = None
        self._local_known = threading.Event()
        self._local_known.set()
        self._wait_until = 0.0

    def wait_for_local(self, limit_s: float | None = None, should_stop: Callable[[], bool] | None = None) -> None:
        """Returns when no first check of the local model is out any more, at the latest LOCAL_WAIT_S after the round
        started or `limit_s` from now. One end for every request, so the calls of one turn do not add up."""
        end = self._wait_until if limit_s is None else min(self._wait_until, time.monotonic() + limit_s)
        while (left := end - time.monotonic()) > 0 and not (should_stop is not None and should_stop()):
            if self._local_known.wait(min(left, 0.1)):
                return

    def _due(self, name: str, model: str) -> bool:
        s = self.router.health.get(name, model)
        if s is not None and s.unverified_since is not None:
            return True
        before = s is not None and (s.last_failure_at or 0) < self._born and s.last_error_code not in LASTING
        if name == LOCAL and s is not None and before and (s.last_failure_at or 0) > (s.last_success_at or 0):
            return True
        if self.router.route_refusal(name, model) is not None:
            return False
        if s is None:
            return True
        now = self.clock()
        ok_at, bad_at = s.last_success_at or 0, s.last_failure_at or 0
        if ok_at and ok_at >= bad_at:
            return now - ok_at >= SUCCESS_FRESH_S
        if bad_at:
            return now - bad_at >= FAILURE_FRESH_S
        return True

    def _models_due(self, name: str) -> list[str]:
        """The models of this provider to check, its current model first. None when it is disabled or unconfigured:
        the round never spends a call the Owner has not switched on."""
        log, r = logging.getLogger(__name__), self.router
        p = r.providers.get(name)
        if p is None or name == "mock" or r.route_disabled(name) or not configured_now(p):
            return []
        if name == LOCAL and not r.health.ever_succeeded(name):
            try:
                if not p.available():
                    return []
            except Exception as exc:
                log.warning("provider check failed, %s left out of the sweep (%s)", name, type(exc).__name__)
                return []
        try:
            listed = list(self.list_models(name, p))
        except Exception:
            log.exception("model list failed: %s", name)
            listed = []
        current = str(getattr(p, "model", "") or "")
        models = ([current] if current else []) + [m for m in listed if m and m != current]
        return [m for m in models if self._due(name, m)]

    def plan(self, *, without: str | None = None) -> dict[str, list[str]]:
        """provider -> models to check, in the Settings order."""
        names = self.router._owner_sorted([n for n in self.router.providers if n != without])
        return {name: due for name in names if (due := self._models_due(name))}

    def start(self) -> bool:
        """Start a round in the background. False when one is already running."""
        with self._lock:
            if self._running:
                return False
            self._running = True
            self._pending = {}
            self._started_at = self.clock()
            self._local_known.clear()
            self._wait_until = time.monotonic() + LOCAL_WAIT_S
        threading.Thread(target=self._run, name="model-sweep", daemon=True).start()
        return True

    def _check(self, name: str, model: str) -> None:
        try:
            result = self.router.check_route(name, model)
            if not result["ok"]:
                logging.getLogger(__name__).info(
                    "model check failed: %s/%s %s", name, model, result.get("error_code")
                )
        except Exception:
            logging.getLogger(__name__).exception("model check crashed: %s/%s", name, model)
        finally:
            if name == LOCAL:
                self._local_known.set()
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
            with ThreadPoolExecutor(max_workers=WORKERS) as pool:
                # The local model first, before any other list is read: a request may be waiting for it.
                local = self._models_due(LOCAL)
                if local:
                    with self._lock:
                        self._pending = {LOCAL: list(local)}
                    first = pool.submit(self._check, LOCAL, local[0])
                else:
                    self._local_known.set()
                plan = self.plan(without=LOCAL)
                with self._lock:
                    self._pending.update({n: list(ms) for n, ms in plan.items()})
                list(pool.map(lambda n: self._check(n, plan[n][0]), list(plan)))
                if local:
                    first.result()
                    plan[LOCAL] = local
                list(pool.map(lambda n: self._run_provider(n, plan[n][1:]), list(plan)))
        except Exception:
            logging.getLogger(__name__).exception("model sweep crashed")
        finally:
            self._local_known.set()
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


__all__ = ["FAILURE_FRESH_S", "SUCCESS_FRESH_S", "WORKERS", "ModelSweep"]

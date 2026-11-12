"""/v1/status must not wait on provider probes; probes refresh in the background."""

from __future__ import annotations

import threading
import time

import pytest

from sai.models import ModelRouter
from sai.runtime.core import SaiCore

pytestmark = pytest.mark.quick


class SlowProvider:
    """MOCK provider whose availability probe takes 2 seconds."""

    model = "slow-v0"

    def __init__(self, result: bool = True, delay: float = 2.0) -> None:
        self.result = result
        self.delay = delay
        self.calls = 0
        self.done = threading.Event()

    def configured(self) -> bool:
        return True

    def enabled(self) -> bool:
        return True

    def available(self) -> bool:
        self.calls += 1
        time.sleep(self.delay)
        self.done.set()
        return self.result


def _core(*providers: tuple[str, SlowProvider]) -> SaiCore:
    router = ModelRouter()
    for name, p in providers:
        router.providers[name] = p
    return SaiCore(router=router, prefer_mock=True, development_mode=True)


def test_status_answers_at_once_while_probes_sleep():
    slow = [(f"slow{i}", SlowProvider()) for i in range(3)]
    core = _core(*slow)
    start = time.perf_counter()
    status = core.safe_status()
    elapsed = time.perf_counter() - start
    assert elapsed < 1.0, elapsed  # under half the 2 s probe it must not wait for; 0.1 s failed 7/10 on a busy machine
    assert status["providers"]["slow0"]["available"] is None
    # The three 2 s probes run in parallel, not one after another.
    t0 = time.perf_counter()
    for _, p in slow:
        assert p.done.wait(3.0)
    assert time.perf_counter() - t0 < 3.0
    assert core.safe_status()["providers"]["slow0"]["available"] is True


def test_stale_cache_refreshes_in_background():
    p = SlowProvider(result=True, delay=0.05)
    core = _core(("slow", p))
    core.safe_status()
    assert p.done.wait(1.0)
    time.sleep(0.05)
    assert core.safe_status()["providers"]["slow"]["available"] is True

    # Expire the cache and change the answer: the stale value comes back at
    # once, the new one on the next status after the background probe.
    p.result, p.done = False, threading.Event()
    name_stamp = core.router._availability_cache["slow"]
    core.router._availability_cache["slow"] = (name_stamp[0] - 3600, *name_stamp[1:])
    assert core.safe_status()["providers"]["slow"]["available"] is True
    assert p.done.wait(1.0)
    time.sleep(0.05)
    assert core.safe_status()["providers"]["slow"]["available"] is False


def test_status_burst_starts_one_probe_per_provider():
    p = SlowProvider(delay=0.3)
    core = _core(("slow", p))
    for _ in range(5):
        core.safe_status()
    assert p.done.wait(1.0)
    assert p.calls == 1


def test_router_still_probes_synchronously():
    p = SlowProvider(result=True, delay=0.05)
    router = ModelRouter()
    router.providers["slow"] = p
    assert router.provider_available("slow") is True
    assert p.calls == 1

"""/v1/status must not wait on provider probes; probes refresh in the background."""

from __future__ import annotations

import threading
import time
import timeit

import pytest

from sai.models import ModelRouter
from sai.runtime.core import SaiCore

pytestmark = pytest.mark.quick


class SlowProvider:
    """MOCK provider whose availability probe takes `delay` seconds, or, with a gate, blocks until the test
    opens the gate."""

    model = "slow-v0"

    def __init__(self, result: bool = True, delay: float = 2.0, gate: threading.Event | None = None) -> None:
        self.result = result
        self.delay = delay
        self.gate = gate
        self.calls = 0
        self.entered = threading.Event()
        self.done = threading.Event()

    def configured(self) -> bool:
        return True

    def enabled(self) -> bool:
        return True

    def available(self) -> bool:
        self.calls += 1
        self.entered.set()
        if self.gate is not None:
            self.gate.wait(10)
        else:
            time.sleep(self.delay)
        self.done.set()
        return self.result


def _core(*providers: tuple[str, SlowProvider]) -> SaiCore:
    router = ModelRouter()
    for name, p in providers:
        router.providers[name] = p
    return SaiCore(router=router, prefer_mock=True, development_mode=True)


def test_status_answers_at_once_while_probes_sleep():
    # Each probe blocks until the test opens its gate, so "did not wait" needs no clock: status must return
    # while every probe is still blocked, and all three probes must be blocked at the same time (in parallel).
    gate = threading.Event()
    slow = [(f"slow{i}", SlowProvider(gate=gate)) for i in range(3)]
    core = _core(*slow)
    try:
        status = core.safe_status()
        assert not any(p.done.is_set() for _, p in slow), "status waited for a probe"
        assert status["providers"]["slow0"]["available"] is None
        for _, p in slow:
            assert p.entered.wait(10), "the probes do not run in parallel"
        assert not any(p.done.is_set() for _, p in slow)
        # A gate cannot see a fixed delay inside status itself. The probes are in flight, so these calls start no
        # new ones; the best of 5 is far under 0.2 s even on a busy machine.
        assert min(timeit.repeat(core.safe_status, number=1, repeat=5)) < 0.2
    finally:
        gate.set()
    for _, p in slow:
        assert p.done.wait(10)
    deadline = time.monotonic() + 10  # the probe thread stores its result just after done is set
    while core.safe_status()["providers"]["slow0"]["available"] is not True and time.monotonic() < deadline:
        time.sleep(0.02)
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

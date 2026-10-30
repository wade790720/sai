"""AUDIT-006 — Throttling.RateQuota is a rate limit, and Retry-After is capped.

Both tests fail on the pre-fix code for the reason the ticket names. No network
and no provider keys: the router talks to an httpx mock, and the cooldown test
uses RouteHealth in memory.
"""

from __future__ import annotations

from datetime import datetime

import httpx
import pytest

from sai.models.errors import classify
from sai.models.route_health import RouteHealth, _TRANSIENT
from sai.models.schema import ProviderErrorCode as E
from tests.test_runtime_settings_002 import _router


def test_throttling_ratequota_cools_down_for_seconds_not_the_allocation_end(monkeypatch) -> None:
    """DashScope's Throttling.RateQuota contains 'quota' but it is a rate limit.

    Before the fix it is classified QUOTA_EXHAUSTED, and a one-time allocation
    then sets the cooldown to the expiration date.
    """
    now = [1_000_000.0]

    def limited(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"data": []})
        return httpx.Response(
            429,
            json={"code": "Throttling.RateQuota", "message": "Requests rate limit exceeded, please try again later."},
        )

    router = _router(monkeypatch, qwen=limited, qwen_model="qwen3.8-max", clock=lambda: now[0])
    router.settings.update_quota(
        "qwen", "qwen3.8-max", total=1_000_000, baseline_used=0, expiration="2099-12-31", window="allocation",
    )
    router.generate("hi")
    state = router.health.get("qwen", "qwen3.8-max")
    assert state is not None
    assert classify(429, "Throttling.RateQuota", "") == E.RATE_LIMITED
    assert state.last_error_code == E.RATE_LIMITED.value
    assert state.cooldown_until != datetime(2099, 12, 31).timestamp()
    assert state.cooldown_until is not None
    assert state.cooldown_until - now[0] < 600


def test_retry_after_cannot_cool_a_route_for_a_day() -> None:
    """A Retry-After of 86400 must not park the route until tomorrow."""
    now = 1_000_000.0
    health = RouteHealth(lambda: now)
    health.record_failure("qwen", "qwen3.8-max", code=E.RATE_LIMITED.value, retry_after_s=86400)
    state = health.get("qwen", "qwen3.8-max")
    _, cap = _TRANSIENT[E.RATE_LIMITED.value]
    assert state is not None
    assert state.cooldown_until == pytest.approx(now + cap)
    assert state.cooldown_until != pytest.approx(now + 86400)

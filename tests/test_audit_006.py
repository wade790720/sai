"""AUDIT-006: Throttling.RateQuota is a rate limit, and Retry-After is capped."""

from __future__ import annotations

import httpx
import pytest

from sai.models.errors import classify
from sai.models.route_health import _TRANSIENT, RouteHealth
from sai.models.schema import ProviderErrorCode as E
from tests.test_runtime_settings_002 import Qwen, _router


def test_throttling_ratequota_is_a_rate_limit_and_cools_down_for_seconds(monkeypatch) -> None:
    """DashScope's Throttling.RateQuota contains 'quota' but it is a rate limit."""
    now = [1_000_000.0]

    class LimitedQwen(Qwen):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                return httpx.Response(200, json={"data": []})
            return httpx.Response(
                429,
                json={
                    "code": "Throttling.RateQuota",
                    "message": "Requests rate limit exceeded, please try again later.",
                },
            )

    router = _router(monkeypatch, qwen=LimitedQwen(), qwen_model="qwen3.8-max", clock=lambda: now[0])
    router.generate("hi")
    state = router.health.get("qwen", "qwen3.8-max")
    assert state is not None
    assert classify(429, "Throttling.RateQuota", "") == E.RATE_LIMITED
    assert state.last_error_code == E.RATE_LIMITED.value
    assert state.cooldown_until is not None
    assert state.cooldown_until - now[0] < 600


def test_retry_after_cannot_cool_a_route_for_a_day() -> None:
    now = 1_000_000.0
    health = RouteHealth(lambda: now)
    health.record_failure("qwen", "qwen3.8-max", code=E.RATE_LIMITED.value, retry_after_s=86400)
    state = health.get("qwen", "qwen3.8-max")
    _, cap = _TRANSIENT[E.RATE_LIMITED.value]
    assert state is not None
    assert state.cooldown_until == pytest.approx(now + cap)
    assert state.cooldown_until != pytest.approx(now + 86400)

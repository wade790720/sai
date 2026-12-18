"""growth() on a fake clock: the verdict depends only on the cost model, so these never flake.

CI run 48303563118 timed a linear scan 25x slower under load; its log is gone, so either the ratio guard or the old
20 s cap tripped. These tests model the ratio case: a spike over the three large readings reads x25.6 here.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from tests import timing
from tests.timing import LINEAR_8X, growth

pytestmark = pytest.mark.quick

SMALL, LARGE = 1_000, 8_000


def scan(
    monkeypatch, cost: Callable[[int], float], *, slow_large: int = 0, slow_small: int = 0, factor: float = 3.2
) -> Callable[[int], None]:
    """A scan whose call on n advances the fake clock by cost(n), times `factor` for the first slow calls.

    The calibration call on the small input counts as the first `slow_small` call.
    """
    state = {"now": 0.0, LARGE: 0, SMALL: 0}
    slow = {LARGE: slow_large, SMALL: slow_small}
    monkeypatch.setattr(timing, "clock", lambda: state["now"])

    def fn(n: int) -> None:
        state[n] += 1
        state["now"] += cost(n) * (factor if state[n] <= slow[n] else 1.0)

    return fn


def linear(n: int) -> float:
    return n / SMALL * 0.1


def quadratic(n: int) -> float:
    return (n / SMALL) ** 2 * 0.1


def test_a_linear_scan_passes_when_load_covers_the_first_three_large_runs(monkeypatch):
    ratio, small, large = growth(scan(monkeypatch, linear, slow_large=3), SMALL, LARGE)
    assert ratio < LINEAR_8X and (small, large) == pytest.approx((0.1, 0.8))


@pytest.mark.parametrize("slow_small", [0, 3])
def test_a_quadratic_scan_fails_even_when_load_slows_its_first_small_runs(monkeypatch, slow_small):
    ratio, _, _ = growth(scan(monkeypatch, quadratic, slow_small=slow_small), SMALL, LARGE)
    assert ratio >= LINEAR_8X


def test_a_quadratic_on_top_of_linear_work_fails_once_it_is_over_the_documented_share(monkeypatch):
    """At 8x and LINEAR_8X 24, quadratic work 3.2 times the linear work at the large size is flagged; raise either and a real quadratic passes."""

    def mixed(r: float) -> Callable[[int], float]:
        return lambda n: linear(n) + r * linear(LARGE) * (n / LARGE) ** 2

    assert growth(scan(monkeypatch, mixed(3.3)), SMALL, LARGE)[0] >= LINEAR_8X
    assert growth(scan(monkeypatch, mixed(3.1)), SMALL, LARGE)[0] < LINEAR_8X


def test_a_load_that_never_lets_up_on_the_large_runs_still_fails(monkeypatch):
    ratio, _, _ = growth(scan(monkeypatch, linear, slow_large=9), SMALL, LARGE)
    assert ratio >= LINEAR_8X

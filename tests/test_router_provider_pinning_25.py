"""Issue #25: an explicit provider with allow_fallback=False must never call another provider.

The Chief Architect's proposed contract. The router does not meet it yet when the
pinned provider is skipped before any attempt (disabled, or not configured). Those
cases are strict xfail: they document the gap, and they turn into failures, as a
reminder, the moment the router is fixed. The quota case already holds: with
allow_fallback=False the model chain is one model, so the quota skip never runs.

No provider is called over the network: every provider's generate is replaced by a
recorder, and the test environment holds no keys.
"""

from __future__ import annotations

import pytest

from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest

PINNED = "openai"


def _router():
    router = ModelRouter()
    called: list[str] = []
    for name, provider in router.providers.items():
        original = provider.generate
        provider.generate = (lambda *a, _n=name, _o=original, **k: (called.append(_n), _o(*a, **k))[1])
    return router, called


def _pinned(router):
    return router.generate_request(ModelRequest(prompt="x"), provider=PINNED, allow_fallback=False)


@pytest.mark.xfail(strict=True, reason="#25: a pinned provider that is not configured is skipped, and the chain goes on")
def test_unconfigured_pinned_provider_calls_no_other_provider():
    router, called = _router()
    assert not router.provider_eligible(PINNED, privacy_requirement="balanced")  # no key in tests
    _pinned(router)
    assert set(called) <= {PINNED}


@pytest.mark.xfail(strict=True, reason="#25: a pinned provider the person disabled is skipped, and the chain goes on")
def test_disabled_pinned_provider_calls_no_other_provider(monkeypatch):
    router, called = _router()
    monkeypatch.setattr(router, "route_disabled", lambda name: name == PINNED)
    _pinned(router)
    assert set(called) <= {PINNED}


def test_over_quota_pinned_provider_calls_no_other_provider(monkeypatch):
    """Holds today: with allow_fallback=False the chain is one model, so no quota skip."""
    router, called = _router()
    monkeypatch.setattr(router, "provider_eligible", lambda name, **_k: True)
    monkeypatch.setattr(router, "quota_state", lambda name, model: "EXPIRED" if name == PINNED else None)
    _pinned(router)
    assert set(called) <= {PINNED}


def test_only_providers_already_holds_for_every_skip(monkeypatch):
    """The guard the library uses (PR #23): a filtered chain cannot reach another provider."""
    router, called = _router()
    monkeypatch.setattr(router, "route_disabled", lambda name: name == PINNED)
    router.generate_request(ModelRequest(prompt="x"), provider=PINNED, allow_fallback=False,
                            only_providers=frozenset({PINNED}))
    assert called == []

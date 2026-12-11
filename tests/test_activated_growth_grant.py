"""Growth of an activated source is a library call (ADR-087).

Without a grant it is skipped (grant_missing) and nothing is sent: never normal KNOWLEDGE_EXTRACTION
routing, never mock. With a grant, growth walks only that grant's provider chain.

Mock providers only. No network, no keys, no paid calls.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sai.models.schema import ModelResponse, ProviderErrorCode
from tests.growth_rows import candidate_rows
from tests.test_growth_provider_bind_001 import ChainSpy, assert_only_alpha
from tests.test_living_003 import concept, proposal, service

PAYLOAD = proposal(concepts=[concept("Alpha Idea")])
TEXT = "Alpha Idea is a reusable principle."
TIMEOUT = ProviderErrorCode.TIMEOUT.value



@pytest.mark.parametrize("grant", [
    None,
    {},
    {"provider": "alpha"},
    {"provider": "alpha", "chain": []},
    {"chain": ["a1"]},
], ids=["none", "empty", "no_chain", "empty_chain", "no_provider"])
def test_activated_growth_without_grant_skips_and_calls_nothing(tmp_path: Path, grant: Any) -> None:
    svc = service(tmp_path, PAYLOAD)
    spy = ChainSpy()
    svc.router = spy

    outcome = svc.from_activated_source(run_id="ing_run_1", text=TEXT, source_ref="web:example", title="t",
                                        grant=grant)

    assert outcome.ran is False and outcome.no_change_reason == "grant_missing"
    assert outcome.ok is True
    assert spy.calls == []
    assert candidate_rows(svc) == []


def test_activated_growth_without_grant_never_reaches_a_router_with_a_normal_route(tmp_path: Path) -> None:
    svc = service(tmp_path, PAYLOAD)

    outcome = svc.from_activated_source(run_id="ing_run_1", text=TEXT, source_ref="web:example")

    assert outcome.no_change_reason == "grant_missing"
    assert svc.router.requests == []


class TimeoutSpy(ChainSpy):
    """alpha's first model times out."""

    def generate_request(self, request: Any, **kw: Any) -> ModelResponse:
        if kw.get("provider") == "alpha" and (kw.get("model") or "a1") == "a1":
            self.calls.append({"provider": "alpha", "model": kw.get("model"),
                               "allow_fallback": kw.get("allow_fallback"), "only_providers": kw.get("only_providers")})
            return ModelResponse(text="", provider="alpha", model="a1", status="error", error="timed out",
                                 error_code=TIMEOUT)
        return super().generate_request(request, **kw)


def test_activated_growth_with_grant_walks_only_that_chain(tmp_path: Path) -> None:
    svc = service(tmp_path, PAYLOAD)
    spy = ChainSpy(alpha_fails=("a1",))
    svc.router = spy

    outcome = svc.from_activated_source(run_id="ing_run_1", text=TEXT, source_ref="web:example",
                                        grant={"provider": "alpha", "chain": ["a1", "a2"]})

    assert outcome.ok and outcome.ran and outcome.provider == "alpha" and outcome.model == "a2"
    assert [c["model"] for c in spy.calls] == ["a1", "a2"]
    assert_only_alpha(spy)


def test_a_timeout_stops_the_walk_and_does_not_call_the_next_model(tmp_path: Path) -> None:
    svc = service(tmp_path, PAYLOAD)
    spy = TimeoutSpy()
    svc.router = spy

    outcome = svc.from_activated_source(run_id="ing_run_1", text=TEXT, source_ref="web:example",
                                        grant={"provider": "alpha", "chain": ["a1", "a2"]})

    assert outcome.ok is False and outcome.ran is False
    assert [c["model"] for c in spy.calls] == ["a1"]
    assert_only_alpha(spy)

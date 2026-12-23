"""The route Sai shows before a call is the route the call takes."""

from __future__ import annotations

import pytest

from sai.models.provider_chain import LIBRARY_ROUTE
from sai.models.routing import ModelRouter
from tests.knowledge.test_lib_grant_chain_001 import Fake

LOCAL = "local_openai_compatible"


def _router(*names: str, leaves_out: object = ()) -> ModelRouter:
    router = ModelRouter(
        config={
            "providers": {"mock": {"enabled": True}},
            "privacy_preference": {"balanced": {"allow": [*names]}},
            "library_leaves_out": leaves_out,
        }
    )
    router.providers = {name: Fake(name, f"{name}-1") for name in names}
    router.apply_settings()
    return router


def test_a_local_model_that_never_answered_is_not_named_as_the_route() -> None:
    router = _router(LOCAL)
    assert router._fallback_chain(provider=None, privacy_requirement="balanced") == []
    assert router.predicted_answer_route() is None and router.active_answer_route() is None
    assert router.route_refusals("chat", "GENERAL") == {}

    router.health.record_success(LOCAL, f"{LOCAL}-1", 1.0)
    predicted, active = router.predicted_answer_route(), router.active_answer_route()
    assert predicted and active and predicted["provider"] == active["provider"] == LOCAL


@pytest.mark.parametrize("leaves_out", [LOCAL, [LOCAL]])
def test_one_provider_written_as_text_leaves_out_only_that_provider(leaves_out: object) -> None:
    router = _router("openai", LOCAL, leaves_out=leaves_out)
    router.health.record_success(LOCAL, f"{LOCAL}-1", 1.0)
    assert list(router._answering_providers(LIBRARY_ROUTE)) == ["openai"]
    assert list(router._answering_providers(None)) == ["openai", LOCAL]

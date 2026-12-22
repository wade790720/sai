"""Groq leads the free tiers and Qwen is last, since its free quota ends 2026-12-14.
The ChatGPT subscription, when on, leads every chain."""

from __future__ import annotations

from pathlib import Path

import pytest

from sai.knowledge import auto_growth
from sai.knowledge.library_reorg import LibraryReorg
from sai.models.provider_chain import LIBRARY_ROUTE, LIBRARY_USES, answer_route, routing_task_type
from sai.models.provider_keys import _ORDER
from sai.models.routing import CAPABILITY_ROUTES, ModelRouter
from sai.models.schema import Capability
from sai.runtime.understand import PURPOSE as UNDERSTAND_PURPOSE
from tests.knowledge.test_library_reorg import FILES, _setup

pytestmark = pytest.mark.quick

# Built from the Settings list, so a provider added there must also reach every chat order.
CLOUD = tuple(p for p in _ORDER if p not in ("codex_subscription", "local_openai_compatible"))


def _router_with(monkeypatch, configured: tuple[str, ...]) -> ModelRouter:
    router = ModelRouter()
    keyed = set(configured)
    for name in router.providers:
        if name != "mock":
            monkeypatch.setattr(
                router.providers[name], "configured", lambda _n=name: _n in keyed, raising=False,
            )
            monkeypatch.setattr(
                router.providers[name], "available", lambda _n=name: _n in keyed, raising=False,
            )
    return router


def test_qwen_is_the_last_cloud_provider_of_every_text_order() -> None:
    config = ModelRouter().config
    orders = {f"rule {k}": v for k, v in config["routing_rules"].items()}
    orders |= {f"latency {k}": v["prefer"] for k, v in config["latency_preference"].items()}
    orders |= {f"capability {k}": v for k, v in CAPABILITY_ROUTES.items()}
    orders["settings"] = list(_ORDER)
    for name, order in orders.items():
        # A provider after mock (FAST lists anthropic there) is never the first choice.
        head = order[: order.index("mock")] if "mock" in order else order
        cloud = [p for p in head if p in CLOUD]
        assert "qwen" not in cloud or cloud[-1] == "qwen", (name, order)
    assert config["routing_rules"]["library"] == ["groq", "cerebras", "nvidia", "kimi", "openai", "anthropic", "qwen"]
    assert config["latency_preference"]["medium"]["prefer"][0] == "groq"
    assert _ORDER[:2] == ("codex_subscription", "groq")


def test_library_purposes_map_to_library_rule() -> None:
    for purpose in (
        "library_reorg", "library_refine", auto_growth.PURPOSE, UNDERSTAND_PURPOSE,
        "essence", LIBRARY_ROUTE,
    ):
        assert purpose in LIBRARY_USES
        assert routing_task_type(purpose) == LIBRARY_ROUTE
    assert routing_task_type("default") == "default"
    assert routing_task_type("knowledge_extraction") == "knowledge_extraction"


def test_every_key_set_picks_groq_for_chat_and_library(tmp_path: Path, monkeypatch) -> None:
    library, *_ = _setup(tmp_path, FILES)
    router = _router_with(monkeypatch, ("qwen", "groq", "openai", "anthropic", "kimi"))
    assert router.active_answer_route()["provider"] == "groq"
    assert router.predicted_answer_route()["provider"] == "groq"
    assert router.active_answer_route(task_type="library")["provider"] == "groq"
    assert LibraryReorg(library, router=router).preview()["provider"] == "groq"
    assert auto_growth.route(router)[0] == "groq"
    for task_type, capability in ((UNDERSTAND_PURPOSE, Capability.FAST), ("essence", Capability.GENERAL)):
        assert answer_route(router, task_type=task_type, capability=capability.value)[0] == "groq"
    for task_type in ("default", "knowledge_extraction", "library"):
        eligible = router.eligible_providers(task_type=task_type)
        assert eligible[0] == "groq" and eligible[-1] in ("qwen", "mock"), (task_type, eligible)
        assert eligible.index("qwen") > max(eligible.index(p) for p in ("groq", "kimi", "openai", "anthropic"))


@pytest.mark.parametrize("only", ["groq", "qwen"])
def test_the_one_keyed_provider_serves_the_library(tmp_path: Path, monkeypatch, only: str) -> None:
    library, *_ = _setup(tmp_path, FILES)
    router = _router_with(monkeypatch, (only,))
    assert LibraryReorg(library, router=router).preview()["provider"] == only
    assert auto_growth.route(router)[0] == only


def _chat_order(config: dict, capability: str, rule: str) -> list[str]:
    walked = (
        config["latency_preference"]["medium"]["prefer"] + CAPABILITY_ROUTES[capability] + config["routing_rules"][rule]
    )
    return [p for p in dict.fromkeys(walked) if p in CLOUD]


def test_chat_walks_the_free_tiers_in_the_settings_order() -> None:
    config = ModelRouter().config
    settings = list(CLOUD)
    for order in (
        CAPABILITY_ROUTES[Capability.GENERAL.value],
        config["routing_rules"]["default"],
        config["routing_rules"]["knowledge_extraction"],
    ):
        assert set(CLOUD) <= set(order), set(CLOUD) - set(order)
    assert _chat_order(config, Capability.GENERAL.value, "default") == settings
    assert _chat_order(config, Capability.KNOWLEDGE_EXTRACTION.value, "knowledge_extraction") == settings


@pytest.mark.parametrize(
    "keys",
    [
        ("cerebras", "qwen"),
        ("nvidia", "qwen"),
        ("kimi", "qwen"),
        ("groq", "anthropic"),
        ("cerebras", "anthropic"),
        ("anthropic", "qwen"),
        ("openai", "anthropic", "groq"),
    ],
)
def test_chat_tries_providers_in_the_order_settings_shows(monkeypatch, keys: tuple[str, ...]) -> None:
    """Owner 2026-12-10 (依設定排序): no saved order means the built-in Settings order, paid keys included."""
    from sai.models.provider_keys import control_view

    router = _router_with(monkeypatch, keys)
    view = control_view(router)
    shown = [p for p in view["fallback_order"] if p in keys]
    for task_type in ("default", "knowledge_extraction"):
        assert [p for p in router.eligible_providers(task_type=task_type) if p in keys] == shown, task_type
    assert (router.active_answer_route() or {}).get("provider") == shown[0]
    assert (router.predicted_answer_route() or {}).get("provider") == shown[0]
    assert view["next_route"]["provider"] == shown[0]
    assert shown[0] != "qwen"


def test_building_the_chain_asks_no_provider_whether_it_is_up(monkeypatch) -> None:
    """Every provider the rules name has its place in the Settings order, so no answer could change the chain."""
    router = ModelRouter()
    asked: list[str] = []

    def available(name: str) -> bool:
        asked.append(name)
        return True

    monkeypatch.setattr(router, "provider_available", available)
    chain = router._fallback_chain(
        provider=None,
        task_type="default",
        capability=Capability.GENERAL.value,
        latency_requirement="medium",
        privacy_requirement="balanced",
        complexity="low",
    )
    assert asked == []
    assert chain[0] == router._owner_sorted(chain)[0]

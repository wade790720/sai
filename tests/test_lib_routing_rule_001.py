"""The Settings order is the one thing that orders providers, for chat and for the library."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge import auto_growth
from sai.knowledge.library_reorg import LibraryReorg
from sai.models.provider_chain import LIBRARY_ROUTE, LIBRARY_USES, answer_route, routing_task_type
from sai.models.provider_keys import _ORDER
from sai.models.provider_settings import ProviderSettingsStore
from sai.models.routing import ModelRouter
from sai.models.schema import Capability
from sai.runtime.understand import PURPOSE as UNDERSTAND_PURPOSE
from tests.knowledge.test_library_reorg import FILES, _setup

pytestmark = pytest.mark.quick

LOCAL = "local_openai_compatible"
CLOUD = tuple(p for p in _ORDER if p not in ("codex_subscription", LOCAL))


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


def _provider(route: dict[str, Any] | None) -> str:
    assert route is not None
    return route["provider"]


def test_with_no_saved_order_the_subscription_then_groq_lead_and_qwen_is_the_last_cloud_provider() -> None:
    assert _ORDER[:2] == ("codex_subscription", "groq")
    assert CLOUD[-1] == "qwen"


def test_library_purposes_share_the_library_route() -> None:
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
    assert _provider(router.active_answer_route()) == "groq"
    assert _provider(router.predicted_answer_route()) == "groq"
    assert _provider(router.active_answer_route(task_type="library")) == "groq"
    assert LibraryReorg(library, router=router).preview()["provider"] == "groq"
    assert auto_growth.route(router)[0] == "groq"
    for task_type, capability in ((UNDERSTAND_PURPOSE, Capability.FAST), ("essence", Capability.GENERAL)):
        assert answer_route(router, task_type=task_type, capability=capability.value)[0] == "groq"
    assert router.eligible_providers() == ["groq", "kimi", "anthropic", "openai", "qwen", "mock"]


@pytest.mark.parametrize("only", ["groq", "qwen"])
def test_the_one_keyed_provider_serves_the_library(tmp_path: Path, monkeypatch, only: str) -> None:
    library, *_ = _setup(tmp_path, FILES)
    router = _router_with(monkeypatch, (only,))
    assert LibraryReorg(library, router=router).preview()["provider"] == only
    assert auto_growth.route(router)[0] == only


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
    assert [p for p in router.eligible_providers() if p in keys] == shown
    assert (router.active_answer_route() or {}).get("provider") == shown[0]
    assert (router.predicted_answer_route() or {}).get("provider") == shown[0]
    assert view["next_route"]["provider"] == shown[0]
    assert shown[0] != "qwen"


@pytest.mark.parametrize("named", [None, "qwen", "nope"])
@pytest.mark.parametrize(
    ("saved", "expected"),
    [
        ([], list(CLOUD)),
        (["openai", "qwen"], ["openai", "qwen", "groq", "cerebras", "nvidia", "kimi", "anthropic"]),
    ],
)
def test_building_the_chain_asks_no_provider_whether_it_is_up(
    monkeypatch, saved: list[str], expected: list[str], named: str | None
) -> None:
    """Also when the saved order leaves providers out, and when the call names a provider."""
    router = ModelRouter()
    if saved:
        router.settings.update_chain(order=saved, fallback={})
    asked: list[str] = []

    def probe(name: str) -> bool:
        asked.append(name)
        return False

    for name, provider in router.providers.items():
        monkeypatch.setattr(provider, "available", lambda _n=name: probe(_n), raising=False)
    chain = router._fallback_chain(provider=named, privacy_requirement="balanced", fallback_rule=False)
    assert asked == []
    if named in CLOUD:
        expected = [named, *(n for n in expected if n != named)]
    assert chain == [*expected, "mock"]


def test_only_a_library_route_passes_over_what_the_config_leaves_out(monkeypatch) -> None:
    router = _router_with(monkeypatch, (LOCAL, "qwen"))
    assert router.config["library_leaves_out"] == [LOCAL]
    router.settings.update_chain(order=[LOCAL, "qwen"], fallback={})
    router.health.record_success(LOCAL, "seen", 1.0)
    assert (router.active_answer_route() or {}).get("provider") == LOCAL
    for purpose in LIBRARY_USES:
        assert answer_route(router, task_type=purpose, capability="GENERAL")[0] == "qwen", purpose
    router.config["library_leaves_out"] = []
    assert answer_route(router, task_type="essence", capability="GENERAL")[0] == LOCAL


OLD_RULES = {
    "routing_rules": {"default": ["qwen", "mock"], "library": ["groq", "qwen"], "complex_reasoning": ["anthropic"]},
    "latency_preference": {"medium": {"prefer": ["qwen"]}},
}


def test_an_install_that_keeps_its_old_models_file_and_settings_file_gets_the_same_providers(
    tmp_path: Path, monkeypatch
) -> None:
    settings = tmp_path / "providers.json"
    settings.write_text(
        json.dumps({"providers": {}, "chain": {"version": 1, "order": [LOCAL, "groq", "qwen"]}, **OLD_RULES}),
        encoding="utf-8",
    )
    store = ProviderSettingsStore(settings)
    assert store.skipped_files == 0
    shipped = ModelRouter().config
    assert not OLD_RULES.keys() & shipped.keys()
    old = {k: v for k, v in shipped.items() if k != "library_leaves_out"} | OLD_RULES
    root = tmp_path / "root"
    (root / "config").mkdir(parents=True)
    (root / "config" / "models.yaml").write_text(json.dumps(old), encoding="utf-8")
    monkeypatch.setenv("SAI_ROOT", str(root))
    router = ModelRouter(settings=store)
    assert router.config == old
    for name in (LOCAL, "groq", "qwen"):
        monkeypatch.setattr(router.providers[name], "configured", lambda: True, raising=False)
        monkeypatch.setattr(router.providers[name], "available", lambda: True, raising=False)
    assert router._fallback_chain(provider=None, privacy_requirement="balanced")[:2] == ["groq", "qwen"]
    router.health.record_success(LOCAL, "seen", 1.0)
    assert (router.active_answer_route() or {}).get("provider") == LOCAL
    for purpose in LIBRARY_USES:
        assert answer_route(router, task_type=purpose, capability="GENERAL")[0] == "groq", purpose

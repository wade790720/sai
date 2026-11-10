"""LIB-ROUTING-RULE-001 — library uses resolve via routing_rules.library (qwen first).

Synthetic providers only: no network, no keys, no paid calls.
Callers: pytest only. No production importer. No data-file schema.
User instruction: Failing tests: both qwen+groq keyed → library preview picks qwen;
only groq → groq; chat default order unchanged.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sai.knowledge.activate_growth import PURPOSE as ACTIVATE_PURPOSE
from sai.knowledge.activate_growth import preview as activate_preview
from sai.knowledge.library_reorg import LibraryReorg
from sai.models.provider_chain import LIBRARY_ROUTE, LIBRARY_USES, answer_route, routing_task_type
from sai.models.routing import CAPABILITY_ROUTES, ModelRouter
from sai.models.schema import Capability
from sai.runtime.understand import PURPOSE as UNDERSTAND_PURPOSE
from tests.knowledge.test_library_reorg import FILES, _setup


pytestmark = pytest.mark.quick


def _router_with(monkeypatch, configured: tuple[str, ...]) -> ModelRouter:
    router = ModelRouter()
    keyed = set(configured)
    for name in router.providers:
        if name != "mock":
            # Stub available too: openai-compatible available() probes the
            # network once configured() is True (sandbox refuses egress).
            monkeypatch.setattr(
                router.providers[name], "configured", lambda _n=name: _n in keyed, raising=False,
            )
            monkeypatch.setattr(
                router.providers[name], "available", lambda _n=name: _n in keyed, raising=False,
            )
    return router


def test_library_rule_order_in_config() -> None:
    rules = ModelRouter().config.get("routing_rules") or {}
    # PROVIDERS-FREE-TIER-001 (ADR-091): the free-tier slots follow qwen.
    assert rules["library"] == ["qwen", "cerebras", "nvidia", "groq", "kimi", "openai", "anthropic"]
    # chat / knowledge_extraction unchanged
    assert rules["default"][0:5] == ["anthropic", "openai", "kimi", "groq", "qwen"]
    assert rules["knowledge_extraction"] == ["anthropic", "openai", "kimi", "qwen", "mock"]
    assert CAPABILITY_ROUTES[Capability.GENERAL.value][0:5] == [
        "anthropic", "openai", "kimi", "groq", "qwen",
    ]


def test_library_purposes_map_to_library_rule() -> None:
    for purpose in (
        "library_reorg", "library_refine", ACTIVATE_PURPOSE, UNDERSTAND_PURPOSE,
        "essence", LIBRARY_ROUTE,
    ):
        assert purpose in LIBRARY_USES
        assert routing_task_type(purpose) == LIBRARY_ROUTE
    assert routing_task_type("default") == "default"
    assert routing_task_type("knowledge_extraction") == "knowledge_extraction"


def test_qwen_and_groq_keyed_library_preview_picks_qwen(tmp_path: Path, monkeypatch) -> None:
    library, *_ = _setup(tmp_path, FILES)
    router = _router_with(monkeypatch, ("qwen", "groq", "openai", "anthropic", "kimi"))
    # Chat / GENERAL still prefers anthropic when keyed.
    assert router.active_answer_route()["provider"] == "anthropic"
    assert router.active_answer_route(task_type="library")["provider"] == "qwen"
    assert LibraryReorg(library, router=router).preview()["provider"] == "qwen"
    view = activate_preview(router=router, sources=[{"id": "run1", "content_hash": "a" * 64}])
    assert view["provider"] == "qwen"
    provider, _model = answer_route(
        router, task_type=UNDERSTAND_PURPOSE, capability=Capability.FAST.value,
    )
    assert provider == "qwen"
    provider, _model = answer_route(
        router, task_type="essence", capability=Capability.GENERAL.value,
    )
    assert provider == "qwen"


def test_only_groq_keyed_library_preview_picks_groq(tmp_path: Path, monkeypatch) -> None:
    library, *_ = _setup(tmp_path, FILES)
    router = _router_with(monkeypatch, ("groq",))
    assert LibraryReorg(library, router=router).preview()["provider"] == "groq"
    view = activate_preview(router=router, sources=[{"id": "run1", "content_hash": "a" * 64}])
    assert view["provider"] == "groq"


def test_chat_default_order_unchanged_when_library_prefers_qwen(monkeypatch) -> None:
    router = _router_with(monkeypatch, ("qwen", "groq", "openai", "anthropic", "kimi"))
    assert router.active_answer_route()["provider"] == "anthropic"
    assert router.predicted_answer_route()["provider"] == "anthropic"
    # eligible chat / knowledge_extraction still lead with anthropic
    assert router.eligible_providers(task_type="default")[0] == "anthropic"
    assert router.eligible_providers(task_type="knowledge_extraction")[0] == "anthropic"
    assert router.eligible_providers(task_type="library")[0] == "qwen"

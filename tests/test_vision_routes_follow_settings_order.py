"""Image routes follow the provider order Settings shows, like text chat."""

from __future__ import annotations

import pytest

from sai.models.providers.codex_cli import CodexCliProvider, LoginState
from sai.models.routing import ModelRouter
from sai.paths import load_models_config


def _routes(router: ModelRouter) -> list[tuple[str, str]]:
    return [(r["provider"], r["model"]) for r in router.vision_routes()]


@pytest.fixture
def subscription_on(monkeypatch):
    monkeypatch.setenv("SAI_CODEX_SUBSCRIPTION", "1")
    monkeypatch.setattr(CodexCliProvider, "login_state", lambda self, refresh=False: LoginState.SIGNED_IN)


def test_no_saved_order_puts_the_subscription_first(subscription_on):
    assert _routes(ModelRouter(config=load_models_config())) == [
        ("codex_subscription", ""),
        ("groq", "qwen/qwen3.8-27b"),
        ("qwen", "qwen3-vl-plus"),
    ]


def test_a_saved_order_reorders_the_image_routes(monkeypatch):
    monkeypatch.setenv("SAI_CODEX_SUBSCRIPTION", "0")
    router = ModelRouter(config=load_models_config())
    assert _routes(router) == [("groq", "qwen/qwen3.8-27b"), ("qwen", "qwen3-vl-plus")]
    router.settings.update_chain(order=["kimi", "qwen", "anthropic", "groq"], fallback={})
    assert _routes(router) == [("qwen", "qwen3-vl-plus"), ("groq", "qwen/qwen3.8-27b")]


def test_the_subscription_follows_the_saved_order_when_it_is_on(subscription_on):
    router = ModelRouter(config=load_models_config())
    router.settings.update_chain(order=["groq", "nvidia", "codex_subscription"], fallback={})
    assert _routes(router) == [("groq", "qwen/qwen3.8-27b"), ("codex_subscription", ""), ("qwen", "qwen3-vl-plus")]


def test_a_saved_order_from_before_without_the_subscription_keeps_it_first(subscription_on):
    router = ModelRouter(config=load_models_config())
    router.settings.update_chain(order=["qwen", "groq"], fallback={})
    assert _routes(router) == [("codex_subscription", ""), ("qwen", "qwen3-vl-plus"), ("groq", "qwen/qwen3.8-27b")]


def test_only_providers_with_an_image_model_become_routes(monkeypatch):
    monkeypatch.setenv("SAI_CODEX_SUBSCRIPTION", "0")
    cfg = load_models_config()
    cfg["providers"]["groq"]["vision_models"] = []
    assert [p for p, _ in _routes(ModelRouter(config=cfg))] == ["qwen"]

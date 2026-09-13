"""Tests for Model Router fallback."""

from sai.models import ModelRouter, MockProvider


def test_model_router_falls_back_to_mock():
    router = ModelRouter()
    provider = router.route_model(task_type="classification", privacy_requirement="local_only")
    assert provider is not None
    result = router.generate("hello", task_type="classification")
    assert result.text
    assert result.provider in router.providers


def test_mock_always_available():
    assert MockProvider().available() is True

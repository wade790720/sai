"""Tests for Model Router fallback."""

from sai.models import ModelRouter, MockProvider


def test_model_router_exhausted_chain_is_error_not_silent_mock():
    """MODEL-CHAIN-002: with no eligible real provider, return an error (not mock)."""
    router = ModelRouter()
    provider = router.route_model(task_type="classification", privacy_requirement="local_only")
    assert provider is not None
    result = router.generate("hello", task_type="classification", privacy_requirement="local_only")
    # local_only with no live local endpoint: explicit failure, mock false.
    assert result.status == "error"
    assert result.mock is False
    assert result.error_code == "NOT_CONFIGURED"


def test_explicit_mock_still_answers():
    router = ModelRouter()
    result = router.generate("hello", provider="mock")
    assert result.status == "ok" and result.provider == "mock" and result.text


def test_mock_always_available():
    assert MockProvider().available() is True

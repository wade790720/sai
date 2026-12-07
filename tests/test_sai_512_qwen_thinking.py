"""SAI-512: FAST calls on Qwen run with thinking off, and a model that refuses the field still answers."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from sai.models.providers.openai_compatible import OpenAICompatibleProvider
from sai.models.schema import Capability, ModelRequest

pytestmark = pytest.mark.quick

REFUSAL = '{"error":{"message":"The value of the enable_thinking parameter is restricted to True."}}'


def _send(request: ModelRequest, *, name: str = "qwen", refuse: str | None = None):
    sent: list[dict] = []

    class Client:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def post(self, _url, headers=None, json=None):
            sent.append(dict(json))
            if refuse and len(sent) == 1:
                return SimpleNamespace(status_code=400, text=refuse, headers={}, json=lambda: {"error": {"message": refuse}})
            return SimpleNamespace(status_code=200, text="", json=lambda: {"choices": [{"message": {"content": "ok"}}]})

    provider = OpenAICompatibleProvider(name=name, base_url="https://example.invalid/v1", model="m", api_key="test")
    return provider.generate_request(request, http_client_factory=Client), sent


def _fast(**metadata) -> ModelRequest:
    return ModelRequest(prompt="p", capability=Capability.FAST.value, metadata=metadata)


def test_only_fast_calls_on_qwen_turn_thinking_off():
    assert _send(_fast())[1][0]["enable_thinking"] is False
    assert "enable_thinking" not in _send(ModelRequest(prompt="p", capability=Capability.GENERAL.value))[1][0]
    assert "enable_thinking" not in _send(_fast(), name="groq")[1][0]


def test_the_callers_fields_are_kept():
    json_mode = {"response_format": {"type": "json_object"}}
    sent = _send(_fast(extra_body=json_mode))[1][0]
    assert sent["enable_thinking"] is False and sent["response_format"] == {"type": "json_object"}
    assert _send(_fast(extra_body={"enable_thinking": True}))[1][0]["enable_thinking"] is True


def test_a_model_that_refuses_the_field_is_asked_once_more_without_it():
    response, sent = _send(_fast(), refuse=REFUSAL)
    assert response.status == "ok" and response.text == "ok"
    assert [("enable_thinking" in s) for s in sent] == [True, False]


def test_another_400_is_not_resent():
    response, sent = _send(_fast(), refuse='{"error":{"message":"Input text data may contain inappropriate content."}}')
    assert response.status == "error" and len(sent) == 1

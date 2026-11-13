"""SAI-428: growth turns model thinking off; chat answers keep their setting.

Owner 2026-11-14: on qwen3.8-max-0902 a growth call wrote 4,000 to 6,000 output tokens,
mostly thinking, and often ran past the 180 s growth timeout. Growth uses the same switch
as understand (`enable_thinking: False` for a Qwen thinking family). Fake providers only.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sai.models.schema import ModelResponse
from sai.runtime.schema import SaiRequest
from tests.test_living_003 import concept, proposal, service
from tests.test_world_001e2 import TURN_TEXT, build_core

PAYLOAD = proposal(concepts=[concept("Alpha Idea")])
QWEN_MODEL = "qwen3.8-max-0902"
OFF = {"enable_thinking": False}


class Spy:
    """A fake router with a Qwen thinking model and a provider without the switch."""

    def __init__(self) -> None:
        self.providers = {"qwen": SimpleNamespace(model=QWEN_MODEL), "alpha": SimpleNamespace(model="a1")}
        self.requests: list[Any] = []

    def model_chain(self, name: str, capability: Any = None) -> list[str]:
        return {"qwen": [QWEN_MODEL], "alpha": ["a1"]}.get(name, [])

    def generate_request(self, request: Any, *, provider: Any = None, model: Any = None, **_: Any) -> ModelResponse:
        self.requests.append(request)
        return ModelResponse(text=json.dumps(PAYLOAD), provider=provider or "qwen", model=model or QWEN_MODEL)


def extra_body(request: Any) -> Any:
    return (request.metadata or {}).get("extra_body")


def test_source_activation_growth_turns_thinking_off(tmp_path: Path) -> None:
    svc = service(tmp_path, PAYLOAD)
    svc.router = spy = Spy()

    outcome = svc.from_activated_source(run_id="ing_run_1", text="Alpha Idea is a reusable principle.",
                                        source_ref="web:example", title="t",
                                        grant={"provider": "qwen", "chain": [QWEN_MODEL]})

    assert outcome.ok and outcome.provider == "qwen"
    assert spy.requests and all(extra_body(r) == OFF for r in spy.requests)


def test_a_provider_without_the_switch_gets_no_extra_field(tmp_path: Path) -> None:
    svc = service(tmp_path, PAYLOAD)
    svc.router = spy = Spy()

    outcome = svc.from_activated_source(run_id="ing_run_1", text="Alpha Idea is a reusable principle.",
                                        source_ref="web:example", title="t",
                                        grant={"provider": "alpha", "chain": ["a1"]})

    assert outcome.ok and spy.requests and all(extra_body(r) is None for r in spy.requests)


def test_conversation_growth_turns_thinking_off_and_the_answer_does_not(tmp_path: Path) -> None:
    core, _g, _w = build_core(tmp_path)
    core.growth.router = spy = Spy()
    core.growth.conversation_enabled = True
    chat_requests: list[Any] = []
    generate = core.router.generate_request

    def record(request: Any, **kwargs: Any) -> Any:
        chat_requests.append(request)
        return generate(request, **kwargs)

    core.router.generate_request = record  # type: ignore[method-assign]
    handle = core.handle

    def answered_by_qwen(request: SaiRequest) -> Any:
        response = handle(request)
        response.provider = "qwen"  # the provider that answered this turn
        return response

    core.handle = answered_by_qwen  # type: ignore[method-assign]

    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=False)

    assert response.metadata["growth_receipt"]["provider"] == "qwen"
    assert spy.requests and all(extra_body(r) == OFF for r in spy.requests)
    assert chat_requests and all("enable_thinking" not in (extra_body(r) or {}) for r in chat_requests)

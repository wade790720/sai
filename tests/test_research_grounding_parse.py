"""RESEARCH-GROUNDING-PARSE-001.

The 2026-10-31 isolated live run (scratch root, Groq openai/gpt-oss-120b)
stored model_usage_refs for query_check but not the model text. The shapes
below are the ones the ticket names. A count that does not match, or text
with no verdicts, still returns None.
"""

from __future__ import annotations

from pathlib import Path

from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime.research import ResearchCoordinator, ResearchStore, new_run, parse_json, parse_verdicts

N = 2


def test_fenced_and_lowercase_verdicts_parse() -> None:
    raw = '```json\n{"verdicts": ["allow", "REJECT"]}\n```'
    data = parse_json(raw)
    assert data is not None
    assert parse_verdicts(data, N) == [True, False]


def test_prose_around_json_parses() -> None:
    raw = 'Checked each query.\n{"verdicts": ["ALLOW", "reject"]}\nNothing else.'
    data = parse_json(raw)
    assert parse_verdicts(data, N) == [True, False]


def test_verdicts_string_parses() -> None:
    raw = '{"verdicts": "ALLOW, REJECT"}'
    assert parse_verdicts(parse_json(raw), N) == [True, False]


def test_text_whose_first_brace_is_not_the_verdict_object_parses() -> None:
    # parse_json takes the first '{' through the last '}' and this does not load.
    raw = '<think>{"note": 1}</think>\n{"verdicts": ["ALLOW", "REJECT"]}'
    assert parse_json(raw) is None
    assert parse_verdicts(raw, N) == [True, False]


def test_wrong_count_and_garbage_stay_closed() -> None:
    assert parse_verdicts(parse_json('{"verdicts": ["ALLOW", "REJECT", "ALLOW"]}'), N) is None
    assert parse_verdicts(parse_json('{"verdicts": ["ALLOW"]}'), N) is None
    assert parse_verdicts(parse_json('{"verdicts": ["MAYBE", "ALLOW"]}'), N) is None
    assert parse_verdicts("not json", N) is None
    # a verdicts field with the wrong count is not rescued by nearby words
    raw = 'ALLOW REJECT\n{"verdicts": ["ALLOW"]}'
    assert parse_verdicts(raw, N) is None


def test_exact_allow_reject_list_still_parses() -> None:
    assert parse_verdicts({"verdicts": ["ALLOW", "REJECT"]}, N) == [True, False]


def test_unknown_tokens_and_a_disagreeing_draft_stay_closed() -> None:
    assert parse_verdicts({"verdicts": "ALLOW, MAYBE, REJECT"}, N) is None
    assert parse_verdicts({"verdicts": "MAYBE, ALLOW"}, 1) is None
    assert parse_verdicts('{"research_question": "Should schools allow phones?"}', 1) is None
    draft = '<think>{"verdicts": ["ALLOW", "REJECT"]}</think>\n{"verdicts": ["ALLOW"]}'
    assert parse_verdicts(draft, N) is None


class _Router:
    def __init__(self, text: str) -> None:
        self.text = text
        self.requests: list[ModelRequest] = []

    def generate_request(self, request: ModelRequest, **_kw: object) -> ModelResponse:
        self.requests.append(request)
        return ModelResponse(text=self.text, provider="fake", model="fake-1")


def test_query_check_requests_json_object_and_plan_does_not(tmp_path: Path) -> None:
    store = ResearchStore(persist=True, persist_dir=tmp_path)
    run = new_run(workspace_id="workspace.local-default", thread_id=None, client_turn_id="turn_parse0001",
                  sai_run_id="run", trigger_origin="USER_TYPED", ui_mode=False, request_text="q")
    router = _Router('{"verdicts": ["ALLOW"]}')
    coord = ResearchCoordinator(store, run, router=router, provider_hint=None, allow_fallback=True, emit=lambda *_a, **_k: None)
    coord.call("plan", "sys", "prompt", structured=True)
    plan = next(r for r in router.requests if r.metadata.get("research_stage") == "plan")
    assert "extra_body" not in plan.metadata
    router.requests.clear()
    data = coord.call("query_check", "sys", "Q1: x", structured=True, max_tokens=300)
    assert data == {"verdicts": ["ALLOW"]}
    [check] = router.requests
    assert check.metadata["extra_body"] == {"response_format": {"type": "json_object"}}


def test_a_failed_query_check_does_not_read_the_plan(tmp_path: Path) -> None:
    from sai.runtime.research_service import ResearchService

    class Router:
        def generate_request(self, request: ModelRequest, **_kw: object) -> ModelResponse:
            if request.metadata.get("research_stage") == "plan":
                return ModelResponse(text='{"research_question": "allow"}', provider="fake", model="fake-1")
            return ModelResponse(text="", provider="fake", model="fake-1", status="error", error="down")

    store = ResearchStore(persist=True, persist_dir=tmp_path)
    run = new_run(workspace_id="workspace.local-default", thread_id=None, client_turn_id="turn_parse0002",
                  sai_run_id="run", trigger_origin="USER_TYPED", ui_mode=False, request_text="q")
    coord = ResearchCoordinator(store, run, router=Router(), provider_hint=None, allow_fallback=True,
                                emit=lambda *_a, **_k: None)
    coord.call("plan", "sys", "prompt", structured=True)
    service = ResearchService(store)
    assert service._search_grounding(coord, "allow", ["q1"]) is None


def test_grounding_reads_raw_text_when_the_object_does_not_parse(tmp_path: Path) -> None:
    from sai.runtime.research_service import ResearchService

    raw = '<think>{"note": 1}</think>\n{"verdicts": ["ALLOW", "REJECT"]}'

    class Coord:
        stop_reason = None
        last_model_text = raw

        def call(self, *_a: object, **_k: object) -> None:
            return None

    service = ResearchService(ResearchStore(persist=True, persist_dir=tmp_path))
    assert service._search_grounding(Coord(), "question", ["q1", "q2"]) == [True, False]


def test_openai_compatible_sends_json_object_only() -> None:
    from types import SimpleNamespace

    from sai.models.providers.openai_compatible import OpenAICompatibleProvider

    sent: dict = {}

    class Client:
        def __init__(self, **_k: object) -> None:
            pass

        def __enter__(self) -> "Client":
            return self

        def __exit__(self, *_a: object) -> bool:
            return False

        def post(self, _url: str, headers: object = None, json: dict | None = None) -> SimpleNamespace:
            sent.clear()
            sent.update(json or {})
            return SimpleNamespace(status_code=200, json=lambda: {"choices": [{"message": {"content": "{}"}}]})

    provider = OpenAICompatibleProvider(name="groq", base_url="http://x.test", api_key="k", model="openai/gpt-oss-120b")
    provider.generate_request(
        ModelRequest(prompt="p", metadata={"extra_body": {"response_format": {"type": "json_object"}, "stream": True}}),
        http_client_factory=Client)
    assert sent["response_format"] == {"type": "json_object"} and "stream" not in sent
    provider.generate_request(
        ModelRequest(prompt="p", metadata={"extra_body": {"response_format": {"type": "text"}}}),
        http_client_factory=Client)
    assert "response_format" not in sent

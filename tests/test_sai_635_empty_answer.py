"""SAI-635: an answer with no text is a failure, so the next model and then the next provider is asked."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace
from typing import Any

import pytest

from sai.models.base import ModelProvider
from sai.models.provider_chain import library_call, walk, walk_json
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime.core import SaiCore
from sai.runtime.letter import router_writer
from sai.runtime.query_rewrite import QueryRewriter
from sai.runtime.research_service import ResearchService
from sai.runtime.schema import SaiRequest
from sai.runtime.turn_stream import TurnStream, current_turn_stream
from tests.test_knowledge_xlang_query_001 import QUESTION, FakeProvider, _assemble, _store
from tests.test_model_chain_001 import ask, router
from tests.test_sai_628_chat_stream import _Scripted

pytestmark = pytest.mark.quick

#: (text, cut by the output limit)
BLANKS = [
    ("", False),
    (" \n\t", False),
    ("<think>only reasoning</think>\n", False),
    ("<think>one</think><think>two</think>", True),
    ("<think>cut before the answer", True),
]
#: Answers that hold a think tag. Nothing says for certain that they are only reasoning.
TAGGED = [
    ("<think>", " is the tag that opens", " a reasoning block."),
    ("<think>",),
    ("<think>plan\n\n", "Answer: 42"),
    ("The closing tag is ", "</think>"),
    ("plan", "</think>"),
    ("Use ", "<think>", "plan", "</think>", " like this."),
]


def _replies(r: ModelRouter, provider: str, texts: dict[str, str], **fields: Any) -> Any:
    """`provider` answers with status ok and the given text per model; other models answer as before."""
    fake = r.providers[provider]
    usual = fake.generate_request

    def reply(req: ModelRequest, model: str | None = None, **_kw: Any) -> ModelResponse:
        res: ModelResponse = usual(req, model=model)
        if res.model in texts:
            res.text = texts[res.model]
            for key, value in fields.items():
                setattr(res, key, value)
        return res

    fake.generate_request = reply
    return fake


class _Pieces(ModelProvider):
    """Streams `pieces`, then reports ok, as an adapter does when the model wrote nothing useful."""

    name = "qwen"
    model = "qwen-a"
    supports_stream = True

    def __init__(self, *pieces: str) -> None:
        self.pieces = pieces

    def available(self) -> bool:
        return True

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        for piece in self.pieces:
            kwargs["on_chunk"](piece)
        return ModelResponse(
            text="".join(self.pieces), provider=self.name, model=self.model, metadata={"streamed": bool(self.pieces)}
        )


@pytest.mark.parametrize("text, cut", BLANKS)
def test_a_blank_answer_moves_to_the_next_model_then_the_next_provider(text: str, cut: bool) -> None:
    r = router()
    _replies(r, "qwen", {"qwen-a": text}, truncated=cut)
    res = ask(r)
    assert (res.status, res.text) == ("ok", "answer from qwen-b")
    assert res.metadata and res.metadata["model_switches"][0]["reason"] == "EMPTY_ANSWER"

    r = router(chain={})
    _replies(r, "qwen", {"qwen-a": text}, truncated=cut)
    res = ask(r)
    assert (res.status, res.provider, res.text) == ("ok", "local_openai_compatible", "answer from l1")


def test_the_records_show_the_blank_as_a_failure_with_its_tokens() -> None:
    r = router(chain={})
    _replies(r, "qwen", {"qwen-a": ""})
    ask(r)
    rows = [(row["provider"], row["ok"], row["error_code"], row["total_tokens"]) for row in r.calls.rows()]
    assert rows == [("qwen", False, "EMPTY_ANSWER", 10), ("local_openai_compatible", True, None, 10)]
    assert [row["provider"] for row in r.usage.summary()] == ["qwen", "local_openai_compatible"]


def test_a_blank_answer_does_not_bench_the_provider() -> None:
    r = router(chain={})
    fake = _replies(r, "qwen", {"qwen-a": ""})
    ask(r)
    assert r.route_refusal("qwen", "qwen-a") is None
    route = r.active_answer_route(chain=True)
    assert route and route["provider"] == "qwen"
    ask(r)
    assert fake.calls == ["qwen-a", "qwen-a"]


def test_blank_answers_do_not_lengthen_the_wait_after_a_later_failure() -> None:
    now = [1000.0]
    r = router(chain={}, clock=lambda: now[0])
    blank = _replies(r, "qwen", {"qwen-a": ""})
    for _ in range(5):
        ask(r)
    del blank.generate_request
    blank.script["qwen-a"] = "NETWORK"
    ask(r)
    state = r.health.get("qwen", "qwen-a")
    assert state and state.cooldown_until == now[0] + 15


@pytest.mark.parametrize("pin", [{}, {"provider": "qwen", "allow_fallback": False}])
def test_only_blank_answers_end_in_an_error(pin: dict[str, Any]) -> None:
    r = router(chain={})
    _replies(r, "qwen", {"qwen-a": ""})
    _replies(r, "local_openai_compatible", {"l1": " "})
    res = ask(r, **pin)
    assert (res.status, res.error_code, res.mock) == ("error", "EMPTY_ANSWER", False)
    assert res.error


def test_reasoning_before_an_answer_is_still_an_answer() -> None:
    r = router(chain={})
    _replies(r, "qwen", {"qwen-a": "<think>short</think>42"})
    assert ask(r).text.endswith("42")


def test_a_stop_before_the_first_word_is_not_a_failure() -> None:
    r = router(chain={})
    _replies(r, "qwen", {"qwen-a": ""}, metadata={"streamed": True, "stopped": True})
    res = ask(r)
    assert (res.status, res.provider) == ("ok", "qwen")
    assert r.providers["local_openai_compatible"].calls == []


def test_a_blank_answer_after_the_person_stopped_asks_nobody_else() -> None:
    r = router(chain={})
    _replies(r, "qwen", {"qwen-a": ""})
    res = ask(r, on_chunk=lambda _piece: None, should_stop=lambda: True)
    assert res.status == "ok" and res.metadata and res.metadata["stopped"] is True
    assert r.providers["local_openai_compatible"].calls == []


@pytest.mark.parametrize("pieces", [(), (" ", "\n"), ("<th", "ink>", "plan", "</think>", "\n")])
def test_a_stream_with_no_answer_shows_nothing_and_moves_on(pieces: tuple[str, ...]) -> None:
    r = router(chain={})
    r.providers["qwen"] = _Pieces(*pieces)
    seen: list[str] = []
    assert ask(r, on_chunk=seen.append).text == "answer from l1"
    assert seen == []


def test_a_streamed_answer_arrives_whole_after_its_reasoning() -> None:
    r = router(chain={})
    r.providers["qwen"] = _Pieces("<think>", "plan", "</think>", "4", "2")
    seen: list[str] = []
    res = ask(r, on_chunk=seen.append)
    assert seen == ["<think>plan</think>4", "2"]
    assert res.text == "".join(seen)


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("pieces", TAGGED)
def test_an_answer_with_a_think_tag_is_kept_whole_and_shown_once(
    tmp_path: Any, pieces: tuple[str, ...], stream: bool
) -> None:
    response, shown = _turn(tmp_path, list(pieces), stream)
    assert (response.status, response.text) == ("ok", "".join(pieces))
    assert "".join(shown) == ("".join(pieces) if stream else "")


def test_a_long_reasoning_is_read_once() -> None:
    r = router(chain={})
    r.providers["qwen"] = _Pieces("<think>", *["plan"] * 100_000, "</think>", "42")
    started = time.perf_counter()
    assert ask(r, on_chunk=lambda _piece: None).text.endswith("42")
    assert time.perf_counter() - started < 5


def test_a_grant_bound_walk_reports_the_blank_and_sends_nothing_more() -> None:
    r = router()
    fake = _replies(r, "qwen", {"qwen-a": ""})
    res, attempts, stop = walk(r, ModelRequest(prompt="x"), provider="qwen", models=["qwen-a", "qwen-b"], task_type="t")
    assert (res.status, res.error_code, stop) == ("error", "EMPTY_ANSWER", None)
    assert attempts == [{"model": "qwen-a", "ok": False, "error_code": "EMPTY_ANSWER"}]
    assert fake.calls == ["qwen-a"]


def test_a_json_walk_charges_for_each_call_after_a_blank() -> None:
    r = router()
    fake = _replies(r, "qwen", {"qwen-a": "", "qwen-b": '{"a": 1}'})
    charged: list[int] = []

    def parse(text: str) -> Any:
        return json.loads(text) if text else None

    _res, _attempts, stop, parsed = walk_json(
        r,
        ModelRequest(prompt="x"),
        provider="qwen",
        models=["qwen-a", "qwen-b"],
        task_type="t",
        parse_fn=parse,
        charge=lambda: charged.append(1),
    )
    assert (stop, parsed) == (None, {"a": 1})
    assert fake.calls == ["qwen-a", "qwen-a", "qwen-b"] and len(charged) == 2


@pytest.mark.parametrize(
    "blank, cut, answer, calls",
    [
        (["qwen-a"], False, "answer from qwen-b", ["qwen-a", "qwen-b"]),
        (["qwen-a", "qwen-b", "qwen-c"], False, "answer from l1", ["qwen-a", "qwen-b", "qwen-c"]),
        (["qwen-a"], True, "", ["qwen-a"]),
    ],
)
def test_an_unbound_library_call_moves_past_a_blank_unless_the_output_limit_cut_it(
    blank: list[str], cut: bool, answer: str, calls: list[str]
) -> None:
    r = router()
    r.config["library_leaves_out"] = []  # library work may use the local model here
    fake = _replies(r, "qwen", dict.fromkeys(blank, ""), truncated=cut)
    res = library_call(r, ModelRequest(prompt="x"), task_type="essence")
    assert (res.text, fake.calls) == (answer, calls)


@pytest.mark.parametrize("helper, calls", [("web_decision", 3), ("query_rewrite", 7)])
def test_a_helper_call_before_the_answer_has_one_deadline_for_all_models(helper: str, calls: int) -> None:
    models = [f"qwen-{n}" for n in range(8)]
    now = [0.0]
    r = router(chain={"GENERAL": models})
    r.clock = lambda: now[0]
    fake = r.providers["qwen"]
    usual = fake.generate_request

    def slow_and_blank(req: ModelRequest, model: str | None = None, **_kw: Any) -> ModelResponse:
        now[0] += 9
        res: ModelResponse = usual(req, model=model)
        res.text, res.truncated = "", True
        return res

    fake.generate_request = slow_and_blank
    if helper == "web_decision":
        service = ResearchService(SimpleNamespace(router=r, allow_fallback=True))
        assert service._model_wants_web(SaiRequest(input="hi"), None) is False
    else:
        assert QueryRewriter(r).rewrite("hi") == []
    assert len(fake.calls) == calls and r.providers["local_openai_compatible"].calls == []


def test_a_model_that_needs_25_seconds_still_finds_the_cross_language_source(tmp_path: Any) -> None:
    class Slow(FakeProvider):
        timeout = 60.0

        def generate_request(self, request: ModelRequest, timeout: float = 60.0, **_kw: Any) -> ModelResponse:
            if timeout < 25:
                return ModelResponse(text="", provider=self.name, model="slow", status="error", error_code="TIMEOUT")
            return super().generate_request(request)

    assembled, _fake = _assemble(tmp_path, fake=Slow())
    assert [b["source_id"] for b in assembled.knowledge_basis] == ["source.tfs"]


def _hung_first(
    timeout: float, *, check_s: float = 0.0, blank_s: float | None = None
) -> tuple[ModelRouter, list[float], list[str]]:
    """`qwen` hangs until its timeout, the next provider answers in a second: (router, time now, who was asked).
    Each availability check takes `check_s`. With `blank_s`, `groq` is asked first and is blank after that long.

    Every look at the clock takes time, as on a real one. A clock that stands still hides a deadline that
    equals the timeout."""
    now, asked = [1000.0], []

    def clock() -> float:
        now[0] += 1e-5
        return now[0]

    class Timed(FakeProvider):
        def __init__(self, name: str, model: str, timeout: float, hangs: bool) -> None:
            super().__init__()
            self.name, self.model, self.timeout, self.hangs = name, model, timeout, hangs

        def available(self) -> bool:
            now[0] += check_s
            return True

        def generate_request(self, request: ModelRequest, timeout: float | None = None, **_kw: Any) -> ModelResponse:
            asked.append(self.name)
            if self.hangs:
                now[0] += self.timeout if timeout is None else timeout
                return ModelResponse(
                    text="", provider=self.name, model=self.model, status="error", error="hung", error_code="TIMEOUT"
                )
            if self.name == "groq":
                now[0] += blank_s or 0
                return ModelResponse(text="", provider=self.name, model=self.model)
            now[0] += 1
            return super().generate_request(request)

    r = router(chain={}, clock=clock)
    r.clock = clock
    r.providers["qwen"] = Timed("qwen", "qwen-a", timeout, True)
    r.providers["local_openai_compatible"] = Timed("local_openai_compatible", "l1", 60.0, False)
    if blank_s is not None:
        r.providers["groq"] = Timed("groq", "g1", 60.0, False)
        r.config["privacy_preference"]["balanced"]["allow"].append("groq")
    return r, now, asked


@pytest.mark.parametrize("timeout, first_wait", [(60.0, 121), (90.0, 151), (180.0, 240)])
def test_the_turn_after_a_hung_provider_asks_the_next_one_at_once(
    tmp_path: Any, timeout: float, first_wait: int
) -> None:
    r, now, asked = _hung_first(timeout)
    core = SaiCore(
        router=r, prefer_mock=False, development_mode=False, growth_enabled=False, knowledge=_store(tmp_path)
    )
    start = now[0]
    core.handle(SaiRequest(input=QUESTION))
    assert round(now[0] - start) == first_wait
    asked.clear()
    now[0] += 10
    start = now[0]
    response = core.handle(SaiRequest(input=QUESTION))
    assert (response.status, response.text, "qwen" in asked) == ("ok", "An answer.", False)
    assert core.last_run and [b["source_id"] for b in core.last_run.knowledge_basis or []] == ["source.tfs"]
    assert now[0] - start < 5


@pytest.mark.parametrize("late", [{"check_s": 1.5}, {"blank_s": 30.0}], ids=["slow checks", "blank reply first"])
def test_a_hung_provider_that_was_asked_late_is_skipped_on_the_next_turn(tmp_path: Any, late: dict[str, float]) -> None:
    r, now, asked = _hung_first(180.0, **late)
    core = SaiCore(
        router=r, prefer_mock=False, development_mode=False, growth_enabled=False, knowledge=_store(tmp_path)
    )
    assert core.handle(SaiRequest(input="Thinking Fast and Slow")).status == "error"
    assert asked[-1] == "qwen"
    asked.clear()
    now[0] += 40
    r._availability_cache.clear()  # A check is kept for 30 s.
    response = core.handle(SaiRequest(input="Thinking Fast and Slow"))
    assert (response.status, response.text, "qwen" in asked) == ("ok", "An answer.", False)


@pytest.mark.parametrize(
    "timeout, deadline, benched",
    [
        (180.0, 20.0, False),
        (180.0, 60.0, False),
        (180.0, 89.0, False),
        (180.0, 91.0, True),
        (180.0, 178.0, True),
        (180.0, 180.0, True),
        (50.0, 31.0, False),
        (30.0, 20.0, False),
        (30.0, 180.0, True),
        (20.0, 19.0, False),
        (20.0, 60.0, True),
    ],
)
def test_a_timeout_benches_the_provider_after_its_full_time_or_after_90_seconds(
    timeout: float, deadline: float, benched: bool
) -> None:
    r, now, _asked = _hung_first(timeout)
    start = now[0]
    assert ask(r, deadline_s=deadline, provider="qwen", allow_fallback=False).error_code == "TIMEOUT"
    assert (r.health.cooling("qwen", "qwen-a") is not None) is benched
    assert now[0] - start < deadline + 0.01


@pytest.mark.parametrize(
    "full, question, reply_s, letter_s, cut_at",
    [
        (30.0, "Thinking Fast and Slow", 25, None, 20),
        (90.0, QUESTION, 70, None, 60),
        (90.0, "Thinking Fast and Slow", 5, 70, 60),
        (60.0, "Thinking Fast and Slow", 5, 70, 60),
    ],
    ids=["librarian", "query rewrite", "letter, 90 s provider", "letter, 60 s provider"],
)
def test_the_only_provider_answers_every_turn_after_a_helper_call_timed_out(
    tmp_path: Any, full: float, question: str, reply_s: int, letter_s: int | None, cut_at: int
) -> None:
    now, needs, timed_out = [1000.0], [letter_s or reply_s], []

    class Slow(FakeProvider):
        name, timeout = "local_openai_compatible", full

        def generate_request(self, request: ModelRequest, timeout: float = full, **_kw: Any) -> ModelResponse:
            now[0] += min(timeout, needs[0])
            if timeout < needs[0]:
                timed_out.append(round(timeout))
                return ModelResponse(
                    text="", provider=self.name, model="l1", status="error", error="slow", error_code="TIMEOUT"
                )
            return super().generate_request(request)

    def clock() -> float:
        now[0] += 1e-5
        return now[0]

    slow = Slow()
    slow.model = "l1"
    r = router(chain={}, clock=clock)
    r.clock = clock
    r.providers = {"local_openai_compatible": slow}
    core = SaiCore(
        router=r, prefer_mock=False, development_mode=False, growth_enabled=False, knowledge=_store(tmp_path)
    )
    if letter_s:
        assert router_writer(r)("system", "prompt")[:2] == (None, "TIMEOUT")
        needs[0] = reply_s
    answers = []
    for _turn_number in range(4):
        response = core.handle(SaiRequest(input=question))
        answers.append((response.status, response.text))
        now[0] += 40
    assert answers == [("ok", "An answer.")] * 4
    assert cut_at in timed_out


def test_an_empty_world_routing_reply_is_no_signal_and_the_job_finishes(tmp_path: Any) -> None:
    from sai.runtime.cognition_worker import CognitionWorker
    from tests.test_audit_corr_001 import _build_core, _dirs

    draft = json.dumps({"domain_signals": [{"label": "Tea", "evidence": "tea"}]})
    calls: list[str] = []

    class ByStep(_Scripted):
        def generate_request(self, request: ModelRequest, **_kw: Any) -> ModelResponse:
            calls.append(request.capability)
            text = f"<think>{draft}</think>" if request.capability == "KNOWLEDGE_EXTRACTION" else "An answer."
            return ModelResponse(text=text, provider=self.name, model="scripted")

    built: Any = _build_core(_dirs(tmp_path))
    core = built[0]
    fake = ByStep(pieces=[], stream=False, usage=None)
    core.router.providers = {fake.name: fake}
    core.development_mode = False
    core.chat(SaiRequest(input="hi there", metadata={"provider": fake.name}), async_cognition=True)
    [job] = core.cognition_jobs.list_pending(workspace_id=core.workspace_id)
    job = CognitionWorker(core=core).process_job(job)
    assert (job.status, calls.count("KNOWLEDGE_EXTRACTION")) == ("SUCCEEDED", 1)
    assert job.phases["domain_formation"]["status"] == "SUCCEEDED"
    assert core.world.domain_signals.list_recent(workspace_id=core.workspace_id) == []


@pytest.mark.parametrize("text", ["", "[S9]", "<think>secret plan</think>[S9]"])
@pytest.mark.parametrize("stream", [False, True])
def test_a_chat_turn_never_ends_with_an_empty_answer(tmp_path: Any, text: str, stream: bool) -> None:
    """[S9] is a source the turn never had. The citation step drops it, and nothing is left to show."""
    response, shown = _turn(tmp_path, [text] if text else [], stream)
    assert (response.status, response.text, response.metadata["error_code"]) == ("error", "", "EMPTY_ANSWER")
    assert response.errors == ["the model returned an empty answer"]
    assert shown == ([text] if stream and text else [])


def _turn(tmp_path: Any, pieces: list[str], stream: bool) -> tuple[Any, list[str]]:
    """One chat turn with one model that writes `pieces`: (response, the chunks the person saw)."""
    from tests.test_audit_corr_001 import _build_core, _dirs

    built: Any = _build_core(_dirs(tmp_path))
    core = built[0]
    fake = _Scripted(pieces=pieces, stream=stream, usage=None)
    core.router.providers = {fake.name: fake}
    core.development_mode = False
    sent: list[Any] = []
    token = current_turn_stream.set(TurnStream(sent.append) if stream else None)
    try:
        response = core.handle(SaiRequest(input="hi", metadata={"provider": fake.name}))
    finally:
        current_turn_stream.reset(token)
    return response, [event.text for event in sent if event.kind == "chunk"]

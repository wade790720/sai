"""One chat turn is one tree in calls.jsonl, and the readers of model use still count model calls only."""

from __future__ import annotations

import contextvars
import importlib.util
import json
import threading
from pathlib import Path
from typing import Any

import pytest

from sai.attachments import AttachmentService
from sai.errors import PersistenceError
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.models import call_log
from sai.models.base import ModelProvider
from sai.models.call_log import CallLog, call_scope, current_scope, stage_ended_with, summarize, turn_scope
from sai.models.embedding import EmbeddingError
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse
from sai.paths import RealDataWriteBlocked
from sai.runtime.cognition_job import JOB_SUCCEEDED, _row_to_job
from sai.runtime.conversation import MessageRole
from sai.runtime.core import SaiCore
from sai.runtime.hybrid_retriever import HybridRetriever
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.schema import SaiRequest
from sai.runtime.turn_stream import TurnStream, current_turn_stream
from tests.test_living_003 import concept, proposal
from tests.test_living_004r1 import build_workspace
from tests.test_retrieval_hybrid_001 import MockEmbedding

pytestmark = pytest.mark.usefixtures("conversation_growth_on")

REPO = Path(__file__).resolve().parent.parent
STAGES = {"retrieval", "query_rewrite", "rerank", "answer", "post_turn"}
QUESTION = "熱堆肥多久翻一次，放在陽台要注意什麼 QMARKER？"
KEY = "sk-KEYMARKER0123456789abcdef"
MARKERS = ("QMARKER", "ANSWERMARKER", "SOURCEMARKER", "FILEMARKER", "KEYMARKER", "TERMMARKER")


class Provider(ModelProvider):
    def __init__(self, name: str, fail: str | None = None, only: str | None = None) -> None:
        self.name, self.model, self.fail, self.only = name, f"{name}-1", fail, only

    def configured(self) -> bool:
        return True

    def available(self) -> bool:
        return True

    def generate(self, prompt: str, **kw: Any) -> ModelResponse:
        return self.generate_request(ModelRequest(prompt=prompt), **kw)

    def generate_request(self, request: ModelRequest, **_: Any) -> ModelResponse:
        if self.fail and self.only in (None, str(request.capability)):
            return ModelResponse(
                text="",
                provider=self.name,
                model=self.model,
                status="error",
                error_code=self.fail,
                latency_ms=2.0,
                error=f"refused {QUESTION} for {KEY}",
            )
        text = {
            "FAST": "compost pile\nTERMMARKER",
            "KNOWLEDGE_EXTRACTION": json.dumps(proposal(concepts=[concept("ANSWERMARKER idea")])),
        }.get(str(request.capability), "Every 3 days. ANSWERMARKER")
        return ModelResponse(
            text=text,
            provider=self.name,
            model=self.model,
            latency_ms=5.0,
            usage={"prompt_tokens": 100, "completion_tokens": 10},
        )


class RerankDown(MockEmbedding):
    def rerank(self, query: str, documents: list[str]) -> Any:
        raise EmbeddingError(f"mock-rerank: refused {query}", code="TIMEOUT")


def build(tmp_path: Path, *providers: Provider, embedder: Any = None) -> SaiCore:
    names = [p.name for p in providers]
    router = ModelRouter(
        config={
            "providers": {name: {"enabled": True} for name in names},
            "routing_rules": {"default": names},
            "privacy_preference": {"balanced": {"allow": names}},
        },
        calls=CallLog(tmp_path / "usage" / "calls.jsonl"),
    )
    router.providers = {p.name: p for p in providers}
    router.apply_settings()
    sources = {
        "source.compost": ("Kestrel hot composting FILEMARKER.pdf", "Turn the pile every 3 days. SOURCEMARKER"),
        "source.shoes": ("Shoe rotation", "Replace running shoes every 600 to 800 km."),
    }
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", concepts=[], sources=sources))
    core = SaiCore(router=router, knowledge=store, attachments=AttachmentService(root=tmp_path / "att"))
    core.assembler.hybrid_retriever = HybridRetriever(
        KnowledgeRetriever(store),
        embedder=embedder or MockEmbedding(),
        index_root=tmp_path / "vectors",
        permit=lambda _tokens: None,
    )
    return core


def chat(core: SaiCore, text: str = QUESTION, key: str = "client-turn-0001") -> Any:
    response, _thread = core.chat(SaiRequest(input=text), async_cognition=True, client_turn_id=key)
    return response


def work(core: SaiCore) -> None:
    """The post-turn job on its own thread, as the runtime runs it."""
    thread = threading.Thread(target=core.cognition_worker._process_next)
    thread.start()
    thread.join()


def file_rows(tmp_path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (tmp_path / "usage" / "calls.jsonl").read_text("utf-8").splitlines()]


def assert_one_tree(rows: list[dict[str, Any]], *, root: str) -> dict[str, list[dict[str, Any]]]:
    """Every row joins `root`; returns the stage rows by name."""
    by_id = {r["span_id"]: r for r in rows}
    assert len(by_id) == len(rows)
    assert len({r["turn_id"] for r in rows}) == 1 and rows[0]["turn_id"]
    for row in rows:
        assert row["stage"] and isinstance(row["latency_ms"], float)
        assert {"input_tokens", "output_tokens"} <= set(row)
        at = row
        while at["parent_id"] is not None:
            at = by_id[at["parent_id"]]
        assert at["span_id"] == root
    stages: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row["schema"] == "turn_span/1":
            stages.setdefault(row["stage"], []).append(row)
    assert STAGES <= set(stages)
    return stages


def test_a_turn_with_a_failed_rerank_and_a_failed_provider_is_one_tree(tmp_path: Path) -> None:
    core = build(tmp_path, Provider("groq", fail="TIMEOUT"), Provider("qwen"), embedder=RerankDown())
    response = chat(core)
    work(core)
    rows = file_rows(tmp_path)
    stages = assert_one_tree(rows, root=response.run_id)

    assert rows[0]["turn_id"] == response.metadata["turn"]["turn_id"] != response.run_id
    assert [r["outcome"] for r in stages["rerank"]] == ["failed"] and stages["rerank"][0]["error_code"] == "TIMEOUT"
    assert [r["outcome"] for r in stages["retrieval"]] == ["ok", "ok"], "words first, then the rewritten question"
    assert stages["rerank"][0]["parent_id"] == stages["retrieval"][0]["span_id"]
    assert [stages[s][0]["outcome"] for s in ("query_rewrite", "answer", "post_turn", "turn")] == ["ok"] * 4

    calls = [r for r in rows if r["schema"] == "model_call/1"]
    first = [r for r in calls if r["provider"] == "groq"]
    assert first and all(r["error_code"] == "TIMEOUT" for r in first)
    assert {r["run_id"] for r in calls} == {response.run_id}, "post-turn calls carry the run too"
    post = [r for r in calls if r["parent_id"] == stages["post_turn"][0]["span_id"]]
    assert {r["stage"] for r in post} == {"knowledge_extraction", "personal_world_routing"}
    assert stages["post_turn"][0]["total_tokens"] == sum(r["input_tokens"] + r["output_tokens"] for r in post) > 0
    before_answer = [r for r in calls if r not in post]
    assert stages["turn"][0]["input_tokens"] == sum(r["input_tokens"] for r in before_answer)


def test_a_plain_turn_names_the_stages_that_did_not_run(tmp_path: Path) -> None:
    core = build(tmp_path, Provider("groq"))
    response = chat(core)
    work(core)
    stages = assert_one_tree(file_rows(tmp_path), root=response.run_id)
    assert stages["rerank"][0]["outcome"] == "ok"
    assert stages["query_rewrite"][0]["outcome"] == "skipped"


def test_a_turn_whose_every_provider_fails_is_one_tree(tmp_path: Path) -> None:
    core = build(tmp_path, Provider("groq", fail="TIMEOUT"), Provider("qwen", fail="QUOTA_EXHAUSTED"))
    response = chat(core)
    assert response.status == "error"
    stages = assert_one_tree(file_rows(tmp_path), root=response.run_id)
    assert (stages["answer"][0]["outcome"], stages["answer"][0]["error_code"]) == ("failed", "QUOTA_EXHAUSTED")
    assert stages["turn"][0]["outcome"] == "failed" and stages["post_turn"][0]["outcome"] == "skipped"


def test_a_turn_that_breaks_in_retrieval_is_one_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    core = build(tmp_path, Provider("groq"))

    def broken(**_: Any) -> Any:
        raise OSError(f"cannot read {MARKERS[3]}")

    monkeypatch.setattr(core.assembler.hybrid_retriever, "retrieve", broken)
    response = chat(core)
    rows = file_rows(tmp_path)
    stages = assert_one_tree(rows, root=response.run_id)
    assert (stages["retrieval"][0]["outcome"], stages["retrieval"][0]["error_code"]) == ("failed", "OSError")
    assert stages["answer"][0]["outcome"] == "skipped" and stages["turn"][0]["outcome"] == "failed"
    assert "FILEMARKER" not in json.dumps(rows)


def test_a_stopped_turn_is_one_tree(tmp_path: Path) -> None:
    core = build(tmp_path, Provider("groq"))
    stream = TurnStream(lambda *_a, **_k: None)
    stream.abort()
    token = current_turn_stream.set(stream)
    try:
        response = chat(core)
    finally:
        current_turn_stream.reset(token)
    stages = assert_one_tree(file_rows(tmp_path), root=response.run_id)
    assert [stages[s][0]["outcome"] for s in ("answer", "turn", "post_turn")] == ["stopped", "stopped", "skipped"]


def test_post_turn_work_that_fails_is_retried_in_the_same_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    core = build(tmp_path, Provider("groq"))
    response = chat(core)
    real = core._post_turn._turn_world
    monkeypatch.setattr(core.cognition_worker, "_poll_interval_s", 0)
    monkeypatch.setattr(core._post_turn, "_turn_world", lambda _i: (_ for _ in ()).throw(ValueError("TERMMARKER")))
    work(core)
    monkeypatch.setattr(core._post_turn, "_turn_world", real)
    work(core)
    rows = file_rows(tmp_path)
    stages = assert_one_tree(rows, root=response.run_id)
    assert [(r["outcome"], r["error_code"]) for r in stages["post_turn"]] == [("failed", "ValueError"), ("ok", None)]
    assert "TERMMARKER" not in json.dumps(rows)


def test_two_turns_at_once_do_not_mix(tmp_path: Path) -> None:
    core = build(tmp_path, Provider("groq"))
    answers: dict[str, Any] = {}
    threads = [
        threading.Thread(target=lambda k=f"client-turn-000{n}": answers.update({k: chat(core, key=k)}))
        for n in range(4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    rows = file_rows(tmp_path)
    assert len({r["turn_id"] for r in rows}) == 4
    for response in answers.values():
        turn = [r for r in rows if r["turn_id"] == response.metadata["turn"]["turn_id"]]
        spans = [r for r in turn if r["schema"] == "turn_span/1"]
        assert {r["run_id"] for r in turn} == {response.run_id}
        assert sorted(r["stage"] for r in spans if r["stage"] != "librarian") == [
            "answer",
            "query_rewrite",
            "rerank",
            "retrieval",
            "turn",
        ]


def test_no_text_of_the_turn_reaches_the_log(tmp_path: Path) -> None:
    core = build(tmp_path, Provider("groq", fail="AUTH_FAILED"), Provider("qwen"), embedder=RerankDown())
    response = chat(core)
    assert "ANSWERMARKER" in response.text, "the markers were in play"
    work(core)
    text = (tmp_path / "usage" / "calls.jsonl").read_text("utf-8")
    assert [m for m in (*MARKERS, KEY, "client-turn-0001", "熱堆肥", "every 3 days") if m in text] == []


OLD = [
    {
        "schema": "model_call/1",
        "at": "2026-11-10T08:47:33.431+00:00",
        "workspace_id": "workspace.local-default",
        "run_id": None,
        "stage": "query_rewrite",
        "task_type": "default",
        "capability": "FAST",
        "provider": "p",
        "model": "m",
        "ok": True,
        "error_code": None,
        "latency_ms": 8985.1,
        "mock": False,
        "usage_reported": True,
        "input_tokens": 13538,
        "output_tokens": 63,
        "cached_tokens": 8448,
    },
    {
        "schema": "model_call/1",
        "at": "2026-11-13T16:16:44.011+00:00",
        "workspace_id": "workspace.local-default",
        "run_id": "run_old",
        "stage": "answer",
        "task_type": "default",
        "capability": "GENERAL",
        "provider": "p",
        "model": "m",
        "ok": False,
        "error_code": "TIMEOUT",
        "latency_ms": 60.0,
        "mock": False,
        "usage_reported": False,
        "input_tokens": 0,
        "output_tokens": 0,
        "cached_tokens": 0,
        "total_tokens": 0,
    },
]


def test_rows_from_before_load_and_stay_as_they_are(tmp_path: Path) -> None:
    path = tmp_path / "usage" / "calls.jsonl"
    path.parent.mkdir(parents=True)
    old = "".join(json.dumps(r) + "\n" for r in OLD).encode()
    path.write_bytes(old)
    core = build(tmp_path, Provider("groq"))
    assert core.router.calls.rows() == OLD and core.router.calls.for_run("run_old") == OLD[1:]
    chat(core)
    assert path.read_bytes().startswith(old) and len(path.read_bytes()) > len(old)


def test_readers_count_model_calls_only(tmp_path: Path) -> None:
    core = build(tmp_path, Provider("groq", fail="TIMEOUT"), Provider("qwen"), embedder=RerankDown())
    response = chat(core)
    work(core)
    path = tmp_path / "usage" / "calls.jsonl"
    rows = file_rows(tmp_path)
    calls = [r for r in rows if r["schema"] == "model_call/1"]
    assert len(calls) < len(rows)

    log = CallLog(path)
    assert log.rows() == calls and log.for_run(response.run_id) == calls
    assert summarize(rows) == summarize(calls) and summarize(calls)["calls"] == len(calls)
    assert core.run_summary(response.run_id)["model_calls"] == summarize(calls)

    spec = importlib.util.spec_from_file_location("turn_cost_627", REPO / "scripts" / "turn_cost.py")
    assert spec and spec.loader
    turn_cost = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(turn_cost)
    only_calls = tmp_path / "only_calls.jsonl"
    only_calls.write_text("".join(json.dumps(r) + "\n" for r in calls), "utf-8")
    reports = [turn_cost.report(turn_cost.load(p), out=lambda _line: None) for p in (path, only_calls)]
    assert reports[0] == reports[1]

    lines: list[str] = []
    turn_cost.tree(rows, out=lines.append)
    assert lines[0].startswith("turn ") and any(line.startswith("    rerank ") for line in lines)
    assert any("groq:" in line and "TIMEOUT" in line for line in lines)


def test_a_job_saved_before_turn_ids_still_loads() -> None:
    row = {k: "x" for k in ("id", "run_id", "workspace_id", "created_at", "updated_at", "status")}
    job = _row_to_job(row)
    assert job is not None and job.turn_id is None


def broken(*_: Any, **__: Any) -> Any:
    raise RuntimeError("a fault in the tracing")


def saved_answers(core: SaiCore) -> list[str]:
    messages = core.conversations.all_messages(core.workspace_id)
    return [m.content for m in messages if m.role == MessageRole.ASSISTANT.value]


@pytest.mark.parametrize("step", ["__init__", "child", "add", "fail", "ended_with", "end", "skip"])
@pytest.mark.parametrize("own_thread", [True, False], ids=["post-turn-job", "post-turn-inline"])
def test_a_fault_in_the_tracing_never_reaches_the_person(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, step: str, own_thread: bool
) -> None:
    core = build(tmp_path, Provider("groq", fail="TIMEOUT"), Provider("qwen"), embedder=RerankDown())
    core.assembler.query_rewriter = None
    monkeypatch.setattr(call_log.Span, step, broken)
    response, _ = core.chat(SaiRequest(input=QUESTION), async_cognition=own_thread, client_turn_id="client-turn-0001")
    assert response.status != "error" and "ANSWERMARKER" in response.text
    assert saved_answers(core) == [response.text]
    if own_thread:
        work(core)
        job = core.cognition_jobs.get_for_run(response.run_id, workspace_id=core.workspace_id)
        assert job is not None and job.status == JOB_SUCCEEDED
    calls = [r for r in file_rows(tmp_path) if r["schema"] == "model_call/1"]
    assert {"answer", "knowledge_extraction"} <= {r["stage"] for r in calls}, "the model calls are still logged"
    assert {r["run_id"] for r in calls} == {response.run_id}
    assert "a fault in the tracing" in caplog.text
    assert current_scope() == call_log.CallScope()


@pytest.mark.parametrize("step", ["__init__", "skip"])
def test_a_fault_in_the_tracing_leaves_a_failed_turn_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    core = build(tmp_path, Provider("groq", fail="TIMEOUT"))
    monkeypatch.setattr(call_log.Span, step, broken)
    response = chat(core)
    assert response.status == "error" and response.metadata["turn"]["turn_id"]


def test_a_log_that_cannot_be_written_costs_rows_and_not_the_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = build(tmp_path, Provider("groq"))

    def disk_full(*_: Any) -> bool:
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(call_log, "append_jsonl_lines", disk_full)
        response = chat(core)
        work(core)
    assert response.status != "error" and saved_answers(core) == [response.text]
    assert not (tmp_path / "usage" / "calls.jsonl").exists()
    later = chat(core, key="client-turn-0002")
    work(core)
    assert_one_tree(file_rows(tmp_path), root=later.run_id)


@pytest.mark.parametrize(
    "error", [ValueError("x"), KeyboardInterrupt(), RealDataWriteBlocked("x")], ids=lambda e: type(e).__name__
)
@pytest.mark.parametrize("tracing_works", [True, False])
def test_an_error_of_the_work_passes_through_unchanged(
    monkeypatch: pytest.MonkeyPatch, error: BaseException, tracing_works: bool
) -> None:
    if not tracing_works:
        monkeypatch.setattr(call_log.Span, "fail", broken)
        monkeypatch.setattr(call_log.Span, "end", broken)
    with pytest.raises(type(error)) as raised, turn_scope(None, run_id="run_1"), call_scope(stage="answer"):
        raise error
    assert raised.value is error
    assert current_scope() == call_log.CallScope()


def test_a_stop_signal_during_the_tracing_is_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupted(*_: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(call_log.Span, "ended_with", interrupted)
    with pytest.raises(KeyboardInterrupt), turn_scope(None, run_id="run_1"):
        stage_ended_with(ModelResponse(text="", provider="p", model="m"))


def test_a_stage_that_ends_after_its_root_is_still_written(tmp_path: Path) -> None:
    """Research past its deadline: the turn answers while a model call still runs on its own thread."""
    core = build(tmp_path, Provider("groq"))
    with turn_scope(core.router, run_id="run_late"):
        own = contextvars.copy_context()
        late = call_scope(stage="research_plan")
        own.run(late.__enter__)
    before = file_rows(tmp_path)
    own.run(core.router.generate_request, ModelRequest(prompt="x"))
    own.run(late.__exit__, None, None, None)
    call, stage = file_rows(tmp_path)[len(before) :]
    assert (stage["stage"], stage["parent_id"], stage["outcome"]) == ("research_plan", "run_late", "ok")
    assert call["parent_id"] == stage["span_id"] and stage["total_tokens"] == 110


def unsaved() -> PersistenceError:
    return PersistenceError(subsystem="x", operation="append", path_category="y", cause=OSError("disk full"))


def test_an_answer_that_was_not_saved_has_no_post_turn_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    core = build(tmp_path, Provider("groq"))
    real = core.conversations.append_message

    def only_the_question(*args: Any, **kwargs: Any) -> Any:
        if "assistant" in str(kwargs.get("role") or args).lower():
            raise unsaved()
        return real(*args, **kwargs)

    monkeypatch.setattr(core.conversations, "append_message", only_the_question)
    with pytest.raises(PersistenceError):
        chat(core)
    rows = file_rows(tmp_path)
    stages = assert_one_tree(rows, root=rows[0]["run_id"])
    assert [r["outcome"] for r in stages["post_turn"]] == ["skipped"]


def test_a_job_queued_by_a_resend_joins_the_first_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    core = build(tmp_path, Provider("groq"))
    with monkeypatch.context() as patch:
        patch.setattr(core.cognition_jobs, "enqueue", lambda **_: (_ for _ in ()).throw(unsaved()))
        response = chat(core)
    assert [r["outcome"] for r in file_rows(tmp_path) if r["stage"] == "post_turn"] == ["skipped"]
    assert chat(core).metadata["turn"]["replayed"]
    work(core)
    stages = assert_one_tree(file_rows(tmp_path), root=response.run_id)
    assert [r["outcome"] for r in stages["post_turn"]] == ["skipped", "ok"]


def test_inline_post_turn_work_that_fails_says_so(tmp_path: Path) -> None:
    core = build(tmp_path, Provider("groq", fail="TIMEOUT", only="KNOWLEDGE_EXTRACTION"))
    response, _ = core.chat(SaiRequest(input=QUESTION), client_turn_id="client-turn-0001")
    assert response.metadata["growth"]["error"]
    stages = assert_one_tree(file_rows(tmp_path), root=response.run_id)
    assert [r["outcome"] for r in stages["post_turn"]] == ["failed"] and stages["turn"][0]["outcome"] == "ok"


def test_a_fault_while_marking_failed_post_turn_work_costs_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = build(tmp_path, Provider("groq", fail="TIMEOUT", only="KNOWLEDGE_EXTRACTION"))
    monkeypatch.setattr(call_log.Span, "fail", broken)
    response, _ = core.chat(SaiRequest(input=QUESTION), client_turn_id="client-turn-0001")
    assert response.status != "error" and response.metadata["growth"]["error"]


def test_a_failed_research_call_is_a_failed_stage(tmp_path: Path) -> None:
    core = build(tmp_path, Provider("groq", fail="TIMEOUT"))
    response = core.handle(SaiRequest(input=QUESTION, metadata={"_research_mode": True}))
    stages: dict[str, Any] = {r["stage"]: r for r in file_rows(tmp_path) if r["schema"] == "turn_span/1"}
    plan = stages["research_plan"]
    assert (plan["outcome"], plan["error_code"], plan["run_id"]) == ("failed", "TIMEOUT", response.run_id)


def test_the_web_decision_is_not_logged_as_the_answer(tmp_path: Path) -> None:
    core = build(tmp_path, Provider("groq"))
    with turn_scope(core.router, run_id="run_web"):
        core.research_service._model_wants_web(SaiRequest(input=QUESTION), None)
    rows = file_rows(tmp_path)
    assert [r["stage"] for r in rows if r["schema"] == "model_call/1"] == ["web_decision"]
    assert [r["outcome"] for r in rows if r["stage"] == "answer"] == ["skipped"]

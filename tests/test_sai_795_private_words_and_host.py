"""SAI-795: a damaged research record stops the web search, and a model host that moves stops the rest of a job."""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sai.knowledge import claim_check
from sai.runtime import refine
from sai.runtime.research import ResearchStore, new_run
from tests.knowledge import test_auto_growth as ag
from tests.knowledge import test_library_jobs as lj
from tests.knowledge.test_claim_check_job import _region_with_claims, _wait
from tests.knowledge.test_claim_support_check import _consent, _labels
from tests.knowledge.test_handbook import IN_SOURCE, Writer, press, wait
from tests.knowledge.test_library_reorg import FakeRouter
from tests.knowledge.test_long_document_understanding import DOC as LONG
from tests.knowledge.test_refined_documents import Router, _source
from tests.test_living_004c_search import Q1, WS, _asks_for_an_old_word, _turn
from tests.test_runtime_chat_003a import http

server = ag.server

GOOD = {
    "research_run_id": "rr_old",
    "workspace_id": WS,
    "state": "COMPLETED",
    "client_turn_id": "k-old",
    "request": "about Zqoldest",
}


def _store(tmp_path: Path, *lines: str) -> ResearchStore:
    folder = tmp_path / "runs"
    folder.mkdir()
    (folder / "runs.jsonl").write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    return ResearchStore(persist=True, persist_dir=folder)


def _without(key: str) -> dict[str, Any]:
    return {k: v for k, v in GOOD.items() if k != key}


DAMAGE = {
    "torn line": json.dumps(GOOD)[:-20],
    "not a record": "[1, 2]",
    "no run id": json.dumps(_without("research_run_id")),
    "no workspace": json.dumps(_without("workspace_id")),
    "null workspace": json.dumps({**GOOD, "workspace_id": None}),
    "no request": json.dumps(_without("request")),
    "null request": json.dumps({**GOOD, "request": None}),
    "request not text": json.dumps({**GOOD, "request": 7}),
}


@pytest.mark.parametrize("line", DAMAGE.values(), ids=DAMAGE.keys())
def test_a_damaged_research_record_sends_no_search_and_the_answer_still_comes(tmp_path: Path, line: str) -> None:
    core, brave = _asks_for_an_old_word(tmp_path)
    core.research.store = _store(tmp_path, json.dumps({**GOOD, "research_run_id": "rr_fine", "request": "rice"}), line)
    run = _turn(core, "k-srch-damaged")
    assert brave.queries == []
    assert run["search"]["refused"] == "RESEARCH_RECORD_UNREADABLE"
    assert run["state"] == "COMPLETED"


def test_a_whole_record_still_searches_without_its_words(tmp_path: Path) -> None:
    core, brave = _asks_for_an_old_word(tmp_path)
    other = {**GOOD, "research_run_id": "rr_other", "workspace_id": "workspace.other", "request": None}
    core.research.store = _store(tmp_path, json.dumps(GOOD), json.dumps(other))
    _turn(core, "k-srch-whole")
    assert brave.queries == [Q1["query"]]


def test_a_row_that_a_later_one_replaced_does_not_count(tmp_path: Path) -> None:
    store = _store(tmp_path, json.dumps({**GOOD, "request": None}), json.dumps(GOOD))
    assert list(store.requests(workspace_id=WS, except_turn=None)) == ["about Zqoldest"]


def _run(text: str) -> dict[str, Any]:
    return new_run(
        workspace_id=WS,
        thread_id=None,
        client_turn_id=None,
        sai_run_id="r",
        trigger_origin="t",
        ui_mode=False,
        request_text=text,
    )


def _read(folder: Path) -> list[Any]:
    """The texts of the requests, or nothing when the store refuses to say."""
    try:
        found = ResearchStore(persist=True, persist_dir=folder).requests(workspace_id=WS, except_turn=None)
    except ValueError:
        return []
    return sorted(text for text in found if isinstance(text, str))


def _rows(folder: Path, *texts: str) -> list[bytes]:
    """The first row that the store writes of a run for each of these texts."""
    store = ResearchStore(persist=True, persist_dir=folder)
    for text in texts:
        store.save(_run(text))
    return (folder / "runs.jsonl").read_bytes().splitlines(keepends=True)


OLD, NEXT = "關於 Zqoldest 的合約", "關於 Zqnext 的合約"
NAMED = len('{"research_run_id": "rr_0123456789ab')


@pytest.mark.parametrize("first_row_is_whole", [True, False])
def test_a_row_cut_anywhere_by_a_crash_refuses_only_while_a_request_may_be_lost(
    tmp_path: Path, first_row_is_whole: bool
) -> None:
    (whole,) = _rows(tmp_path, OLD)
    cut_row = whole.replace(b'"CREATED"', b'"COMPLETED"').removesuffix(b"\n")
    file = tmp_path / "runs.jsonl"
    word = cut_row.index("關".encode())
    near = [1, 2, *range(NAMED - 2, NAMED + 3), *range(word - 1, word + 4), len(cut_row) - 1]
    for cut in sorted({*near, *range(NAMED, len(cut_row), 150)}):
        file.write_bytes((whole if first_row_is_whole else b"") + cut_row[:cut])
        known = first_row_is_whole and cut >= NAMED
        assert _read(tmp_path) == ([OLD] if known else []), cut
        store = ResearchStore(persist=True, persist_dir=tmp_path)
        store.interrupt_open()
        store.save(_run(NEXT))
        assert file.read_bytes().endswith(b"}\n")
        assert _read(tmp_path) == (sorted([OLD, NEXT]) if known else []), cut


def test_two_rows_on_one_line_cost_nothing_only_when_both_runs_have_a_whole_row(tmp_path: Path) -> None:
    one, two = _rows(tmp_path, OLD, NEXT)
    file = tmp_path / "runs.jsonl"
    file.write_bytes(one + one[:200] + two)
    assert _read(tmp_path) == []
    file.write_bytes(one + one[:200] + two[:NAMED] + b"\n" + two)
    assert _read(tmp_path) == sorted([OLD, NEXT])
    file.write_bytes(one + one[:200] + two[: NAMED - 1] + b"\n" + two)
    assert _read(tmp_path) == []


def test_zero_bytes_where_rows_were_refuse(tmp_path: Path) -> None:
    (one,) = _rows(tmp_path, OLD)
    for line in (bytes(300), one[:200] + bytes(300), bytes(300) + one):
        (tmp_path / "runs.jsonl").write_bytes(one + line + b"\n")
        assert _read(tmp_path) == []


def test_a_later_row_cut_by_a_crash_leaves_the_search_on_and_its_words_at_home(tmp_path: Path) -> None:
    core, brave = _asks_for_an_old_word(tmp_path)
    core.research.store = _store(tmp_path, json.dumps(GOOD), json.dumps(GOOD)[:-20])
    _turn(core, "k-srch-cut")
    assert brave.queries == [Q1["query"]]


def test_a_request_without_a_turn_protects_the_words_of_other_runs_without_one(tmp_path: Path) -> None:
    store = _store(tmp_path, json.dumps({**GOOD, "client_turn_id": None}))
    assert list(store.requests(workspace_id=WS, except_turn=None)) == [GOOD["request"]]


class _Moving(FakeRouter):
    """A service whose host changes while it answers call number `after`."""

    def __init__(self, label: str, after: int) -> None:
        service = SimpleNamespace(base_url="http://127.0.0.1:11434/v1")

        def reply(request: Any) -> str:
            if len(self.requests) == after:
                service.base_url = "https://models.example.com/v1"
            return _labels(label)(request)

        super().__init__(reply)
        self.providers = {"fakeprov": service}


def _check(store: Any, router: FakeRouter, region_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    view = claim_check.preview(store, router, ("fakeprov", "m"), region_id)
    body = {"region_id": region_id, "consent": _consent(view)}
    _wait(store, claim_check.start(store, router, ("fakeprov", "m"), body)["id"])
    return view, claim_check.last(store, region_id) or {}


def test_a_claim_check_stops_when_the_host_moves_and_keeps_what_it_has(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(claim_check, "BATCH", 1)
    _library, store, rid = _region_with_claims(tmp_path, ["評估血壓很重要", "護理需要細心"])
    router = _Moving("NEUTRAL", after=1)
    view, kept = _check(store, router, rid)
    assert (view["calls"], len(router.requests)) == (2, 1)
    assert (kept["error"], kept["calls"], kept["labelled"], kept["not_checked"]) == ("host_changed", 1, 1, 1)
    assert sum(c.mismatch_count for c in store.list(region_id=rid)) == 1, "the answer that came stays"


def test_the_quotes_are_not_sent_when_the_host_moves_while_the_claims_are_compared(tmp_path, monkeypatch) -> None:
    _library, store, rid = _region_with_claims(tmp_path, ["評估血壓很重要", "護理需要細心"])
    store.wordings().path.unlink()
    router = _Moving("NEUTRAL", after=1)
    view, kept = _check(store, router, rid)
    assert (view["calls"], len(router.requests)) == (2, 1)
    assert (kept["error"], kept["calls"], kept["labelled"], kept["not_checked"]) == ("host_changed", 1, 0, 2)


def test_the_claims_are_not_compared_on_a_host_that_moved_after_the_first_list(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("sai.knowledge.claim_wordings.NAME_AT_ONCE", 2)
    _library, store, rid = _region_with_claims(tmp_path, ["評估血壓很重要", "護理需要細心", "量測前先休息"])
    store.wordings().path.unlink()
    router = _Moving("NEUTRAL", after=1)
    _view, kept = _check(store, router, rid)
    assert (len(router.requests), kept["calls"], kept["error"]) == (1, 1, "host_changed")


def test_an_organise_job_does_not_ask_the_next_model_on_another_host(tmp_path: Path, monkeypatch) -> None:
    router = lj.FakeRouter(status="error", error_code="RATE_LIMITED")
    monkeypatch.setattr(router, "model_chain", lambda *_a, **_k: ["fake-model", "second-model"])
    jobs, reorg, _service, _ids = lj._setup(tmp_path, router)
    _grant, job = lj._job(jobs, reorg)

    def moves() -> None:
        router.providers["fakeprov"].base_url = "https://elsewhere.example/v1"

    router.on_call = moves
    done = jobs.process(job["id"])
    assert (len(router.calls), done["reason"]) == (1, "egress_host_changed")


def test_an_organise_job_does_not_ask_again_for_json_on_another_host(tmp_path: Path) -> None:
    router = lj.FakeRouter("no json")
    jobs, reorg, _service, _ids = lj._setup(tmp_path, router)
    _grant, job = lj._job(jobs, reorg)

    def moves() -> None:
        router.providers["fakeprov"].base_url = "https://elsewhere.example/v1"

    router.on_call = moves
    done = jobs.process(job["id"])
    assert (len(router.calls), done["reason"]) == (1, "egress_host_changed")


def test_a_handbook_sends_no_later_step_to_another_host(server) -> None:
    _core, base, router = server
    writer = router.providers["qwen"] = Writer()
    writer.base_url = "http://127.0.0.1:11434/v1"
    sids = ag.import_files(base, {"a.html": "甲", "b.html": "乙"}, body=IN_SOURCE)

    def moves() -> None:
        writer.base_url = "https://models.example.com/v1"

    writer.wait = moves
    ended = wait(base, press(base, sids))
    assert writer.steps == ["write"]
    assert {row["reason"] for row in ended["lost"]} == {"egress_host_changed"}


def test_reading_stops_when_the_host_moves_and_keeps_the_parts_it_has(tmp_path: Path) -> None:
    library, _service, sid = _source(tmp_path, LONG)
    service = SimpleNamespace(model="mock-a", base_url="http://127.0.0.1:11434/v1")

    class Moves(Router):
        def answer(self, prompt: str) -> dict[str, Any]:
            service.base_url = "https://models.example.com/v1"
            return super().answer(prompt)

    router = Moves()
    router.providers = {"fakeprov": service}
    route = ("fakeprov", "mock-a")
    shown = refine.preview(library, router, route, sid)
    consent = {"purpose": shown["purpose"], **{k: shown[k] for k in ("provider", "scope", "egress_host")}}
    assert shown["windows"] > 1
    read = refine.respond(library, router, route, sid, {"consent": consent})
    assert (len(router.requests), read["status"], len(read["windows_failed"])) == (1, "PARTIAL", shown["windows"] - 1)


class _Essence(Writer):
    """Says one sentence about each source it is shown, from a host that moves at the first call."""

    def claims(self, prompt: str) -> str:
        ids = list(dict.fromkeys(re.findall(r'"id": "([^"]+)"', prompt)))
        logic = [{"text": "甲", "kind": "inferred", "source_ids": ids}]
        return json.dumps({"summary": "甲", "logic": logic, "stances": []}, ensure_ascii=False)


def _essence(server: Any, sources: int, code: str | None = None) -> tuple[_Essence, dict[str, Any]]:
    _core, base, router = server
    writer = router.providers["qwen"] = _Essence()
    writer.base_url = "http://127.0.0.1:11434/v1"
    writer.errors = {"claims": code} if code else {}
    sids = ag.import_files(base, {f"{n}.html": f"第{n}本" for n in range(sources)}, body=IN_SOURCE)
    hosts = http("GET", f"{base}/v1/essence")[1]["reach"]["egress_hosts"]

    def moves() -> None:
        writer.base_url = "https://models.example.com/v1"

    writer.wait = moves
    status, said = ag.post(base, "/v1/essence", {"source_ids": sids, "language": "zh-TW", "egress_hosts": hosts})
    assert status == 200
    return writer, said


def test_an_overview_keeps_the_batch_it_has_and_sends_no_later_one_to_another_host(server) -> None:
    writer, said = _essence(server, sources=9)
    assert len(writer.seen) == 1
    assert (said["ok"], len(said["used"]), len(said["unread"])) == (True, 8, 1)


def test_an_overview_asks_no_second_model_on_another_host_and_says_why(server) -> None:
    writer, said = _essence(server, sources=1, code="QUOTA_EXHAUSTED")
    assert (len(writer.seen), said["ok"], said["error"]) == (1, False, "host_changed")

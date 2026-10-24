"""SAI-V4-PRODUCTION-M6b (ADR-068, SPEC `growth_loop`): memory list, review -> Case, north star."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from sai.runtime import learning
from sai.runtime.core import SaiCore
from sai.runtime.daily import DailyStore
from sai.runtime.excerpts import ExcerptStore
from sai.runtime.memory import MemoryRecord, MemoryStore
from sai.runtime.outcome import OutcomeRecord, OutcomeStore
from tests.test_excerpts_m2 import _call
from tests.test_reset_context_workspace import _serve

WS = "workspace.local-default"
ANCHOR = {"kind": "chat", "thread_id": "thr_x", "message_id": "msg_x", "start": 0, "end": 4, "quote_hash": "h"}
REVIEW = {"done": ["wrote the plan"], "deferred": [], "blocked": "", "learned": "Mornings suit deep work.",
          "energy": 4}


def _core(tmp_path: Path, ws: str = WS, *, memory: MemoryStore | None = None,
          daily: DailyStore | None = None) -> SaiCore:
    return SaiCore(prefer_mock=True, development_mode=True, workspace_id=ws,
                   memory=memory or MemoryStore(persist=True, persist_dir=tmp_path / "memory"),
                   outcomes=OutcomeStore(persist=True, persist_dir=tmp_path / "outcomes"),
                   excerpts=ExcerptStore(persist=True, persist_dir=tmp_path / "highlights"),
                   daily=daily or DailyStore(persist=True, persist_dir=tmp_path / "daily"))


@pytest.fixture
def served(monkeypatch, tmp_path):
    core = _core(tmp_path)
    httpd, base = _serve(monkeypatch, core)
    yield core, base
    httpd.shutdown()


def _cases(core: SaiCore) -> list[MemoryRecord]:
    return core.memory.list_by_kind("CASE", workspace_id=core.workspace_id, limit=1000)


# -- N1: memory list ------------------------------------------------------------


def test_memory_list_is_read_only_scoped_and_bounded(served, tmp_path):
    core, base = served
    a = core.memory.append(MemoryRecord(kind="CASE", workspace_id=WS, source_run_ids=["run_a"], title="A",
                                        content="x" * 5000, status="OBSERVED"))
    core.memory.append(MemoryRecord(kind="CASE", workspace_id="ws.other", source_run_ids=["run_z"], title="Z",
                                    content="foreign", status="OBSERVED"))
    p = core.memory.append(MemoryRecord(kind="PATTERN", workspace_id=WS, source_run_ids=["run_a", "run_b"],
                                        title="P", content="pattern", status="CANDIDATE",
                                        metadata={"evidence_case_ids": [a.id, "mem_b"]}))
    before = (tmp_path / "memory" / "records.jsonl").read_bytes()
    status, body = _call("GET", f"{base}/v1/memory")
    assert status == 200 and body["count"] == 2
    assert {i["id"] for i in body["items"]} == {a.id, p.id}
    case = next(i for i in body["items"] if i["id"] == a.id)
    assert len(case["content"]) <= 1000 and case["evidence_count"] == 1 and case["independence_keys"] == ["run:run_a"]
    pat = next(i for i in body["items"] if i["id"] == p.id)
    assert pat["evidence_count"] == 2 and pat["independence_keys"] == ["run:run_a", "run:run_b"]
    assert set(case) == {"id", "kind", "status", "title", "content", "source_run_ids", "independence_keys",
                         "evidence_count", "created_at", "metadata"}
    assert case["metadata"] == {}  # an old record: no summary data, the UI shows its text as is

    assert [i["id"] for i in _call("GET", f"{base}/v1/memory?kind=PATTERN")[1]["items"]] == [p.id]
    assert _call("GET", f"{base}/v1/memory?kind=CASE&status=CANDIDATE")[1]["count"] == 0
    assert _call("GET", f"{base}/v1/memory?limit=1")[1]["count"] == 1
    assert _call("GET", f"{base}/v1/memory?kind=NOTE")[0] == 400
    assert _call("GET", f"{base}/v1/memory?limit=0")[0] == 400
    assert _call("GET", f"{base}/v1/memory?limit=201")[0] == 400
    assert (tmp_path / "memory" / "records.jsonl").read_bytes() == before


def test_memory_list_passes_only_the_summary_keys_of_this_workspace(served):
    core, base = served
    md = {"kind": "run_case", "capability": "chat", "outcome_type": "PARTIAL", "feedback": "half of it",
          "run_id": "run_secret", "personal_context_refs": ["ctx_secret"], "provider": "p", "workspace_id": WS}
    own = core.memory.append(MemoryRecord(kind="CASE", workspace_id=WS, source_run_ids=["run_a"], title="t",
                                          content="Outcome: PARTIAL.", status="OBSERVED", metadata=md))
    core.memory.append(MemoryRecord(kind="CASE", workspace_id="ws.other", source_run_ids=["run_z"], title="Z",
                                    content="foreign", status="OBSERVED", metadata={**md, "feedback": "foreign"}))
    body = _call("GET", f"{base}/v1/memory")[1]
    assert [i["id"] for i in body["items"]] == [own.id]  # W1: still only this Workspace
    assert body["items"][0]["metadata"] == {"kind": "run_case", "capability": "chat", "outcome_type": "PARTIAL",
                                            "feedback": "half of it"}
    assert "run_secret" not in str(body) and "ctx_secret" not in str(body)


def test_new_run_case_metadata_names_its_kind():
    out = OutcomeRecord(run_id="run_1", workspace_id=WS, outcome_type="PARTIAL", result="PARTIAL", feedback="half")
    md = learning._case_metadata(out, {"capability": "chat"}, WS)
    assert (md["kind"], md["capability"], md["outcome_type"], md["feedback"]) == ("run_case", "chat", "PARTIAL", "half")
    assert set(learning.SUMMARY_KEYS) == {"kind", "capability", "outcome_type", "feedback", "learned", "blocked",
                                          "done", "case_count"}


# -- N4: review -> Case ---------------------------------------------------------


def test_review_case_is_explicit_idempotent_and_never_from_outcome_alone(served, monkeypatch):
    core, base = served

    def boom(**_):
        raise AssertionError("run-based learning must not run for a review")

    monkeypatch.setattr(learning, "generate_learning_from_outcome", boom)
    assert _call("POST", f"{base}/v1/daily/2026-10-21/review/case", {})[1]["error"] == "review_not_found"
    assert _call("POST", f"{base}/v1/daily/2026-10-21/review", REVIEW)[0] == 200
    # saving a review (and its REFLECTION Outcome) makes no Case by itself
    assert _cases(core) == []

    assert _call("POST", f"{base}/v1/daily/2026-10-21/review/case", {}, origin="https://evil.example")[0] == 403
    status, body = _call("POST", f"{base}/v1/daily/2026-10-21/review/case", {})
    assert status == 200 and body["created"] is True, body
    case = body["case"]
    md = case["metadata"]
    assert (case["kind"], case["status"], case["source_run_ids"]) == ("CASE", "OBSERVED", [])
    assert (md["origin"], md["independence_key"], md["review_revision"]) == ("DAILY_REVIEW", "review:2026-10-21", 1)
    assert md["review_id"].startswith("drv_") and "Mornings suit deep work." in case["content"]
    # A12: the parts of the English content, as data
    assert (md["kind"], md["learned"], md["blocked"], md["done"]) == ("review_case", "Mornings suit deep work.", "",
                                                                    ["wrote the plan"])

    again = _call("POST", f"{base}/v1/daily/2026-10-21/review/case", {})[1]
    assert again["created"] is False and again["case"]["id"] == case["id"]
    assert len(_cases(core)) == 1

    # a new review revision may become a new Case, still one observation (same date)
    _call("POST", f"{base}/v1/daily/2026-10-21/review", {**REVIEW, "learned": "Evenings too.", "expected_revision": 1})
    third = _call("POST", f"{base}/v1/daily/2026-10-21/review/case", {})[1]
    assert third["created"] is True and third["case"]["metadata"]["review_revision"] == 2
    assert third["pattern_id"] is None
    assert core.memory.list_by_kind("PATTERN", workspace_id=WS) == []

    # a different date is independent evidence -> a Pattern Candidate, never CONFIRMED
    _call("POST", f"{base}/v1/daily/2026-10-22/review", REVIEW)
    fourth = _call("POST", f"{base}/v1/daily/2026-10-22/review/case", {})[1]
    pattern = core.memory.get(fourth["pattern_id"])
    assert pattern.status == "CANDIDATE" and pattern.metadata["independent_run_count"] == 2
    assert pattern.metadata["independence_keys"] == ["review:2026-10-21", "review:2026-10-22"]
    assert pattern.source_run_ids == []
    assert {k: pattern.metadata[k] for k in ("kind", "outcome_type", "capability", "case_count")} == \
        {"kind": "pattern", "outcome_type": "REFLECTION", "capability": "daily_review", "case_count": 2}
    assert pattern.title.startswith("2 similar REFLECTION cases")  # the English text is unchanged

    # an empty review has nothing to learn from
    _call("POST", f"{base}/v1/daily/2026-10-23/review", {**REVIEW, "done": [], "learned": ""})
    assert _call("POST", f"{base}/v1/daily/2026-10-23/review/case", {})[1]["error"] == "review_has_no_content"
    assert _call("POST", f"{base}/v1/daily/2026-02-30/review/case", {})[1]["error"] == "invalid_date"


def test_reflection_outcome_alone_never_enters_learning(tmp_path):
    memory = MemoryStore(persist=False)
    out = OutcomeRecord(run_id="", workspace_id=WS, outcome_type="REFLECTION", result="x", user_confirmed=True,
                        origin="DAILY_REVIEW", review_id="drv_x")
    res = learning.generate_learning_from_outcome(outcome=out, trustworthy=True, history_status="COMPLETE",
                                                  run_summary={}, memory=memory)
    assert res["learning_status"] == "SKIPPED" and memory.count() == 0


def test_run_cases_are_counted_as_before():
    memory = MemoryStore(persist=False)

    def run_case(run_id: str) -> MemoryRecord:
        return memory.append(MemoryRecord(kind="CASE", workspace_id=WS, source_run_ids=[run_id], status="OBSERVED",
                                          title="t", content="c", metadata={"outcome_type": "ACCEPTED",
                                                                            "capability": "chat"}))

    first = run_case("run_1")
    assert learning._maybe_create_pattern_candidate(memory, WS, run_case("run_1")) is None  # same run twice
    # a review Case of the same direction does not join run evidence (different capability)
    memory.append(MemoryRecord(kind="CASE", workspace_id=WS, status="OBSERVED", title="r", content="r",
                               metadata={"outcome_type": "ACCEPTED", "capability": "daily_review",
                                         "independence_key": "review:2026-10-21"}))
    assert learning._maybe_create_pattern_candidate(memory, WS, first) is None
    pattern = learning._maybe_create_pattern_candidate(memory, WS, run_case("run_2"))
    assert pattern is not None and pattern.metadata["independent_run_count"] == 2
    assert sorted(pattern.source_run_ids) == ["run_1", "run_2"]
    assert pattern.metadata["independence_keys"] == ["run:run_1", "run:run_2"]


def test_review_case_workspace_isolation(monkeypatch, tmp_path):
    shared_daily = DailyStore(persist=True, persist_dir=tmp_path / "daily")
    shared_memory = MemoryStore(persist=True, persist_dir=tmp_path / "memory")
    mine = _core(tmp_path, memory=shared_memory, daily=shared_daily)
    mine.save_daily_review("2026-10-21", REVIEW)
    mine.daily_review_case("2026-10-21")
    other = _core(tmp_path / "o", ws="ws.other", memory=shared_memory, daily=shared_daily)
    httpd, base = _serve(monkeypatch, other)
    try:
        assert _call("POST", f"{base}/v1/daily/2026-10-21/review/case", {})[0] == 404
        assert _call("GET", f"{base}/v1/memory")[1]["count"] == 0
        assert _call("GET", f"{base}/v1/metrics/north-star")[1]["recalled"] == 0
    finally:
        httpd.shutdown()


# -- north star -------------------------------------------------------------------


def _excerpt(core: SaiCore, quote: str, *, days_old: int = 0) -> str:
    e = core.excerpts.create(workspace_id=core.workspace_id, quote=quote, note="", intent="INSIGHT", anchor=ANCHOR,
                             quote_origin="USER_TEXT", filing={"concept_ref": None, "status": None, "origin": None},
                             link_ids=[])
    if days_old:
        old = (datetime.now(timezone.utc) - timedelta(days=days_old)).isoformat(timespec="seconds")
        core.excerpts._current[e.id] = replace(e, created_at=old)
    return e.id


def test_north_star_counts(served):
    core, base = served
    assert _call("GET", f"{base}/v1/metrics/north-star")[1] == {"ok": True, "recalled": 0, "used_in_decision": 0,
                                                               "not_recalled_60d": 0}
    used = _excerpt(core, "runway first", days_old=90)
    recalled_only = _excerpt(core, "hire slowly", days_old=90)
    stale = _excerpt(core, "never recalled", days_old=61)
    _excerpt(core, "new and unrecalled")  # younger than 60 days: not counted
    deleted = _excerpt(core, "deleted later")
    t = core.conversations.create_thread(workspace_id=WS, title="t")
    core.conversations.append_message(thread_id=t.id, role="ASSISTANT", content="a", workspace_id=WS, run_id="run_1",
                                      metadata={"excerpts_used": [{"excerpt_id": used}, {"excerpt_id": deleted}]})
    core.conversations.append_message(thread_id=t.id, role="ASSISTANT", content="b", workspace_id=WS, run_id="run_2",
                                      metadata={"excerpts_used": [{"excerpt_id": recalled_only}]})
    core.conversations.append_message(thread_id=t.id, role="USER", content="u", workspace_id=WS,
                                      metadata={"excerpts_used": [{"excerpt_id": stale}]})  # not an answer
    core.outcomes.append(OutcomeRecord(run_id="run_1", workspace_id=WS, outcome_type="REJECTED", result="no"))
    core.outcomes.append(OutcomeRecord(run_id="run_1", workspace_id=WS, outcome_type="ACCEPTED", result="ok"))
    core.outcomes.append(OutcomeRecord(run_id="run_2", workspace_id=WS, outcome_type="ACCEPTED", result="ok"))
    core.outcomes.append(OutcomeRecord(run_id="run_2", workspace_id=WS, outcome_type="REJECTED", result="no"))
    core.excerpts.delete(deleted, workspace_id=WS, expected_revision=1)
    status, body = _call("GET", f"{base}/v1/metrics/north-star")
    assert status == 200
    assert body == {"ok": True, "recalled": 2, "used_in_decision": 1, "not_recalled_60d": 1}

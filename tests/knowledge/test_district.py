"""SAI-309: the district panel shows only stored facts, per domain."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from sai.changes import CONCEPT_CREATED, CONCEPTS_MERGED, record_change
from sai.runtime.conversation import ConversationStore
from sai.runtime.district import districts
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.personal_context import PersonalContextStore

NOW = datetime(2026, 11, 8, 10, 0, tzinfo=timezone.utc)

GRAPH = {
    "domains": [
        {"id": "d1", "label": "半馬訓練", "created_at": "2026-06-01T00:00:00+00:00", "last_observed_at": "2026-11-07T00:00:00+00:00",
         "metadata": {"automation": "tell"}},
        {"id": "d2", "label": "木工", "metadata": {"automation": "bogus"}},
    ],
    "knowledge_nodes": [
        {"id": "k1", "title": "配速", "kind": "CONCEPT", "lifecycle": "CONFIRMED", "growth_history": [{"kind": "challenged"}, {"kind": "strengthened"}]},
        {"id": "k2", "title": "每週一次長跑", "kind": "CLAIM", "lifecycle": "PROVISIONAL", "growth_history": []},
        {"id": "k3", "title": "已確認的主張", "kind": "CLAIM", "lifecycle": "CONFIRMED", "growth_history": []},
        {"id": "k4", "title": "只是概念", "kind": "CONCEPT", "lifecycle": "PROVISIONAL", "growth_history": []},
        {"id": "k5", "title": "凳子", "kind": "CONCEPT", "lifecycle": "CONFIRMED", "growth_history": []},
    ],
    "placements": [
        {"domain_ref": "d1", "knowledge_ref": k, "support_refs": s} for k, s in
        (("k1", ["s1", "s2"]), ("k2", ["s2"]), ("k3", ["s3"]), ("k4", []))
    ] + [{"domain_ref": "d2", "knowledge_ref": "k5", "support_refs": ["s9"]}],
}


def _core(tmp_path, graph=GRAPH):
    context = PersonalContextStore(persist=False)
    return SimpleNamespace(
        workspace_id="ws1",
        library=SimpleNamespace(file=tmp_path / "library.jsonl"),
        world_graph=SimpleNamespace(build=lambda: graph),
        conversations=ConversationStore(persist=False),
        personal_context=context,
    )


def _snap(tmp_path, date, d1, d2=0):
    row = {"id": "snap." + date, "tenant_id": "ws1", "version": 1, "date": date, "links": [],
           "domains": [{"id": "d1", "source_count": d1, "concept_count": 1}, {"id": "d2", "source_count": d2, "concept_count": 1}]}
    with (tmp_path / "world_snapshots.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def test_months_are_the_last_snapshot_of_each_month_and_this_month_says_what_was_added(tmp_path, monkeypatch):
    monkeypatch.setattr("sai.runtime.district.ensure_today_snapshot", lambda core: None)  # it uses the real date, not NOW
    core = _core(tmp_path)
    _snap(tmp_path, "2026-09-10", 1)
    _snap(tmp_path, "2026-09-28", 2)
    _snap(tmp_path, "2026-10-30", 2)
    _snap(tmp_path, "2026-11-08", 3)
    d = districts(core, now=NOW)["d1"]
    assert d["months"] == [{"month": "2026-09", "sources": 2}, {"month": "2026-10", "sources": 2}, {"month": "2026-11", "sources": 3}]
    assert d["sources"] == 3 and d["month"]["sources_added"] == 1
    assert d["since"].startswith("2026-06") and d["last_seen"].startswith("2026-11-07")


def test_no_snapshot_last_month_means_no_claim_about_this_month(tmp_path):
    core = _core(tmp_path)
    _snap(tmp_path, "2026-08-30", 1)
    assert districts(core, now=NOW)["d1"]["month"]["sources_added"] is None


def test_concepts_new_and_tidy_count_this_domains_concepts_only_in_the_window(tmp_path):
    core = _core(tmp_path)
    record_change(CONCEPT_CREATED, subject_kind="concept", subject_id="k1", summary="x", tenant_id="ws1")
    record_change(CONCEPT_CREATED, subject_kind="concept", subject_id="k5", summary="other domain", tenant_id="ws1")
    record_change(CONCEPT_CREATED, subject_kind="concept", subject_id="k2", summary="other tenant", tenant_id="ws2")
    record_change(CONCEPTS_MERGED, subject_kind="concept", subject_id="k1", summary="y", tenant_id="ws1")
    now = datetime.now(timezone.utc)
    out = districts(core, now=now)
    assert out["d1"]["month"]["concepts_new"] == 1 and out["d1"]["tidy"] == 1
    assert out["d2"]["month"]["concepts_new"] == 1 and out["d2"]["tidy"] == 0
    later = districts(core, now=now.replace(year=now.year + 1))
    assert later["d1"]["month"]["concepts_new"] == 0 and later["d1"]["tidy"] == 0


def test_a_concept_shown_through_its_sources_counts_for_that_region(tmp_path):
    """SAI-554: the region page lists it, so its month counters and opens count it too."""
    graph = {
        **GRAPH,
        "knowledge_nodes": [
            *GRAPH["knowledge_nodes"],
            {
                "id": "k6",
                "title": "刨刀",
                "kind": "CONCEPT",
                "derived_region_ids": ["d2"],
                "growth_history": [{"kind": "challenged"}],
            },
        ],
    }
    core = _core(tmp_path, graph)
    record_change(CONCEPT_CREATED, subject_kind="concept", subject_id="k6", summary="x", tenant_id="ws1")
    record_change(CONCEPTS_MERGED, subject_kind="concept", subject_id="k6", summary="y", tenant_id="ws1")
    d2 = districts(core, now=datetime.now(timezone.utc))["d2"]
    assert d2["month"]["concepts_new"] == 1 and d2["tidy"] == 1
    assert [(o["k"], o["title"]) for o in d2["opens"]] == [("red", "刨刀")]


def test_a_change_just_before_local_midnight_belongs_to_the_local_day(tmp_path):
    core = _core(tmp_path)
    record_change(CONCEPT_CREATED, subject_kind="concept", subject_id="k1", summary="x", tenant_id="ws1")
    at = datetime.fromisoformat(json.loads(open(_changes_path(), encoding="utf-8").readline())["at"])
    last = at.replace(month=1, day=31, hour=23, minute=30)
    lines = [json.loads(line) for line in open(_changes_path(), encoding="utf-8")]
    lines[0]["at"] = last.isoformat(timespec="seconds")
    open(_changes_path(), "w", encoding="utf-8").write("\n".join(json.dumps(r) for r in lines) + "\n")
    feb = last.replace(month=2, day=2)
    assert districts(core, offset_minutes=0, now=feb)["d1"]["month"]["concepts_new"] == 0
    assert districts(core, offset_minutes=480, now=feb)["d1"]["month"]["concepts_new"] == 1


def _changes_path():
    from sai.changes import ChangeLogStore
    return ChangeLogStore().path


def test_goals_are_confirmed_goals_that_share_a_concept_name_with_the_domain(tmp_path):
    core = _core(tmp_path)
    ctx = core.personal_context
    ctx.create(category="GOAL", title="把配速練到 6 分", content="", workspace_id="ws1")
    ctx.create(category="GOAL", title="學日語", content="", workspace_id="ws1")
    ctx.create(category="VALUE", title="配速不重要", content="", workspace_id="ws1")
    ctx.create(category="PROJECT", title="年底半馬訓練", content="", workspace_id="ws1")
    ctx.create(category="GOAL", title="還沒確認的配速目標", content="", origin="INFERRED", workspace_id="ws1")
    out = districts(core, now=NOW)
    assert out["d1"]["goals"] == ["年底半馬訓練"]
    assert out["d2"]["goals"] == []


def test_a_short_or_partial_name_does_not_claim_a_goal(tmp_path):
    graph = {
        "domains": [{"id": "d1", "label": "UI"}, {"id": "d2", "label": "目標"}, {"id": "d3", "label": "Web Design"}],
        "knowledge_nodes": [], "placements": [],
    }
    ctx = (core := _core(tmp_path, graph)).personal_context
    ctx.create(category="GOAL", title="build a quiet room", content="", workspace_id="ws1")
    ctx.create(category="GOAL", title="我的目標是睡飽", content="", workspace_id="ws1")
    ctx.create(category="GOAL", title="Learn web design basics", content="", workspace_id="ws1")
    out = districts(core, now=NOW)
    assert out["d1"]["goals"] == [] and out["d2"]["goals"] == []
    assert out["d3"]["goals"] == ["Learn web design basics"]
    ctx.create(category="GOAL", title="Polish the UI", content="", workspace_id="ws1")
    assert districts(core, now=NOW)["d1"]["goals"] == ["Polish the UI"]


def test_snapshot_rows_without_a_date_or_with_bad_domains_are_skipped(tmp_path):
    core = _core(tmp_path)
    with (tmp_path / "world_snapshots.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"id": "a", "tenant_id": "ws1", "version": 1, "links": [], "domains": []}) + "\n")
        f.write(json.dumps({"id": "b", "tenant_id": "ws1", "version": 1, "date": "2026-10-30", "links": [], "domains": [{"id": "d1"}, {"id": "d2", "source_count": "x"}]}) + "\n")
    _snap(tmp_path, "2026-10-31", 2)
    assert districts(core, now=NOW)["d1"]["month"]["sources_added"] is not None


def test_opens_list_challenged_concepts_and_unanswered_questions_only(tmp_path):
    core = _core(tmp_path)
    t = core.conversations.create_thread(workspace_id="ws1").id
    for _ in range(2):
        core.conversations.append_message(thread_id=t, role="USER", content="長距離的配速要怎麼抓", workspace_id="ws1")
        core.conversations.append_message(thread_id=t, role="ASSISTANT", content="a", workspace_id="ws1", metadata={"status": "ok", "citations": []})
    d = districts(core, now=NOW)
    opens = d["d1"]["opens"]
    assert [(o["k"], o["title"]) for o in opens] == [
        ("red", "配速"), ("ask", "長距離的配速要怎麼抓")]
    assert opens[0]["n"] == 1 and opens[1]["n"] == 2 and d["d1"]["opens_more"] == 0
    assert d["d2"]["opens"] == []


def test_opens_are_capped_and_the_rest_is_counted(tmp_path):
    nodes = [{"id": f"c{i}", "title": f"概念{i:02d}", "kind": "CONCEPT", "lifecycle": "PROVISIONAL", "growth_history": [{"kind": "challenged"}]} for i in range(9)]
    graph = {"domains": [{"id": "d1", "label": "甲"}], "knowledge_nodes": nodes,
             "placements": [{"domain_ref": "d1", "knowledge_ref": n["id"], "support_refs": []} for n in nodes]}
    d = districts(_core(tmp_path, graph), now=NOW)["d1"]
    assert len(d["opens"]) == 6 and d["opens_more"] == 3


def test_automation_defaults_to_suggest_and_an_unknown_stored_value_is_ignored(tmp_path):
    out = districts(_core(tmp_path), now=NOW)
    assert out["d1"]["automation"] == "tell" and out["d2"]["automation"] == "suggest"


def test_an_empty_world_gives_no_districts(tmp_path):
    assert districts(_core(tmp_path, {"domains": [], "knowledge_nodes": [], "placements": []}), now=NOW) == {}


def test_the_setting_is_stored_survives_a_reload_and_only_three_levels_exist(tmp_path):
    store = DomainCandidateStore(persist=True, persist_dir=tmp_path)
    dom = store.form_or_reinforce(workspace_id="ws1", label="木工", observation=DomainObservation(
        observation_ref="o1", support_kind=SupportKind.DURABLE_KNOWLEDGE_SUPPORT, knowledge_ref="k1", independence_key="s1"))
    assert dom.metadata.get("automation") is None
    store.set_automation(dom.id, workspace_id="ws1", level="do")
    with pytest.raises(ValueError):
        store.set_automation(dom.id, workspace_id="ws1", level="always")
    assert store.set_automation("nope", workspace_id="ws1", level="tell") is None
    again = DomainCandidateStore(persist=True, persist_dir=tmp_path)
    assert again.get(dom.id, workspace_id="ws1").metadata["automation"] == "do"
    again.form_or_reinforce(workspace_id="ws1", label="木工", observation=DomainObservation(
        observation_ref="o2", support_kind=SupportKind.DURABLE_KNOWLEDGE_SUPPORT, knowledge_ref="k2", independence_key="s2"))
    assert again.get(dom.id, workspace_id="ws1").metadata["automation"] == "do"


def test_http_districts_are_private_and_the_setting_round_trips(monkeypatch):
    from sai.runtime.core import SaiCore
    from tests.test_excerpts_m2 import _call
    from tests.test_reset_context_workspace import _serve

    core = SaiCore(prefer_mock=True, development_mode=True)
    dom = core.domain_candidates.form_or_reinforce(workspace_id=core.workspace_id, label="木工", observation=DomainObservation(
        observation_ref="o1", support_kind=SupportKind.DURABLE_KNOWLEDGE_SUPPORT, knowledge_ref="k1", independence_key="s1"))
    httpd, base = _serve(monkeypatch, core)
    try:
        url = f"{base}/v1/world/districts"
        assert _call("GET", url, origin="https://evil.example") == (403, {"ok": False, "error": "forbidden_origin"})
        assert _call("GET", url, origin=None)[0] == 403
        assert _call("GET", url + "?tz_offset_minutes=9999")[0] == 400
        status, body = _call("GET", url + "?tz_offset_minutes=480")
        assert status == 200 and body["districts"][dom.id]["automation"] == "suggest"
        patch = f"{base}/v1/world/domains/{dom.id}"
        assert _call("PATCH", patch, {"automation": "tell"})[0] == 200
        assert _call("PATCH", patch, {"automation": "always"})[0] == 400
        assert _call("GET", url)[1]["districts"][dom.id]["automation"] == "tell"
    finally:
        httpd.shutdown()

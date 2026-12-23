"""SAI-309: the district panel shows only stored facts, per domain."""

import json
from types import SimpleNamespace

from sai.runtime.conversation import ConversationStore
from sai.runtime.district import districts
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.domain_placement import DomainPlacementStore
from sai.runtime.personal_context import PersonalContextStore

GRAPH = {
    "domains": [
        {
            "id": "d1",
            "label": "半馬訓練",
            "created_at": "2026-06-01T00:00:00+00:00",
            "last_observed_at": "2026-11-07T00:00:00+00:00",
            "metadata": {"automation": "tell"},
        },
        {"id": "d2", "label": "木工", "metadata": {"automation": "bogus"}},
    ],
    "knowledge_nodes": [
        {
            "id": "k1",
            "title": "配速",
            "kind": "CONCEPT",
            "lifecycle": "CONFIRMED",
            "growth_history": [{"kind": "challenged"}, {"kind": "strengthened"}],
        },
        {"id": "k2", "title": "每週一次長跑", "kind": "CLAIM", "lifecycle": "PROVISIONAL", "growth_history": []},
        {"id": "k3", "title": "已確認的主張", "kind": "CLAIM", "lifecycle": "CONFIRMED", "growth_history": []},
        {"id": "k4", "title": "只是概念", "kind": "CONCEPT", "lifecycle": "PROVISIONAL", "growth_history": []},
        {"id": "k5", "title": "凳子", "kind": "CONCEPT", "lifecycle": "CONFIRMED", "growth_history": []},
    ],
    "placements": [
        {"domain_ref": "d1", "knowledge_ref": k, "support_refs": s}
        for k, s in (("k1", ["s1", "s2"]), ("k2", ["s2"]), ("k3", ["s3"]), ("k4", []))
    ]
    + [{"domain_ref": "d2", "knowledge_ref": "k5", "support_refs": ["s9"]}],
}

DROPPED = ("months", "month", "tidy", "automation")


def _core(tmp_path, graph=GRAPH):
    context = PersonalContextStore(persist=False)
    return SimpleNamespace(
        workspace_id="ws1",
        library=SimpleNamespace(file=tmp_path / "library.jsonl"),
        world_graph=SimpleNamespace(build=lambda: graph),
        conversations=ConversationStore(persist=False),
        personal_context=context,
        domain_candidates=DomainCandidateStore(persist=False),
        domain_placements=DomainPlacementStore(persist=False),
    )


def test_districts_omit_months_month_tidy_and_automation(tmp_path):
    d = districts(_core(tmp_path))["d1"]
    for key in DROPPED:
        assert key not in d
    assert d["sources"] == 3
    assert d["since"].startswith("2026-06") and d["last_seen"].startswith("2026-11-07")
    assert d["rejectable"] is False


def test_a_concept_shown_through_its_sources_counts_for_that_region(tmp_path):
    """SAI-554: the region page lists it, so its opens count it too."""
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
    d2 = districts(_core(tmp_path, graph))["d2"]
    assert [(o["k"], o["title"]) for o in d2["opens"]] == [("red", "刨刀")]


def test_goals_are_confirmed_goals_that_share_a_concept_name_with_the_domain(tmp_path):
    core = _core(tmp_path)
    ctx = core.personal_context
    ctx.create(category="GOAL", title="把配速練到 6 分", content="", workspace_id="ws1")
    ctx.create(category="GOAL", title="學日語", content="", workspace_id="ws1")
    ctx.create(category="VALUE", title="配速不重要", content="", workspace_id="ws1")
    ctx.create(category="PROJECT", title="年底半馬訓練", content="", workspace_id="ws1")
    ctx.create(category="GOAL", title="還沒確認的配速目標", content="", origin="INFERRED", workspace_id="ws1")
    out = districts(core)
    assert out["d1"]["goals"] == ["年底半馬訓練"]
    assert out["d2"]["goals"] == []


def test_a_short_or_partial_name_does_not_claim_a_goal(tmp_path):
    graph = {
        "domains": [{"id": "d1", "label": "UI"}, {"id": "d2", "label": "目標"}, {"id": "d3", "label": "Web Design"}],
        "knowledge_nodes": [],
        "placements": [],
    }
    ctx = (core := _core(tmp_path, graph)).personal_context
    ctx.create(category="GOAL", title="build a quiet room", content="", workspace_id="ws1")
    ctx.create(category="GOAL", title="我的目標是睡飽", content="", workspace_id="ws1")
    ctx.create(category="GOAL", title="Learn web design basics", content="", workspace_id="ws1")
    out = districts(core)
    assert out["d1"]["goals"] == [] and out["d2"]["goals"] == []
    assert out["d3"]["goals"] == ["Learn web design basics"]
    ctx.create(category="GOAL", title="Polish the UI", content="", workspace_id="ws1")
    assert districts(core)["d1"]["goals"] == ["Polish the UI"]


def test_opens_list_challenged_concepts_and_unanswered_questions_only(tmp_path):
    core = _core(tmp_path)
    t = core.conversations.create_thread(workspace_id="ws1").id
    for _ in range(2):
        core.conversations.append_message(thread_id=t, role="USER", content="長距離的配速要怎麼抓", workspace_id="ws1")
        core.conversations.append_message(
            thread_id=t, role="ASSISTANT", content="a", workspace_id="ws1", metadata={"status": "ok", "citations": []}
        )
    d = districts(core)
    opens = d["d1"]["opens"]
    assert [(o["k"], o["title"]) for o in opens] == [("red", "配速"), ("ask", "長距離的配速要怎麼抓")]
    assert opens[0]["n"] == 1 and opens[1]["n"] == 2 and d["d1"]["opens_more"] == 0
    assert d["d2"]["opens"] == []


def test_opens_are_capped_and_the_rest_is_counted(tmp_path):
    nodes = [
        {
            "id": f"c{i}",
            "title": f"概念{i:02d}",
            "kind": "CONCEPT",
            "lifecycle": "PROVISIONAL",
            "growth_history": [{"kind": "challenged"}],
        }
        for i in range(9)
    ]
    graph = {
        "domains": [{"id": "d1", "label": "甲"}],
        "knowledge_nodes": nodes,
        "placements": [{"domain_ref": "d1", "knowledge_ref": n["id"], "support_refs": []} for n in nodes],
    }
    d = districts(_core(tmp_path, graph))["d1"]
    assert len(d["opens"]) == 6 and d["opens_more"] == 3


def test_an_empty_world_gives_no_districts(tmp_path):
    assert districts(_core(tmp_path, {"domains": [], "knowledge_nodes": [], "placements": []})) == {}


def test_a_stored_row_with_automation_metadata_still_loads(tmp_path):
    row = {
        "id": "dom_old",
        "label": "木工",
        "created_at": "2026-11-01T00:00:00+00:00",
        "updated_at": "2026-11-01T00:00:00+00:00",
        "workspace_id": "ws1",
        "metadata": {"automation": "do", "automation_by": "user", "automation_at": "2026-11-01T00:00:00+00:00"},
    }
    (tmp_path / "domain_candidates.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    store = DomainCandidateStore(persist=True, persist_dir=tmp_path)
    loaded = store.get("dom_old", workspace_id="ws1")
    assert loaded is not None
    assert loaded.label == "木工"
    assert loaded.metadata["automation"] == "do"


def test_http_districts_are_private_and_patch_rejects_automation(monkeypatch):
    from sai.runtime.core import SaiCore
    from tests.http_json import _call
    from tests.test_reset_context_workspace import _serve

    core = SaiCore(prefer_mock=True, development_mode=True)
    dom = core.domain_candidates.form_or_reinforce(
        workspace_id=core.workspace_id,
        label="木工",
        observation=DomainObservation(
            observation_ref="o1",
            support_kind=SupportKind.SOURCE_GROUNDED_SIGNAL,
            knowledge_ref="k1",
            independence_key="s1",
        ),
    )
    httpd, base = _serve(monkeypatch, core)
    try:
        url = f"{base}/v1/world/districts"
        assert _call("GET", url, origin="https://evil.example") == (403, {"ok": False, "error": "forbidden_origin"})
        assert _call("GET", url, origin=None)[0] == 403
        assert _call("GET", url + "?tz_offset_minutes=9999")[0] == 400
        status, body = _call("GET", url + "?tz_offset_minutes=480")
        assert status == 200
        district = body["districts"][dom.id]
        for key in DROPPED:
            assert key not in district
        patch = f"{base}/v1/world/domains/{dom.id}"
        auto_status, auto_body = _call("PATCH", patch, {"automation": "tell"})
        assert auto_status == 400
        assert auto_body["error"] == "expected {display_name: '...' | null}"
        mixed = _call("PATCH", patch, {"display_name": "木作", "automation": "tell"})
        assert mixed == (400, auto_body)
        assert core.domain_candidates.get(dom.id, workspace_id=core.workspace_id).display_name is None
        name_status, name_body = _call("PATCH", patch, {"display_name": "木作"})
        assert name_status == 200 and name_body["domain"]["display_name"] == "木作"
        assert core.domain_candidates.get(dom.id, workspace_id=core.workspace_id).display_name == "木作"
    finally:
        httpd.shutdown()


def test_districts_build_the_graph_once_with_an_unanswered_question(tmp_path):
    core = _core(tmp_path)
    t = core.conversations.create_thread(workspace_id="ws1").id
    core.conversations.append_message(thread_id=t, role="USER", content="長距離的配速要怎麼抓", workspace_id="ws1")
    core.conversations.append_message(
        thread_id=t, role="ASSISTANT", content="a", workspace_id="ws1", metadata={"status": "ok", "citations": []}
    )
    builds = []
    core.world_graph = SimpleNamespace(build=lambda: builds.append(1) or GRAPH)

    assert [o["title"] for o in districts(core)["d1"]["opens"]][-1] == "長距離的配速要怎麼抓"
    assert len(builds) == 1

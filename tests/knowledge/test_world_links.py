"""SAI-310: star-map links and unanswered-question groups come from stored data only."""

import time
from types import SimpleNamespace

from sai.runtime.conversation import ConversationStore
from sai.runtime.versions import _shape
from sai.runtime.world_links import links, unknowns


def _core(graph=None):
    return SimpleNamespace(
        workspace_id="ws1",
        conversations=ConversationStore(persist=False),
        world_graph=SimpleNamespace(build=lambda: graph or {"domains": [], "placements": [], "knowledge_nodes": []}),
    )


def _place(dom, know, at):
    return {"domain_ref": dom, "knowledge_ref": know, "created_at": at, "support_refs": []}


GRAPH = {
    "domains": [{"id": "d1"}, {"id": "d2"}, {"id": "d3"}],
    "knowledge_nodes": [{"id": "k1", "title": "Workspace 邊界"}, {"id": "k2", "title": "路由"}, {"id": "k3", "title": "alone"}],
    "placements": [
        _place("d1", "k1", "2026-01-01"), _place("d2", "k1", "2026-03-01"),
        _place("d1", "k2", "2026-05-01"), _place("d2", "k2", "2026-02-01"),
        _place("d3", "k3", "2026-01-01"),
    ],
}


def test_a_link_is_a_concept_placed_in_both_domains_and_matches_the_snapshot_count():
    (link,) = links(_core(GRAPH))
    assert (link["a"], link["b"], link["count"]) == ("d1", "d2", 2)
    assert {c["label"] for c in link["concepts"]} == {"Workspace 邊界", "路由"}
    assert link["since"] == "2026-03-01"
    assert _shape(GRAPH)[1] == [{"a": "d1", "b": "d2", "count": 2}]


def test_a_concept_shown_in_two_regions_through_its_sources_links_them():
    """SAI-554: the snapshot and the link list count a derived region the same as a placement."""
    graph = {
        **GRAPH,
        "knowledge_nodes": [
            *GRAPH["knowledge_nodes"],
            {"id": "k4", "title": "來源", "created_at": "2026-04-01", "derived_region_ids": ["d1", "d3"]},
        ],
    }
    assert links(_core(graph))[0] == {
        "a": "d1",
        "b": "d2",
        "count": 2,
        "since": "2026-03-01",
        "concepts": [{"id": "k1", "label": "Workspace 邊界"}, {"id": "k2", "label": "路由"}],
    }
    (link,) = [x for x in links(_core(graph)) if (x["a"], x["b"]) == ("d1", "d3")]
    assert link["count"] == 1 and link["since"] == "2026-04-01"
    domains, shape_links = _shape(graph)
    assert {d["id"]: d["concept_count"] for d in domains} == {"d1": 3, "d2": 2, "d3": 2}
    assert {"a": "d1", "b": "d3", "count": 1} in shape_links


def test_no_shared_concept_means_no_link():
    assert links(_core()) == []
    assert links(_core({**GRAPH, "placements": [GRAPH["placements"][0], GRAPH["placements"][4]]})) == []


def _ask(core, thread, q, **answer_md):
    core.conversations.append_message(thread_id=thread, role="USER", content=q, workspace_id="ws1")
    core.conversations.append_message(thread_id=thread, role="ASSISTANT", content="a", workspace_id="ws1",
                                      metadata={"status": "ok", "citations": [], **answer_md})


def test_a_question_asked_twice_with_no_citation_is_one_unknown_asked_2_times():
    core = _core(GRAPH)
    t = core.conversations.create_thread(workspace_id="ws1").id
    _ask(core, t, "兩個人能不能共用 Workspace 邊界？")
    _ask(core, t, "兩個人能不能共用 Workspace 邊界?")
    _ask(core, t, "這有引用", citations=[{"cite_id": "S1"}])
    _ask(core, t, "你好")
    _ask(core, t, "壞掉的問題二三四五", status="error")
    (u,) = unknowns(core)
    assert u["asked"] == 2 and u["near"] == "d1" and "共用" in u["question"]


def test_deleted_thread_questions_do_not_count():
    core = _core(GRAPH)
    t = core.conversations.create_thread(workspace_id="ws1").id
    _ask(core, t, "完全沒有的主題問題")
    core.conversations.update_thread(t, status="DELETED")
    assert unknowns(core) == []


def test_an_answer_read_from_an_attachment_is_not_an_unknown():
    core = _core(GRAPH)
    t = core.conversations.create_thread(workspace_id="ws1").id
    _ask(core, t, "這份合約的付款條件是什麼", attachment_reads=[{"id": "att1"}])
    assert unknowns(core) == []


def test_an_unknown_leaves_once_a_later_answer_cites_a_source():
    core = _core(GRAPH)
    t = core.conversations.create_thread(workspace_id="ws1").id
    _ask(core, t, "完全沒有的主題問題")
    _ask(core, t, "完全沒有的主題問題")
    assert unknowns(core)[0]["asked"] == 2
    _ask(core, t, "完全沒有的主題問題", citations=[{"cite_id": "S1"}])
    assert unknowns(core) == []


def test_equal_counts_list_the_newest_question_first():
    core = _core(GRAPH)
    t = core.conversations.create_thread(workspace_id="ws1").id
    _ask(core, t, "第一個沒有答案的問題")
    time.sleep(1.1)
    _ask(core, t, "第二個沒有答案的問題")
    assert [u["question"] for u in unknowns(core)] == ["第二個沒有答案的問題", "第一個沒有答案的問題"]

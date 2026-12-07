"""A place in the chat prompt goes to text, not to the scraps of a web page.

An HTML page is stored as many segments of a few characters under one heading.
A question that names the heading matches all of them.
"""

from __future__ import annotations

from types import SimpleNamespace

from sai.runtime.citations import build_citation_catalog
from sai.runtime.knowledge_retriever import KnowledgeRetriever

WS = "workspace.local-default"


def _retriever(*documents: list[tuple[str, str]]) -> KnowledgeRetriever:
    """Each document is its (heading, text) segments in order."""
    sources = {
        f"source.{n}": [SimpleNamespace(id=f"segment.{i:04d}", heading=heading, text=text)
                        for i, (heading, text) in enumerate(segments, 1)]
        for n, segments in enumerate(documents)
    }
    bundles = [SimpleNamespace(id=f"bundle.{sid}", sources=[SimpleNamespace(id=sid, title="文件")],
                               all_objects=list, created_at="") for sid in sources]
    return KnowledgeRetriever(SimpleNamespace(
        stats=lambda: {"persistent": False}, list_bundles=lambda scope_id: bundles,
        get_segments=lambda source_id, scope_id, bundle_id: sources[source_id]))


def _ask(retriever: KnowledgeRetriever, question: str, **limits):
    return retriever.retrieve(request_text=question, workspace_id=WS, **limits)


def test_scraps_under_a_matching_heading_share_one_place() -> None:
    scraps = ["行動清單", "勾選會存在瀏覽器裡。", "行動清單", "從定位到維持", "0 / 0", "隨身金句", "看全部", "收合"]
    body = "靠系統與流程，一人公司在工作時間以外也能賺錢。"
    items = _ask(_retriever([("開始經營你的一人公司", t) for t in scraps] + [("小而好", body)]), "一人公司怎麼開始")
    assert [i.excerpt for i in items] == ["\n".join(scraps), body]


def test_a_list_under_a_matching_heading_arrives_whole_and_names_its_segments() -> None:
    steps = ["- 專注對方", "- 不隨意打斷", "- 抓關鍵字", "- 簡要重述", "- 尊重不同觀點"]
    items = _ask(_retriever([("傾聽的五個要點", t) for t in steps]), "傾聽有哪些要點")
    assert [i.excerpt for i in items] == ["\n".join(steps)]
    entry = build_citation_catalog(items)[0]
    assert entry["object_id"] == "segment.0001"
    assert entry["segment_ids"] == [f"segment.{i:04d}" for i in range(1, 6)]


def test_long_segments_keep_their_own_places_and_ids() -> None:
    long = [f"第{n}段。" + "內容" * 150 for n in range(3)]
    items = _ask(_retriever([("定價方法", t) for t in long] + [("定價方法", "---")]), "怎麼定價", char_budget=5440)
    assert [i.excerpt for i in items] == [long[0], long[1], f"{long[2]}\n---"]
    assert [i.segment_ids for i in items] == [(), (), ("segment.0003", "segment.0004")]


def test_a_better_match_after_a_long_segment_is_not_cut_off() -> None:
    best = "咖啡店定價看成本。"
    items = _ask(_retriever([("定價方法", "長" * 3000), ("定價方法", best)]), "咖啡店怎麼定價")
    assert items[0].excerpt == best


def test_segments_that_are_not_neighbours_are_not_joined() -> None:
    items = _ask(_retriever([("甲", "一人公司靠系統。"), ("甲", "天氣很好。"), ("甲", "一人公司不求大。")]), "一人公司")
    assert [i.excerpt for i in items] == ["一人公司靠系統。", "一人公司不求大。"]


def test_a_heading_with_almost_no_text_yields_its_place() -> None:
    body = "買房前先算頭期款，再算每月貸款。"
    items = _ask(_retriever([("合資買房", "最有保障")], [("買房旅程地圖", "買房旅程地圖")], [("買房先算錢", body)]),
                 "買房要注意什麼", max_objects=1)
    assert [i.excerpt for i in items] == [body]


def test_a_short_fact_stays_first_when_its_heading_is_the_question() -> None:
    items = _ask(_retriever([("密碼管理", "每個網站用不同的密碼，並且定期更換。")], [("WiFi 密碼", "hunter2")]),
                 "WiFi 密碼是什麼", max_objects=1)
    assert [i.excerpt for i in items] == ["hunter2"]

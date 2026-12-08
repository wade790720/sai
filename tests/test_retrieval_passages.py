"""A place in the chat prompt goes to text, not to the scraps of a web page."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from sai.cognition.grounding import SourceMaterial, bounded_materials, check_support
from sai.runtime.citations import build_citation_catalog
from sai.runtime.growth_service import GrowthService
from sai.runtime.hybrid_retriever import HybridRetriever, passage
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.research_service import ResearchService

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
    assert [s["id"] for s in entry["segments"]] == [f"segment.{i:04d}" for i in range(1, 6)]
    assert [entry["snippet"][s["start"]:].splitlines()[0] for s in entry["segments"]] == steps


def test_a_heading_the_html_reader_made_up_matches_no_question() -> None:
    made_up = [("網頁互動內容 1", "白牌：工廠替別人生產。"), ("網頁互動內容 2：測驗", "燈塔的左側燈是什麼顏色？")]
    retriever = _retriever([*made_up, ("網頁互動內容 3：迷思", "燈塔只在夜裡有用。"), ("創作", "內容從讀者的問題開始。")])
    assert [i.excerpt for i in _ask(retriever, "內容創作怎麼開始")] == ["內容從讀者的問題開始。"]
    assert _ask(retriever, "怎麼做測驗") == _ask(retriever, "網頁怎麼互動") == []
    assert [i.excerpt for i in _ask(retriever, "怎麼破除迷思")] == ["燈塔只在夜裡有用。"]
    assert [passage(c) for c in retriever.candidates(WS)] == [
        "白牌：工廠替別人生產。", "燈塔的左側燈是什麼顏色？", "迷思\n燈塔只在夜裡有用。", "創作\n內容從讀者的問題開始。"]


def test_records_of_script_data_stay_apart_in_one_place() -> None:
    records = ["不要這樣說：燈塔沒開／改成：請點燈塔", "燈塔的光\n- 白光", "燈塔的霧號"]
    items = _ask(_retriever([("網頁互動內容 1", t) for t in records]), "燈塔")
    assert [i.excerpt for i in items] == ["\n\n".join(records)]
    assert [i.excerpt[s["start"]:].split("\n\n")[0] for i in items for s in i.segments] == records


def test_long_segments_keep_their_own_places_and_ids() -> None:
    long = [f"第{n}段。" + "內容" * 150 for n in range(3)]
    items = _ask(_retriever([("定價方法", t) for t in long] + [("定價方法", "---")]), "怎麼定價", char_budget=5440)
    assert [i.excerpt for i in items] == [long[0], long[1], f"{long[2]}\n---"]
    assert [[s["id"] for s in i.segments] for i in items] == [[], [], ["segment.0003", "segment.0004"]]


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


@pytest.mark.parametrize("heading, text, question", [
    ("WiFi 密碼", "hunter2", "WiFi 密碼是什麼"),
    ("辦公室密碼", "8492#", "辦公室的密碼是多少"),
    ("媽媽生日", "5 月 3 日", "媽媽的生日是哪天"),
    ("Office WiFi password", "hunter2", "What is the WiFi password?"),
    ("媽媽生日 5 月 3 日", "媽媽生日 5 月 3 日", "媽媽的生日是哪天"),
])
def test_a_short_answer_that_matches_best_stays_first(heading: str, text: str, question: str) -> None:
    notes = [[(word, f"{word}的一般說明，這一段比較長，但是沒有答案。")] for word in ("密碼", "生日", "password") * 4]
    items = _ask(_retriever(*notes, [(heading, text)]), question)
    assert items[0].excerpt == text


def test_a_cut_passage_names_only_the_segments_it_sends() -> None:
    items = _ask(_retriever([("定價方法", c * 60) for c in "甲乙丙"]), "怎麼定價", char_budget=100)
    assert "乙" in items[0].excerpt and "丙" not in items[0].excerpt
    assert [s["id"] for s in items[0].segments] == ["segment.0001", "segment.0002"]


def _growth_material(items) -> list[SourceMaterial]:
    basis = [{"source_id": i.source_id, "excerpt": i.excerpt, "segments": list(i.segments)} for i in items]
    found = GrowthService.source_material(SimpleNamespace(), basis)
    return [SourceMaterial.from_dict(m.to_dict()) for m in found]


def test_a_quote_across_two_joined_segments_supports_nothing() -> None:
    items = _ask(_retriever([("持續買進的勝率", "打敗現金 98%"), ("持續買進的勝率", "打敗五年期國庫券 83%")]), "持續買進的勝率")
    assert len(items) == 1
    materials = _growth_material(items)
    wrong, _why = check_support("打敗五年期國庫券的機率是 98%", "M1", "98% 打敗五年期國庫券", materials)
    right, _why = check_support("打敗五年期國庫券的機率是 83%", "M1", "打敗五年期國庫券 83%", materials)
    assert wrong is None and right is not None
    cut = bounded_materials(materials, budget=len("打敗現金 98%"))
    assert check_support("打敗現金的機率是 98%", "M1", "打敗現金 98%", cut)[0] is not None


def test_research_rejects_a_quote_across_two_joined_segments() -> None:
    items = _ask(_retriever([("持續買進的勝率", "打敗現金 98%"), ("持續買進的勝率", "打敗五年期國庫券 83%")]), "持續買進的勝率")
    entries = [{"claim": quote, "source": "S1", "quote": quote, "relation": "SUPPORTS"}
               for quote in ("98% 打敗五年期國庫券", "打敗五年期國庫券 83%")]
    coord = SimpleNamespace(
        run={"research_run_id": "r", "sources": [], "citations": {}, "search": {}}, enter=lambda _state: True,
        call=lambda *_args, **_kwargs: {"entries": entries}, save=lambda: None)
    service = ResearchService(SimpleNamespace(growth=None, reflex=SimpleNamespace(evidence_formal=lambda *_a, **_k: None)))
    service._research_emit = lambda *_args, **_kwargs: None
    service._research_ledger(coord, SimpleNamespace(run_id="run", citation_catalog=build_citation_catalog(items)),
                             SimpleNamespace(prompt="", system=""), [])
    assert [row["quote_found"] for row in coord.run["ledger"]] == [False, True]


def test_discovery_still_sees_each_matched_segment(tmp_path) -> None:
    lexical = _retriever([("傾聽的要點", t) for t in ("專注對方", "不要打斷", "簡要重述")], [("傾聽", "先聽再說。")])
    found = HybridRetriever(lexical, embedder=None, index_root=tmp_path, permit=lambda _n: None).retrieve(
        request_text="傾聽的要點", workspace_id=WS)
    assert sorted(found.matched_sources) == ["source.0"] * 3 + ["source.1"]
    assert sorted(i.source_id for i in found) == ["source.0", "source.1"]

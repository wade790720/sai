from __future__ import annotations

import pytest

from sai.runtime.citations import finalize_citations
from sai.runtime.core import SaiCore
from sai.runtime.knowledge_retriever import KnowledgeRetriever, Ranked, _Candidate, lead
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from tests.test_retrieval_passages import _ask, _retriever
from tests.test_sai_660_page_subject import _store

QUESTION = "這份備忘最重要的三個結論是什麼？"
MEMO = "source.memo"
# The walkthrough's shape: three paragraphs under 結論 fill one passage, and the short last one matches the
# question better, so retrieval kept it as a passage of its own and the section got two numbers.
SECTION = [
    ("前言", "這份備忘整理圖書館量尺的來龍去脈。"),
    ("結論", "量尺用一百份合成文件與四十題問答，答案事先寫好，一個指令跑完。" * 3),
    ("結論", "第一次正式基準是二十二題答對，這個數字本身不是重點。"),
    ("結論", "失敗偏向安全，捏造引用零次。弱點在跨語言、衝突題與重複題。低分常量到環境，不是品質。" * 3),
    ("結論", "編者判斷：第三點最重要，看到分數要先問量到的是產品還是環境。"),
    ("這把尺量什麼", "測試集金標標明領域與主題。"),
]


def _assembled(tmp_path):
    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        growth_enabled=False,
        knowledge=_store(tmp_path / "ws", {MEMO: ("圖書館量尺備忘", SECTION)}),
    )
    core.assembler.hybrid_retriever = None
    return core.assembler.assemble(SaiRequest(input=QUESTION), ConversationSession())


def test_one_section_retrieved_as_two_passages_gets_one_number(tmp_path) -> None:
    catalog = [e for e in _assembled(tmp_path).citation_catalog if e["title"] == "結論"]
    assert len(catalog) == 1
    entry = catalog[0]
    assert entry["snippet"] == "\n".join(text for heading, text in SECTION if heading == "結論")
    assert [s["id"] for s in entry["segments"]] == ["segment.00001", "segment.00002", "segment.00003", "segment.00004"]
    assert all(entry["snippet"][s["start"] :].startswith(SECTION[n + 1][1]) for n, s in enumerate(entry["segments"]))


def test_answer_numbers_and_source_list_match_one_to_one(tmp_path) -> None:
    assembled = _assembled(tmp_path)
    catalog = assembled.citation_catalog
    # Every 結論 paragraph is a neighbour of the next, so one heading here is one passage and one list row.
    rows = [(e["source_id"], e["title"]) for e in catalog]
    assert len(set(rows)) == len(rows)
    cites = " ".join(f"[{e['cite_id']}]" for e in catalog)
    text, citations, rejected = finalize_citations(f"答案。{cites}", catalog)
    numbers = [e["display_id"] for e in citations]
    assert text == "答案。" + " ".join(f"[{n}]" for n in numbers)
    assert numbers == [e["display_id"] for e in catalog] and len(set(numbers)) == len(numbers)
    assert rejected == []
    basis = [k["display_id"] for k in assembled.knowledge_basis]
    assert basis == numbers


BEST, SECOND, LEAST = "定價方法看成本與價值，定價要看客群。", "定價方法的價值判斷：客群願付多少。", "定價的歷史背景。"


@pytest.mark.parametrize("first, last", [(BEST, SECOND), (SECOND, BEST)], ids=["A-C-B", "C-A-B"])
def test_three_neighbours_chosen_middle_last_get_one_number(first: str, last: str) -> None:
    texts = [t + "其他說明" * 60 for t in (first, LEAST, last)]
    items = _ask(_retriever([("定價", t) for t in texts]), "定價方法看價值與客群", char_budget=5440)
    assert [i.excerpt for i in items] == ["\n".join(texts)]
    assert [s["id"] for s in items[0].segments] == ["segment.0001", "segment.0002", "segment.0003"]


def _cand(position: int, text: str) -> _Candidate:
    return _Candidate("ws", "b", f"segment.{position:04d}", "source.a", "SOURCE", "結論", text, position=position)


def test_a_matched_passage_and_a_discovery_only_neighbour_stay_apart() -> None:
    matched, page = _cand(0, "第一段" + "字" * 250), _cand(1, "第二段" + "字" * 250)
    items = KnowledgeRetriever.select([Ranked(matched, 9), Ranked(page, 0.0, semantic_only=True)], char_budget=5000)
    assert [(i.object_id, i.semantic_only) for i in items] == [("segment.0000", False), ("segment.0001", True)]


def test_a_neighbour_with_no_text_left_is_not_joined() -> None:
    whole, tail = _cand(0, "前段" * 10), _cand(1, "尾段內容" * 5)
    items = KnowledgeRetriever.select([Ranked(whole, 9), Ranked(tail, 5)], char_budget=len("結論") + 21)
    assert items[0].excerpt == whole.text and items[0].segments == ()


def test_neighbours_of_another_source_stay_whole_beside_a_long_page() -> None:
    page = _Candidate("ws", "b", "segment.0000", "source.page", "SOURCE", "頁面", "頁" * 1000, position=0)
    a, b = (
        _Candidate("ws", "b", f"segment.{n:04d}", "source.o", "SOURCE", "定價", ch * 60, position=n)
        for n, ch in enumerate("甲乙")
    )
    ranked = lead([Ranked(page, 9), Ranked(a, 5), Ranked(b, 4)], frozenset({"source.page"}), char_budget=400)
    items = KnowledgeRetriever.select(ranked, char_budget=400)
    assert [i.excerpt for i in items if i.source_id == "source.o"] == [a.text + "\n" + b.text]

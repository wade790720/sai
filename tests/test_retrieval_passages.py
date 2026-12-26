from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from sai.cognition.grounding import SourceMaterial, bounded_materials, check_support
from sai.knowledge.ingestion.models import SourceSegment
from sai.knowledge.models import KnowledgeBundle, KnowledgeScope, KnowledgeScopeKind, Source, SourceKind
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.models.embedding import Embedded, EmbeddingProvider, Reranked
from sai.runtime.citations import build_citation_catalog
from sai.runtime.growth_service import GrowthService
from sai.runtime.hybrid_retriever import HybridRetriever, passage
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.research_service import ResearchService
from sai.runtime.schema import SaiRun

WS = "workspace.local-default"


class _Store(WorkspaceKnowledgeStore):
    """MOCK store in memory: every scope holds the same bundles."""

    def __init__(self, bundles: list[KnowledgeBundle], segments: dict[str, list[SourceSegment]]) -> None:
        super().__init__(persist=False)
        self.bundles, self.segments = bundles, segments

    def list_bundles(
        self, *, scope_id: str | None = None, strict: bool = False, include_leaving: bool = False
    ) -> list[KnowledgeBundle]:
        return self.bundles

    def get_segments(self, source_id: str, *, scope_id: str, bundle_id: str | None = None) -> list[SourceSegment]:
        return self.segments[source_id]


def _retriever(
    *documents: list[tuple[str, str]], source_type: str = "MARKDOWN", versions: int = 0
) -> KnowledgeRetriever:
    """One source per document. The first `versions` of them are versions of one document."""
    sources = {
        f"source.{n}": [
            SourceSegment(
                id=f"segment.{i:04d}",
                ordinal=i,
                heading=heading,
                text=text,
                char_start=0,
                char_end=len(text),
                source_ref=f"source.{n}",
            )
            for i, (heading, text) in enumerate(segments, 1)
        ]
        for n, segments in enumerate(documents)
    }
    bundles = [
        KnowledgeBundle(
            id=f"bundle.{sid}",
            scope=KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS),
            sources=[
                Source(
                    id=sid,
                    source_kind=SourceKind.OTHER,
                    title="文件",
                    metadata={"source_type": source_type, **({"lineage": "source.0"} if 0 < n < versions else {})},
                )
            ],
            created_at="",
        )
        for n, sid in enumerate(sources)
    ]
    return KnowledgeRetriever(_Store(bundles, sources))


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


def test_long_neighbours_rank_apart_and_arrive_as_one_passage_with_their_ids() -> None:
    """SAI-665: each long segment ranks on its own; chosen together, the stretch gets one place and one number."""
    long = [f"第{n}段。" + "內容" * 150 for n in range(3)]
    items = _ask(_retriever([("定價方法", t) for t in long] + [("定價方法", "---")]), "怎麼定價", char_budget=5440)
    assert [i.excerpt for i in items] == ["\n".join([*long, "---"])]
    assert [s["id"] for s in items[0].segments] == [f"segment.{i:04d}" for i in range(1, 5)]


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


QUIZ = ["自我測驗", "點選答案，立即看解析。", "得分 0 / 10"]
TOPICS = ["燈塔保養", "咖啡", "陶藝", "露營", "釣魚"]
CARE = [("平常要做的事", "燈塔的保養從鏡片開始。")]


def _quiz_pages(*topics: str) -> list[list[tuple[str, str]]]:
    return [[(f"10 題，檢查你的{topic}觀念", label) for label in QUIZ] for topic in topics]


def _web_first(question: str, *pages: list[tuple[str, str]]) -> str:
    return _ask(_retriever(*pages, source_type="HTML"), question)[0].excerpt


@pytest.mark.parametrize("question", ["燈塔保養要檢查什麼", "燈塔保養的 10 個觀念"])
def test_page_labels_repeated_across_web_pages_come_after_text(question: str) -> None:
    items = _ask(_retriever(*_quiz_pages(*TOPICS), CARE, source_type="HTML"), question)
    assert [i.excerpt for i in items][:2] == [CARE[0][1], "\n".join(QUIZ)]


def test_page_labels_do_not_take_the_places_of_the_rerank_pool() -> None:
    ranked = _retriever(*_quiz_pages(*TOPICS), CARE, source_type="HTML").rank(
        request_text="燈塔保養要檢查什麼", workspace_id=WS
    )
    assert ranked[0].candidate.text == CARE[0][1]


class _Models(EmbeddingProvider):
    """The reranker scores a passage by the first of `scores` found in it. A passage that matches the pattern
    `near` is nearest to every question; without `near` all are equally near."""

    name, embedding_model, rerank_model, dim, host = "fake", "fake-embed", "fake-rerank", 2, "localhost"

    def __init__(self, scores: dict[str, float], near: str = "") -> None:
        self.scores, self.near = scores, near

    def embed(self, texts: list[str]) -> Embedded:
        near = [len(texts) == 1 or re.search(self.near, t) for t in texts]
        return Embedded(vectors=[[1.0, 0.0] if n else [0.6, 0.8] for n in near], tokens=0)

    def rerank(self, query: str, documents: list[str]) -> Reranked:
        scores = [(i, next((v for k, v in self.scores.items() if k in d), 0.01)) for i, d in enumerate(documents)]
        return Reranked(scores=sorted(scores, key=lambda pair: -pair[1]), tokens=0)


def _ask_hybrid(retriever: KnowledgeRetriever, question: str, models: _Models, root: Path):
    hybrid = HybridRetriever(retriever, embedder=models, index_root=root, permit=lambda _tokens: None)
    hybrid.build(WS)
    items = hybrid.retrieve(request_text=question, workspace_id=WS)
    assert items.trace["mode"] == "hybrid"
    return items


@pytest.mark.parametrize(
    "question, first, top_score", [("燈塔保養要檢查什麼", CARE[0][1], 0.6), ("燈塔保養的自我測驗", QUIZ[0], 0.9)]
)
def test_page_labels_come_after_text_in_hybrid_retrieval(
    question: str, first: str, top_score: float, tmp_path: Path
) -> None:
    models = _Models({"檢查你的燈塔保養觀念": 0.9, CARE[0][1]: 0.6})
    items = _ask_hybrid(_retriever(*_quiz_pages(*TOPICS), CARE, source_type="HTML"), question, models, tmp_path)
    assert len(items) == 2 and items[0].excerpt.startswith(first)
    assert items.trace["top_score"] == top_score


def test_page_labels_push_no_text_out_of_the_rerank_pool(tmp_path: Path) -> None:
    pages = [*_quiz_pages(*TOPICS), *([("說明", f"燈塔保養的第{n}個故事。")] for n in range(19)), CARE]
    models = _Models({CARE[0][1]: 0.9}, near="檢查你的|故事")
    items = _ask_hybrid(_retriever(*pages, source_type="HTML"), "燈塔保養要檢查什麼", models, tmp_path)
    assert [i.excerpt for i in items] == [CARE[0][1]]


MANY_TOPICS = [*TOPICS, "攝影", "書法", "木工", "園藝", "烘焙", "登山", "游泳", "編織", "天文"]
CLEAN = "每天擦亮鏡片。"


@pytest.mark.parametrize("others", [0, 30])
def test_page_labels_push_no_text_out_of_the_vector_matches(others: int, tmp_path: Path) -> None:
    """The text shares no word with the question, and 42 labels stand before it in the vector search. It is
    found at the rank it has without them, before text that matches by words only."""
    stories = [[("說明", f"燈塔保養的第{n}個故事。")] for n in range(others)]
    retriever = _retriever([("日常", CLEAN)], *stories, *_quiz_pages(*MANY_TOPICS), source_type="HTML")
    models = _Models({CLEAN: 0.9}, near=f"檢查你的|{CLEAN}")
    assert [i.excerpt for i in _ask_hybrid(retriever, "燈塔保養要檢查什麼", models, tmp_path)] == [CLEAN]


def test_page_labels_that_only_the_vector_search_finds_keep_a_free_place(tmp_path: Path) -> None:
    retriever = _retriever(*_quiz_pages(*TOPICS), CARE, source_type="HTML")
    models = _Models({"檢查你的燈塔保養觀念": 0.9}, near="檢查你的燈塔")
    assert [i.excerpt for i in _ask_hybrid(retriever, "怎麼維護海邊的塔", models, tmp_path)] == ["\n".join(QUIZ)]


def test_page_labels_outside_the_nearest_twenty_are_not_added(tmp_path: Path) -> None:
    stories = [[("說明", f"海邊的第{n}個故事。")] for n in range(20)]
    retriever = _retriever(*_quiz_pages(*TOPICS), *stories, source_type="HTML")
    items = _ask_hybrid(retriever, "怎麼維護高塔", _Models({"檢查你的": 0.9}, near="故事"), tmp_path)
    assert (list(items), items.trace["pool"]) == ([], 20)


def test_the_rerank_pool_takes_at_most_twenty_page_labels(tmp_path: Path) -> None:
    stories = [[("說明", f"燈塔保養的第{n}個故事。")] for n in range(30)]
    retriever = _retriever(*_quiz_pages(*MANY_TOPICS), *stories, source_type="HTML")
    items = _ask_hybrid(retriever, "檢查燈塔保養", _Models({}, near="檢查你的"), tmp_path)
    assert items.trace["pool"] == 40


WARNINGS = ["先拔掉插頭。", "戴上橡膠手套。", "不要用酒精。"]
PRODUCTS = [[(f"型號 X{n}00 清潔前的注意事項", text) for text in WARNINGS] for n in range(1, 6)]


@pytest.mark.parametrize("near", ["", "故事"])
@pytest.mark.parametrize("others", [0, 20, 60])
@pytest.mark.parametrize("question", ["X200 清潔前要注意什麼", "X200 清潔時可以用酒精嗎"])
def test_repeated_text_is_ranked_last_but_never_removed(question: str, others: int, near: str, tmp_path: Path) -> None:
    """Nothing else passes the relevance floor, so the section has room, whole, however many others were found."""
    stories = [[("清潔", f"清潔的第{n}個故事。")] for n in range(others)]
    retriever = _retriever(*PRODUCTS, *stories, source_type="HTML")
    found = _ask_hybrid(retriever, question, _Models({"X200 清潔前的注意事項": 0.9}, near), tmp_path)
    assert [i.excerpt for i in found] == ["\n".join(WARNINGS)]
    ranked = [r.candidate for r in retriever.rank(request_text=question, workspace_id=WS)]
    assert {c.text for c in ranked if c.title == PRODUCTS[1][0][0]} == set(WARNINGS)


def test_many_labels_found_by_words_do_not_push_out_the_nearest_one(tmp_path: Path) -> None:
    """No text matches by words, and 42 quiz labels do. The list is nearest in the vector search."""
    stories = [[("說明", f"海邊的第{n}個故事。")] for n in range(30)]
    retriever = _retriever(*PRODUCTS, *stories, *_quiz_pages(*MANY_TOPICS), source_type="HTML")
    models = _Models({"X200 清潔前的注意事項": 0.99}, near="X200")
    assert [i.excerpt for i in _ask_hybrid(retriever, "家電有哪些觀念", models, tmp_path)] == ["\n".join(WARNINGS)]


def test_labels_bring_no_more_than_twenty_texts_from_the_vector_search(tmp_path: Path) -> None:
    """The labels widen the search to all the texts. The 20 found by words must not count as near as well, or they
    push out the 20 nearest."""
    near = [[("日常", f"每天擦亮第{n}片鏡子。")] for n in range(20)]
    stories = [[("說明", f"燈塔保養的第{n}個故事。")] for n in range(20)]
    retriever = _retriever(*near, *_quiz_pages(*MANY_TOPICS), *stories, source_type="HTML")
    models = _Models({"第19片鏡子": 0.9}, near="鏡子")  # of equally near ones the last ranks first
    items = _ask_hybrid(retriever, "燈塔保養要檢查什麼", models, tmp_path)
    assert [i.excerpt for i in items] == ["每天擦亮第19片鏡子。"]


def test_a_question_that_names_one_line_gets_the_whole_list(tmp_path: Path) -> None:
    """The list is longer than one joined passage, and enough other text passes the floor to fill the prompt."""
    lines = [f"{line}{'這一步不能省略，' * 12}" for line in (*WARNINGS, "擦乾再收好。")]
    products = [[(f"型號 X{n}00 清潔前的注意事項", line) for line in lines] for n in range(1, 6)]
    stories = [(f"清潔故事 {n}", f"清潔的第{n}個故事。") for n in range(30)]
    models = _Models({"X200 清潔前的注意事項": 0.9, "故事": 0.55})
    retriever = _retriever(*products, stories, source_type="HTML")
    question = "X200 清潔時可以用酒精嗎"
    assert _ask_hybrid(retriever, question, models, tmp_path)[0].excerpt == "\n".join(lines)
    assert _ask(retriever, question)[0].excerpt == "\n".join(lines)


def test_labels_the_question_names_keep_their_rank() -> None:
    assert _web_first("燈塔保養的自我測驗", *_quiz_pages(*TOPICS), CARE) == "\n".join(QUIZ)


def test_text_on_fewer_than_five_pages_is_not_page_layout() -> None:
    assert _web_first("燈塔保養要檢查什麼", *_quiz_pages(*TOPICS[:4]), CARE) == "\n".join(QUIZ)


@pytest.mark.parametrize("section", [["擦鏡片", "換燈泡", "記時間"], [*QUIZ, "擦鏡片"], ["8492#"]])
def test_a_short_section_with_text_of_its_own_keeps_its_rank(section: list[str]) -> None:
    pages = [*_quiz_pages(*TOPICS), CARE, [("燈塔保養步驟", text) for text in section]]
    assert _web_first("燈塔保養步驟", *pages) == "\n".join(section)


def test_a_short_fact_repeated_under_many_headings_keeps_its_rank() -> None:
    pages = [[(f"{place}密碼", "芝麻開門")] for place in ("辦公室", "倉庫", "車庫", "書房", "客廳")]
    items = _ask(_retriever(*pages, [("說明", "辦公室在三樓。")], source_type="HTML"), "辦公室密碼")
    assert (items[0].title, items[0].excerpt) == ("辦公室密碼", "芝麻開門")


def test_hours_repeated_in_notes_that_are_not_web_pages_keep_their_rank() -> None:
    notes = [
        [(f"{city}店", "週一到週五"), (f"{city}店", "假日公休")] for city in ("台北", "台中", "台南", "高雄", "花蓮")
    ]
    items = _ask(_retriever(*notes, [("說明", "台北店在三樓。")]), "台北店幾點開門")
    assert items[0].excerpt == "週一到週五\n假日公休"


def test_text_repeated_under_one_heading_on_many_web_pages_is_not_page_layout() -> None:
    pages = [[("開門時間", text) for text in ("週一到週五", "假日公休")] for _ in range(5)]
    assert _web_first("開門時間", *pages, [("說明", "開門的時間看公告。")]) == "週一到週五\n假日公休"


def test_one_page_that_repeats_a_short_text_is_not_page_layout() -> None:
    week = [(f"星期{day}的燈塔班表", text) for day in "一二三四五六" for text in ("早班", "晚班")]
    assert _web_first("星期三的燈塔班表", week, [("說明", "燈塔全年開放。")]) == "早班\n晚班"


def test_versions_of_one_page_are_not_page_layout() -> None:
    days = [[(f"燈塔開放公告 12 月 {day} 日", text) for text in ("上午有人", "下午休館")] for day in range(1, 6)]
    others = [[("燈塔", f"燈塔的第{n}個故事。")] for n in range(8)]
    items = _ask(_retriever(*days, *others, source_type="HTML", versions=5), "燈塔開放公告")
    assert items[0].excerpt == "上午有人\n下午休館"


def test_the_same_numbers_on_many_web_pages_are_facts_and_not_page_layout() -> None:
    shops = [
        [(f"{city}店", text) for text in ("週一到週五", "9:00–18:00")]
        for city in ("台北", "台中", "台南", "高雄", "花蓮")
    ]
    others = [[("說明", f"台北店的第{n}個故事。")] for n in range(5)]
    items = _ask(_retriever(*shops, *others, source_type="HTML"), "台北店幾點開門")
    assert items[0].excerpt == "週一到週五\n9:00–18:00"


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
    found = GrowthService(workspace_id=WS).source_material(basis)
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


def test_research_rejects_a_quote_across_two_joined_segments(monkeypatch) -> None:
    items = _ask(_retriever([("持續買進的勝率", "打敗現金 98%"), ("持續買進的勝率", "打敗五年期國庫券 83%")]), "持續買進的勝率")
    entries = [{"claim": quote, "source": "S1", "quote": quote, "relation": "SUPPORTS"}
               for quote in ("98% 打敗五年期國庫券", "打敗五年期國庫券 83%")]
    coord = SimpleNamespace(
        run={"research_run_id": "r", "sources": [], "citations": {}, "search": {}}, enter=lambda _state: True,
        call=lambda *_args, **_kwargs: {"entries": entries}, save=lambda: None)
    service = ResearchService(SimpleNamespace(growth=None, reflex=SimpleNamespace(evidence_formal=lambda *_a, **_k: None)))
    monkeypatch.setattr(service, "_research_emit", lambda *_args, **_kwargs: None)
    service._research_ledger(
        coord,
        SaiRun(run_id="run", citation_catalog=build_citation_catalog(items)),
        SimpleNamespace(prompt="", system=""),
        [],
    )
    assert [row["quote_found"] for row in coord.run["ledger"]] == [False, True]

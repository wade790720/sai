from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml

from sai.knowledge.models import KnowledgeBundle, KnowledgeScope, KnowledgeScopeKind, Source, SourceKind
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.core import SaiCore
from sai.runtime.hybrid_retriever import HybridRetriever
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID as WS
from sai.runtime.schema import SaiRequest, SelectedContext
from sai.runtime.session import ConversationSession
from tests.test_retrieval_hybrid_001 import MockEmbedding

QUESTION = "這份備忘最重要的三個結論是什麼？"
MEMO = "source.memo"
BENCH = "source.bench"
SOURCES = {
    MEMO: ("策略備忘：從賣記憶到賣判斷力", ["客戶付錢買的是判斷，不是記憶。定價跟著判斷走。"]),
    BENCH: ("圖書館真模型基準", ["這份備忘記下基準最重要的三個結論：召回、排序、延遲。"]),
}
TEA = {"source.tea": ("烏龍茶沖泡筆記", ["烏龍茶 水溫 九十五度，第一泡 四十秒，回沖 每次 加十秒。"])}
TEA_QUESTION = "烏龍茶 水溫 幾度？"
REGION = {f"source.r{i:02d}": (f"區域來源{i}", [f"區域{i} 第{j}段 內容 普通。" for j in range(3)]) for i in range(30)}


def _store(root: Path, sources: dict[str, tuple[str, list[str]]]) -> WorkspaceKnowledgeStore:
    """One bundle; each source may hold many passages, each a text or a (heading, text) pair."""
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)
    bundle = KnowledgeBundle(
        id="bundle.p",
        scope=scope,
        created_at="2026-09-25T00:00:00+00:00",
        sources=[Source(id=s, source_kind=SourceKind.ARTICLE, title=t) for s, (t, _) in sources.items()],
    )
    d = root / WS
    d.mkdir(parents=True, exist_ok=True)
    (d / "bundle.p.yaml").write_text(
        yaml.safe_dump(bundle.model_dump(mode="json"), allow_unicode=True), encoding="utf-8"
    )
    rows = [(sid, t if isinstance(t, tuple) else (None, t)) for sid, (_t, texts) in sources.items() for t in texts]
    with (d / "bundle.p.segments.jsonl").open("w", encoding="utf-8") as f:
        for n, (sid, (heading, text)) in enumerate(rows):
            f.write(
                json.dumps(
                    {
                        "id": f"segment.{n:05d}",
                        "ordinal": n,
                        "text": text,
                        "heading": heading,
                        "char_start": 0,
                        "char_end": len(text),
                        "source_ref": sid,
                        "content_hash": hashlib.sha256(text.encode()).hexdigest(),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    return WorkspaceKnowledgeStore(persist_dir=root)


def _core(tmp_path: Path, sources=SOURCES) -> SaiCore:
    core = SaiCore(
        prefer_mock=True, development_mode=True, growth_enabled=False, knowledge=_store(tmp_path / "ws", sources)
    )
    assert core.assembler.hybrid_retriever is not None
    core.assembler.hybrid_retriever.index_root = tmp_path / "vector_index"
    return core


def _page(kind: str, ids: list, label: str = "頁面") -> SelectedContext:
    """What a page's composer sends: a source page names its own source in `source_ids` too."""
    return SelectedContext(type=kind, id=ids[0] if kind == "source" else "x", label=label, metadata={"source_ids": ids})


def _used(core: SaiCore, question: str, selected: SelectedContext | None) -> list[str]:
    assembled = core.assembler.assemble(SaiRequest(input=question, selected_context=selected), ConversationSession())
    return [k["source_id"] for k in assembled.knowledge_used]


def test_a_question_from_a_source_page_is_answered_from_that_source(tmp_path) -> None:
    core = _core(tmp_path)
    assert _used(core, QUESTION, None)[0] == BENCH
    assert _used(core, QUESTION, _page("source", [MEMO], SOURCES[MEMO][0]))[0] == MEMO


def test_a_pointing_question_on_a_source_page_gets_the_page_first(tmp_path) -> None:
    """The walkthrough: the page shares no word with the question and another source matches it better."""
    page = {"source.page": ("從賣記憶到賣判斷力", ["客戶付錢買的是判斷，不是記憶。", "定價跟著判斷走。"])}
    core = _core(tmp_path, {**page, BENCH: SOURCES[BENCH]})
    assert _used(core, QUESTION, None) == [BENCH]
    assembled = _assembled(core, QUESTION, _page("source", ["source.page"]))
    assert [k["excerpt"] for k in assembled.knowledge_basis[:2]] == page["source.page"][1]
    assert [k["source_id"] for k in assembled.knowledge_used] == ["source.page", "source.page", BENCH]


def test_a_region_or_concept_page_leads_with_its_sources(tmp_path) -> None:
    core = _core(tmp_path)
    for kind in ("region", "concept"):
        assert _used(core, QUESTION, _page(kind, [MEMO, 7]))[0] == MEMO
    assert (
        _used(core, QUESTION, SelectedContext(type="region", id="x", label="策略", metadata={"source_ids": "no"}))[0]
        == BENCH
    )


def test_ask_this_source_retrieves_as_it_did_before(tmp_path) -> None:
    """問這份 sends the source without `source_ids`; its retrieval is unchanged."""
    core = _core(tmp_path)
    ask = SelectedContext(type="source", id=MEMO, label=SOURCES[MEMO][0], summary="")
    assert _used(core, QUESTION, ask) == _used(core, QUESTION, None)


def test_an_off_page_question_still_finds_the_source_that_answers_it(tmp_path) -> None:
    page = {"source.page": ("策略備忘", [f"第{i}段：客戶付錢買的是判斷，不是記憶。" for i in range(10)])}
    core = _core(tmp_path, {**page, **TEA})
    assert _used(core, TEA_QUESTION, None) == ["source.tea"]
    used = _used(core, TEA_QUESTION, _page("source", ["source.page"]))
    assert used[0] == "source.page"
    assert used[-1] == "source.tea"


def test_a_region_adds_no_unmatched_passages(tmp_path) -> None:
    core = _core(tmp_path, {**REGION, **TEA})
    assert _used(core, TEA_QUESTION, _page("region", list(REGION))) == ["source.tea"]
    for kind in ("region", "concept"):
        assert _used(core, TEA_QUESTION, _page(kind, ["source.r00"])) == ["source.tea"]


def test_a_region_leads_with_its_matching_source_only(tmp_path) -> None:
    region = {
        **REGION,
        "source.r25": ("區域來源25", ["區域25 第0段 內容 普通。", "預算 三百萬 元。", "區域25 第2段。"]),
    }
    core = _core(tmp_path, {**region, **TEA})
    question = "第25號 預算 多少？"
    used = _used(core, question, _page("region", list(region)))
    assert set(used) == {"source.r25"}
    assert used == _used(core, question, None)


def test_a_page_subject_leaves_room_for_other_sources(tmp_path) -> None:
    page = {"source.page": ("烏龍茶 筆記一", [f"烏龍茶 水溫 第{i}次 紀錄。" for i in range(10)])}
    core = _core(tmp_path, {**page, **TEA})
    used = _used(core, TEA_QUESTION, _page("source", ["source.page"]))
    assert used[0] == "source.page"
    assert "source.tea" in used


def _assembled(core: SaiCore, question: str, selected: SelectedContext | None):
    return core.assembler.assemble(SaiRequest(input=question, selected_context=selected), ConversationSession())


def _with_hybrid(core: SaiCore, tmp_path: Path) -> HybridRetriever:
    """Gives the mock core a granted hybrid retriever on the mock embedder of test_retrieval_hybrid_001."""
    assert core.assembler.knowledge_retriever is not None
    hybrid = HybridRetriever(
        core.assembler.knowledge_retriever,
        embedder=MockEmbedding(),
        index_root=tmp_path / "vector_index",
        permit=lambda tokens: None,
    )
    core.assembler.hybrid_retriever = hybrid
    return hybrid


class StubRewriter:
    """ADR-071 rewriter without a model: the terms that find the tea note."""

    def __init__(self) -> None:
        self.calls = 0

    def rewrite(self, question: str) -> list[str]:
        self.calls += 1
        return ["九十五度"]


def test_a_long_opening_passage_does_not_push_out_the_answer(tmp_path) -> None:
    page = {
        "source.page": ("策略備忘", ["客戶付錢買的是判斷，不是記憶。" * 120] + [f"第{i}段：定價" for i in range(5)])
    }
    core = _core(tmp_path, {**page, **TEA})
    assembled = _assembled(core, TEA_QUESTION, _page("source", ["source.page"]))
    assert [k["source_id"] for k in assembled.knowledge_used] == ["source.page", "source.tea"]
    assert assembled.retrieval["chars_used"] == assembled.retrieval["char_budget"]


def _chars(basis: list[dict], source_id: str) -> int:
    return sum(len(k["title"]) + len(k["excerpt"]) for k in basis if k["source_id"] == source_id)


def test_the_page_takes_the_budget_the_other_sources_leave(tmp_path) -> None:
    """The walkthrough at real paragraph sizes: the page gets no less of itself than with no subject."""
    memo = (SOURCES[MEMO][0], ["客戶付錢買的是判斷，不是記憶。" * 20, "定價跟著判斷走。" * 75, "第三段結論。" * 50])
    bench = (SOURCES[BENCH][0], [SOURCES[BENCH][1][0] * 10])
    core = _core(tmp_path, {MEMO: memo, BENCH: bench})
    plain = _assembled(core, QUESTION, None)
    led = _assembled(core, QUESTION, _page("source", [MEMO]))
    assert led.knowledge_used[0]["source_id"] == MEMO
    assert led.knowledge_used[-1]["source_id"] == BENCH
    assert _chars(led.knowledge_basis, BENCH) == _chars(plain.knowledge_basis, BENCH)
    assert _chars(led.knowledge_basis, MEMO) >= _chars(plain.knowledge_basis, MEMO)
    assert led.retrieval["chars_used"] == led.retrieval["char_budget"]


def test_the_page_adds_no_item_without_text(tmp_path) -> None:
    """A spaced opening cut at a word leaves fewer characters than the next passage's title."""
    page = {"source.page": ("午睡長度與下午精神的觀察筆記", ["午睡最好不要超過 20 分鐘。" * 120, "下午三點前睡。"])}
    core = _core(tmp_path, {**page, **TEA})
    assembled = _assembled(core, TEA_QUESTION, _page("source", ["source.page"]))
    assert [k["title"] for k in assembled.knowledge_basis if not k["excerpt"]] == []
    assert [k["source_id"] for k in assembled.knowledge_used] == ["source.page", "source.tea"]


def test_page_passages_that_did_not_match_are_discovery_only(tmp_path) -> None:
    """ADR-071 C3: a passage there only because of the page grounds no claim; a matching one still does."""
    page = {"source.page": ("策略備忘", ["客戶付錢買的是判斷，不是記憶。", "烏龍茶 水溫 八十五度。"])}
    core = _core(tmp_path, {**page, **TEA})
    basis = _assembled(core, TEA_QUESTION, _page("source", ["source.page"])).knowledge_basis
    flags = {k["excerpt"]: k["discovery_only"] for k in basis if k["source_id"] == "source.page"}
    assert flags == {"烏龍茶 水溫 八十五度。": False, "客戶付錢買的是判斷，不是記憶。": True}
    grounded = {m.text for m in core.growth.source_material(basis)}
    assert "客戶付錢買的是判斷，不是記憶。" not in grounded
    assert "烏龍茶 水溫 八十五度。" in grounded


def test_long_subject_passages_leave_the_others_what_they_need(tmp_path) -> None:
    region = {f"source.r{i}": (f"區域{i}", [f"水溫幾度紀錄第{i}篇。" + "其他內容。" * 200]) for i in range(6)}
    core = _core(tmp_path, {**region, **TEA})
    assembled = _assembled(core, TEA_QUESTION, _page("region", list(region)))
    used = [k["source_id"] for k in assembled.knowledge_used]
    assert used[0] in region
    assert "source.tea" in used
    tea = next(k for k in assembled.knowledge_basis if k["source_id"] == "source.tea")
    assert tea["excerpt"] == TEA["source.tea"][1][0]
    assert assembled.retrieval["chars_used"] == assembled.retrieval["char_budget"]


def test_a_cross_script_question_from_a_source_page_is_still_rewritten(tmp_path) -> None:
    page = {"source.page": ("策略備忘", ["客戶付錢買的是判斷。", "定價跟著判斷走。"])}
    tea = {"source.tea": ("烏龍茶沖泡筆記", ["烏龍茶的水溫是九十五度。"])}
    core = _core(tmp_path, {**page, **tea})
    core.assembler.hybrid_retriever = None
    rewriter = StubRewriter()
    core.assembler.query_rewriter = rewriter
    assert _used(core, "oolong water temperature?", _page("source", ["source.page"])) == [
        "source.page",
        "source.page",
        "source.tea",
    ]
    assert rewriter.calls == 1


def test_the_page_passages_do_not_stop_the_rewrite(tmp_path) -> None:
    page = {"source.page": ("策略備忘", ["客戶付錢買的是判斷。", "定價跟著判斷走。"])}
    core = _core(tmp_path, page)
    core.assembler.hybrid_retriever = None
    rewriter = StubRewriter()
    core.assembler.query_rewriter = rewriter
    assembled = _assembled(core, "what is this about?", _page("source", ["source.page"]))
    assert rewriter.calls == 1
    assert [k["excerpt"] for k in assembled.knowledge_basis] == ["客戶付錢買的是判斷。", "定價跟著判斷走。"]


def test_a_page_subject_reorders_hybrid_results(tmp_path) -> None:
    sources = {
        "source.pile": ("Kestrel hot composting", ["Members turn the compost pile every 3 days."]),
        "source.compost": ("Garden notes", ["Our compost stays warm in winter."]),
        "source.nap": ("午睡長度", ["午睡最好不要超過 20 分鐘。"]),
    }
    hybrid = _with_hybrid(_core(tmp_path, sources), tmp_path)
    plain = hybrid.retrieve(request_text="熱堆肥多久翻一次？", workspace_id=WS)
    led = hybrid.retrieve(
        request_text="熱堆肥多久翻一次？", workspace_id=WS, lead_sources=frozenset({plain[-1].source_id})
    )
    assert led.trace["mode"] == plain.trace["mode"] == "hybrid"
    assert len(plain) == 2
    assert [i.source_id for i in led] == [i.source_id for i in reversed(plain)]


def test_a_source_page_that_matches_nothing_gives_its_opening_passage_in_hybrid(tmp_path) -> None:
    sources = {
        "source.compost": ("Kestrel hot composting", ["Members turn the pile every 3 days."]),
        "source.nap": ("午睡長度", ["午睡最好不要超過 20 分鐘。"]),
    }
    core = _core(tmp_path, sources)
    _with_hybrid(core, tmp_path)
    assembled = _assembled(core, "跑鞋怎麼挑？", _page("source", ["source.nap"]))
    assert assembled.retrieval["mode"] == "hybrid"
    assert [k["source_id"] for k in assembled.knowledge_used] == ["source.nap"]
    assert _used(core, "跑鞋怎麼挑？", None) == []


def test_the_opening_passage_is_text_not_a_bare_heading(tmp_path) -> None:
    core = _core(
        tmp_path, {"source.page": ("策略備忘", [("策略備忘", "策略備忘"), ("策略備忘", "客戶付錢買的是判斷。")])}
    )
    assembled = _assembled(core, "這份在講什麼？", _page("source", ["source.page"]))
    assert [k["excerpt"] for k in assembled.knowledge_basis] == ["客戶付錢買的是判斷。"]


def test_the_thread_keeps_what_the_question_was_about(tmp_path) -> None:
    core = _core(tmp_path)
    _response, thread = core.chat(SaiRequest(input=QUESTION, selected_context=_page("source", [MEMO], "策略備忘")))
    detail = core.get_thread(thread["id"])
    assert detail is not None
    user = next(m for m in detail["messages"] if m["role"] == "USER")
    assert user["metadata"]["about"] == {"type": "source", "id": MEMO, "label": "策略備忘"}

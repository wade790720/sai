"""Where a citation says it points: the source's own chapter, heading or page, never a name Sai made up at import."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from sai.connectors.web.script_data import record_places
from sai.runtime.candidate_recall import RecalledCandidate, format_candidates
from sai.runtime.citations import format_knowledge_for_prompt
from sai.runtime.core import SaiCore
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from tests.test_sai_660_page_subject import WS, _store

pytestmark = pytest.mark.quick

BOOK, PDF, NOTE = "source.book", "source.pdf", "source.note"


def _catalog(tmp_path, sources, question, pages=None):
    root = tmp_path / "ws"
    _store(root, sources)
    path = root / WS / "bundle.p.segments.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    text = "\n".join(json.dumps({**r, "page": (pages or {}).get(r["id"])}, ensure_ascii=False) for r in rows)
    path.write_text(text + "\n", encoding="utf-8")
    from sai.knowledge.workspace_store import WorkspaceKnowledgeStore

    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        growth_enabled=False,
        knowledge=WorkspaceKnowledgeStore(persist_dir=root),
    )
    core.assembler.hybrid_retriever = None
    return core.assembler.assemble(SaiRequest(input=question), ConversationSession()).citation_catalog


@pytest.mark.parametrize(
    "heading, text, title",
    [
        ("網頁互動內容 5", "2部／第 2 部開篇：燈塔的光／p.129\n燈塔的光要穩定。", "第 2 部開篇：燈塔的光，p.129"),
        ("網頁互動內容 2", "燈塔的光／4／p.99–128\n燈塔的光要穩定。", "p.99–128"),
        ("網頁互動內容 1", "燈塔的光要穩定。", "燈塔精華"),
        ("網頁互動內容 3：迷思", "燈塔的光要穩定。", "迷思"),
        ("燈塔的保養", "燈塔的光要穩定。／p.5", "燈塔的保養"),
    ],
)
def test_an_html_book_summary_is_cited_by_its_own_chapter_or_page_else_by_title(tmp_path, heading, text, title):
    [entry] = _catalog(tmp_path, {BOOK: ("燈塔精華", [(heading, text)])}, "燈塔的光要穩定嗎")
    assert (entry["title"], entry.get("document"), entry.get("page")) == (title, "燈塔精華", None)
    assert "網頁互動內容" not in format_knowledge_for_prompt([entry])
    assert "燈塔精華" in format_knowledge_for_prompt([entry])


def test_a_pdf_is_cited_by_page_and_markdown_by_heading(tmp_path):
    sources = {PDF: ("燈塔手冊", ["燈塔的光要穩定。"]), NOTE: ("燈塔筆記", [("先講結論", "燈塔的光要很亮。")])}
    found = _catalog(tmp_path, sources, "燈塔的光", pages={"segment.00000": 7})
    assert {(e.get("document"), e["title"], e.get("page")) for e in found} == {
        ("燈塔手冊", "燈塔手冊", 7),
        ("燈塔筆記", "先講結論", None),
    }


def test_records_of_two_places_in_one_passage_name_only_what_they_share():
    assert record_places(["第 2 章／p.5\n甲", "第 2 章／p.9\n乙"]) == ["第 2 章"]
    assert record_places(["第 2 章／p.5", "沒有寫出處的一段"]) == []
    assert record_places(["Chapter 3: Light／pp. 12-14", "PART 4／9"]) == []
    assert record_places(["Chapter 3: Light／pp. 12-14"]) == ["Chapter 3: Light", "pp. 12-14"]
    assert record_places(["燈塔的光／頁 23–33"]) == ["頁 23–33"]
    assert record_places(["頁 23 的燈塔要亮。"]) == []
    assert record_places(["第一章說過，燈塔要亮。這是一整句話。"]) == []


def test_the_model_is_told_to_keep_sais_own_candidates_out_of_tables_named_after_sources():
    item = RecalledCandidate("c", "CONCEPT", "CANDIDATE", "定位", "先選客群。", 1.0, grounding="UNVERIFIED")
    block = format_candidates([item])
    assert "never a row or an item in a table or list of books, notes or sources" in block
    assert "尚未確認出處" in block and "這是我的建議" in block


def test_an_item_without_a_known_source_still_has_a_title():
    from sai.runtime.citations import build_citation_catalog

    item = SimpleNamespace(source_id=None, type="CONCEPT", title="定位", excerpt="先選客群。")
    assert build_citation_catalog([item])[0]["title"] == "定位"


@pytest.mark.parametrize(
    "record, places",
    [
        ("燈塔的光\n- 要穩定\n第 6 章", ["第 6 章"]),
        ("燈塔的光\n第 3 章（燈塔 1-2）", ["第 3 章（燈塔 1-2）"]),
        ("燈塔的光\n光要先穩定，再求亮。／p.12", ["p.12"]),
        ("燈塔的光\n- 要穩定／第 7 章\n- 要夠亮／第 7 章", ["第 7 章"]),
        ("第 2 章／甲\n第 3 章", ["第 2 章"]),
        # One item's place, or two different places, says nothing about the whole record.
        ("燈塔的光\n- 要穩定\n- 要夠亮／p.11", []),
        ("燈塔的光\n- 要穩定／第 6 章\n- 要夠亮／第 2 章", []),
        ("燈塔的光\n第 1 章\n第 2 章", []),
        # A line that points at another place says nothing about where this record comes from.
        ("燈塔的光\n光要穩定。\n參考／第 5 章", []),
        ("燈塔的光\n光要穩定。\n延伸閱讀：港口／p.30", []),
        ("燈塔的光\n- 要穩定\n- 參考／第 5 章", []),
        ("The light\nSee also: harbours／p.30", []),
        ("燈塔的光\n參考：港口／第 5 章\n第 6 章", ["第 6 章"]),
        ("燈塔的光\n見習船員／第 5 章", ["第 5 章"]),
        ("燈塔的光\n參考價格／第 5 章", ["第 5 章"]),
        ("燈塔的光\n* 參考／第 5 章", []),
        ("燈塔的光\n（參考／第 5 章）", []),
        ("燈塔的光\n請參考／第 5 章", []),
        ("燈塔的光\n※ 參見／第 5 章", []),
        ("燈塔的光\n延伸閱讀／第 5 章", []),
        ("The light\nFurther reading: harbours／p.30", []),
        ("燈塔的光\n參考〈港口的燈〉／第 5 章", []),
        ("燈塔的光\n參考（港口的燈）／第 5 章", []),
        ("燈塔的光\n參考(港口的燈)／第 5 章", []),
        ("燈塔的光\n1.參考：港口／第 5 章", []),
        ("燈塔的光\n（二）參考〈港口的燈〉／第 5 章", []),
        ("燈塔的光\n1.參考價格／第 5 章", ["第 5 章"]),
        *(
            (f"燈塔的光\n{line}／第 5 章", [])
            for line in (
                "①參考：港口",
                "1.1 參考：港口",
                "1參考：港口",
                "註：參考〈港口〉",
                "參考[港口]",
                "參考〔港口〕",
                "參考＜港口＞",
            )
        ),
        *(
            (f"燈塔的光\n{title}／第 5 章", ["第 5 章"])
            for title in (
                "見〈桃花源記〉",
                "1.見（看見）的力量",
                "見（ㄐㄧㄢˋ）字的用法",
                "See (and be seen)",
                "References (annotated)",
                "1984 See (film)",
                "2 參考(書)",
                "1. 參見習俗",
            )
        ),
        # Titles that only begin with the words of a cross reference.
        ("參照組設計／第 3 章", ["第 3 章"]),
        ("參照點偏誤／第 3 章", ["第 3 章"]),
        ("延伸閱讀的力量／第 2 章", ["第 2 章"]),
        ("Further Reading Skills／Chapter 4", ["Chapter 4"]),
        ("「參考價格」的用法／第 5 章", ["第 5 章"]),
        # The passage was cut here, so the chapter's name may be cut as well.
        ("燈塔的光\n第 6 章 燈塔的[truncated]", []),
    ],
)
def test_a_place_below_the_first_line_is_found_when_it_holds_for_the_whole_record(record, places):
    assert record_places([record]) == places


def test_a_renamed_source_has_its_new_name_in_the_prompt_and_in_the_citation(tmp_path):
    root = tmp_path / "ws"
    _store(
        root,
        {NOTE: ("燈塔筆記", ["燈塔的光要穩定。", ("先講結論", "燈塔的光要很亮。"), ("燈塔筆記", "燈塔的光很遠。")])},
    )
    from sai.knowledge.workspace_store import WorkspaceKnowledgeStore

    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        growth_enabled=False,
        knowledge=WorkspaceKnowledgeStore(persist_dir=root),
    )
    core.assembler.hybrid_retriever = None
    assert core.library.rename(NOTE, "港口守則")
    found = core.assembler.assemble(SaiRequest(input="燈塔的光"), ConversationSession())
    assert {e["document"] for e in found.citation_catalog} == {"港口守則"}
    assert {e["title"] for e in found.citation_catalog} == {"港口守則", "先講結論"}
    assert "燈塔筆記" not in found.prompt and "港口守則 › 先講結論" in found.prompt


@pytest.mark.parametrize(
    "kind, provider",
    [("OTHER", None), ("ARTICLE", None), ("VIDEO", None), ("WEBSITE", "Web"), ("YOUTUBE", "YouTube"), (None, None)],
)
def test_the_name_of_a_source_kind_is_not_a_provider(kind, provider):
    from sai.runtime.citations import build_citation_catalog

    item = SimpleNamespace(source_id=NOTE, type="SOURCE", title="定位", excerpt="先選客群。")
    assert build_citation_catalog([item], kind_by_source={NOTE: kind})[0]["provider"] == provider


def test_two_bundles_with_one_source_id_each_cite_their_own_page(tmp_path):
    """Two imports with one run id give two bundles the same source and segment ids, as in SAI-774 F08."""
    from sai.knowledge.ingestion import IngestionRequest, run_ingestion
    from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
    from sai.knowledge.workspace_store import WorkspaceKnowledgeStore, promote_bundle

    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)
    root = tmp_path / "ws"
    pages = {}
    for name, text, page in (("alpha", "燈塔的光要穩定。", 3), ("beta", "燈塔的光要很亮。", 8)):
        (tmp_path / f"{name}.txt").write_text(text, encoding="utf-8")
        staging = tmp_path / f"staging_{name}"
        run_ingestion(
            IngestionRequest(
                source_path=str(tmp_path / f"{name}.txt"), requested_destination_scope=scope, run_id="run-shared"
            ),
            staging_root=staging,
        )
        run_dir = (staging / "run-shared").rename(staging / f"run-{name}")
        bundle = promote_bundle(run_dir, destination_scope=scope, workspace_root=root)
        path = root / WS / f"{bundle.id}.segments.jsonl"
        rows = [{**json.loads(line), "page": page} for line in path.read_text(encoding="utf-8").splitlines()]
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        pages[text] = page
    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        growth_enabled=False,
        knowledge=WorkspaceKnowledgeStore(persist_dir=root),
    )
    core.assembler.hybrid_retriever = None
    found = core.assembler.assemble(SaiRequest(input="燈塔的光"), ConversationSession()).citation_catalog
    assert len({e["source_id"] for e in found}) == 1 and len({e["bundle_id"] for e in found}) == 2
    assert {e["snippet"]: e["page"] for e in found} == pages

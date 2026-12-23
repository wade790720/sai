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

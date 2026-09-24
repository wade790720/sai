"""RUNTIME-CHAT-001 — Source Citation Presentation.

Provenance stays structured. Citations are presentation.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from sai.runtime.citations import (
    build_citation_catalog,
    contains_internal_syntax,
    finalize_citations,
    format_knowledge_for_prompt,
    strip_internal_syntax,
)
from sai.runtime.context import ContextAssembler, GROUNDING_WITH_SOURCES
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession


@dataclass
class _Item:
    scope_id: str = "workspace.local-default"
    bundle_id: str = "b1"
    object_id: str = "seg.0"
    source_id: str = "source.mvp"
    type: str = "SOURCE"
    title: str = "Sai MVP Working Agreement"
    excerpt: str = "functional cognitive continuity over visual polish"
    score: float = 1.0


@dataclass
class _Item2:
    scope_id: str = "workspace.local-default"
    bundle_id: str = "b1"
    object_id: str = "seg.1"
    source_id: str = "source.lucky"
    type: str = "SOURCE"
    title: str = "幸運的習慣"
    excerpt: str = "成功路徑優先於功能數量"
    score: float = 1.0


def test_prompt_uses_stable_s_ids_not_source_pipe() -> None:
    catalog = build_citation_catalog([_Item(), _Item2()])
    block = format_knowledge_for_prompt(catalog)
    assert "[S1]" in block and "[S2]" in block
    assert "[SOURCE |" not in block
    assert "Sai MVP Working Agreement" in block
    assert "幸運的習慣" in block


def test_grounding_contract_forbids_source_pipe_prose() -> None:
    text = GROUNDING_WITH_SOURCES.lower()
    assert "citation" in text or "[s1]" in text
    assert "type-pipe" in text or "invent citation" in text or "do not invent" in text
    assert "inference" in text


def test_raw_source_pipe_stripped_from_answer() -> None:
    catalog = build_citation_catalog([_Item()])
    raw = (
        "根據 [SOURCE | Sai MVP Working Agreement] 中的原則，"
        "認知流程的連續性應優先於視覺 polish。[S1]"
    )
    text, citations, rejected = finalize_citations(raw, catalog)
    assert not contains_internal_syntax(text)
    assert "[SOURCE |" not in text
    assert "依據：" not in text or "SOURCE" not in text
    assert "[1]" in text
    assert len(citations) == 1
    assert citations[0]["title"] == "Sai MVP Working Agreement"
    assert rejected == []


def test_citation_marker_follows_claim_and_resolves() -> None:
    catalog = build_citation_catalog([_Item(), _Item2()])
    raw = (
        "功能是否值得保留，應看它是否強化使用者真正的成功路徑。[S2]\n\n"
        "視覺 polish 應讓位給認知流程的連續性。[S1]"
    )
    text, citations, _ = finalize_citations(raw, catalog)
    assert text.index("[2]") < text.index("[1]") or "[2]" in text
    by_id = {c["id"]: c for c in citations}
    assert by_id["2"]["title"] == "幸運的習慣"
    assert by_id["1"]["title"] == "Sai MVP Working Agreement"
    assert "functional cognitive continuity" in by_id["1"]["snippet"]


def test_multiple_citations_on_one_claim() -> None:
    catalog = build_citation_catalog([_Item(), _Item2()])
    text, citations, _ = finalize_citations(
        "這種成長方式同時依賴傳播性與社群擴散。[S1][S2]", catalog
    )
    assert "[1][2]" in text or ("[1]" in text and "[2]" in text)
    assert len(citations) == 2


def test_fabricated_citation_id_rejected() -> None:
    catalog = build_citation_catalog([_Item()])
    text, citations, rejected = finalize_citations(
        "一個沒有根據的宣稱。[S9]", catalog
    )
    assert "[9]" not in text
    assert "[S9]" not in text
    assert citations == []
    assert any("S9" in r for r in rejected)


def test_preview_fields_include_title_and_snippet() -> None:
    catalog = build_citation_catalog(
        [_Item()],
        uri_by_source={"source.mvp": "https://www.notion.so/page"},
        kind_by_source={"source.mvp": "notion"},
    )
    assert catalog[0]["title"] == "Sai MVP Working Agreement"
    assert "functional cognitive continuity" in catalog[0]["snippet"]
    assert catalog[0]["url"] == "https://www.notion.so/page"
    assert catalog[0]["provider"] == "Notion"


def test_youtube_url_not_invented_timestamp() -> None:
    catalog = build_citation_catalog(
        [_Item()],
        uri_by_source={"source.mvp": "https://www.youtube.com/watch?v=abc123"},
        kind_by_source={"source.mvp": "youtube"},
    )
    url = catalog[0]["url"]
    assert url == "https://www.youtube.com/watch?v=abc123"
    assert "t=" not in url


def test_candidate_block_is_not_s_catalog() -> None:
    """Candidate Knowledge must not masquerade as external [S#] citations."""
    from sai.runtime.candidate_recall import format_candidates, RecalledCandidate

    block = format_candidates(
        [
            RecalledCandidate(
                id="cand_1",
                kind="CONCEPT",
                status="CANDIDATE",
                title="價值閉環",
                excerpt="…",
                score=1.0,
            )
        ]
    )
    # Item lines keep kind/status labels — they are not [S#] source citations.
    item_lines = [ln for ln in block.splitlines() if ln.startswith("[CONCEPT")]
    assert item_lines
    assert all("[S" not in ln for ln in item_lines)
    assert "not a source" in block.lower() or "NOT a source" in block


def test_missing_catalog_still_renders_clean_answer() -> None:
    text, citations, _ = finalize_citations(
        "依據：[SOURCE | 幸運的習慣] 這只是回憶。", []
    )
    assert "[SOURCE |" not in text
    assert citations == []
    assert "這只是回憶" in text


def test_strip_malformed_leaks() -> None:
    dirty = "開頭 [SOURCE | 殘缺\nsource_ref::foo 結尾"
    cleaned = strip_internal_syntax(dirty)
    assert "SOURCE |" not in cleaned
    assert "source_ref::" not in cleaned


def test_assembler_prompt_bilingual_titles(tmp_path=None) -> None:
    """Prompt catalog carries zh-TW and en titles without SOURCE pipe."""
    catalog = build_citation_catalog([_Item(), _Item2()])
    block = format_knowledge_for_prompt(catalog)
    assert "幸運的習慣" in block
    assert "Working Agreement" in block
    assert contains_internal_syntax(block) is False


def test_context_assembler_emits_catalog_not_source_pipe() -> None:
    assembler = ContextAssembler()
    assembled = assembler.assemble(
        SaiRequest(input="hello"), ConversationSession()
    )
    assert assembled.citation_catalog == []
    assert "[SOURCE |" not in assembled.prompt


# Live leak (003B smoke): the model shortened the Candidate block's
# "[CONCEPT | status=… | title]" into a bare "[CONCEPT]" citation.
@pytest.mark.parametrize("dirty,clean", [
    ("尚未經你確認）[CONCEPT]。若你需要", "尚未經你確認）。若你需要"),
    ("步驟 [PATTERN]。", "步驟。"),
    ("[status=CANDIDATE] 這是提案", "這是提案"),
    ("見 [CONCEPT | status=CANDIDATE | 風險等級] 的說明", "見 的說明"),
    ("關聯 [RELATION, 雲端] 成立 [S1]", "關聯 成立 [S1]"),
    ("我的 [GOAL] 是跑馬拉松", "我的 [GOAL] 是跑馬拉松"),       # a person's word, not Sai's vocabulary
    ("[Concept] 是概念", "[Concept] 是概念"),                   # not upper case
    ("陣列 a[CASE] 與 b[SOURCE]", "陣列 a[CASE] 與 b[SOURCE]"),  # code indexing
    ("預算 486 萬元 [3]。", "預算 486 萬元 [3]。"),
])
def test_bare_internal_labels_are_stripped(dirty: str, clean: str) -> None:
    assert strip_internal_syntax(dirty) == clean


def test_bare_label_never_reaches_the_answer() -> None:
    text, cites, rejected = finalize_citations("風險屬中高等級 [CONCEPT]。預算 486 萬元 [S1]。",
                                               [{"cite_id": "S1", "display_id": "1", "source_type": "SOURCE"}])
    assert text == "風險屬中高等級。預算 486 萬元 [1]。" and len(cites) == 1

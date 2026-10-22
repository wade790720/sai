"""LIVING-004R.2 retrieval (SAI-MVP-A-KNOWLEDGE-CLOSEOUT-001 Task A).

sai.runtime.knowledge_retriever:
- a CJK function word ("我們的", "是什麼") is not a topic match;
- a human Source alias of the same Workspace takes part in scoring, but only
  when the question contains every content token of the alias, in any order
  (one shared bigram is not enough);
- an unmarked Source gains nothing; aliases never reach excerpts or citations.

Synthetic data only, in the per-test SAI_ROOT sandbox (tests/conftest.py).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import pytest

from sai.knowledge.source_alias import HUMAN_SUPPLIED, SourceAliasStore
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore, default_workspace_root
from sai.runtime.citations import build_citation_catalog
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from tests.test_living_004r1 import CONCEPTS, EVAL, SOURCES, WS, build_workspace

OTHER = "workspace.other"

#: Two zh Sources whose only overlap with the probes below is a function word.
ZH_SOURCES = {
    **SOURCES,
    "source.trip": ("我們的旅行計畫", "我們的旅行從台北出發，第二天到花蓮。"),
    "source.quiz": ("園藝問答", "什麼時候澆水最好？早上。"),
}


def _retriever(tmp_path: Path, *, aliases: Optional[SourceAliasStore] = None, sources=ZH_SOURCES):
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", sources=sources))
    return KnowledgeRetriever(store, aliases=aliases or SourceAliasStore(persist=False))


def _aliases(*rows: tuple[str, str], ws: str = WS) -> SourceAliasStore:
    store = SourceAliasStore(persist=False)
    for source_id, alias in rows:
        store.add(workspace_id=ws, source_id=source_id, alias=alias, actor="owner", supplied_by=HUMAN_SUPPLIED)
    return store


def _keys(retriever: KnowledgeRetriever, query: str, ws: str = WS) -> set[str]:
    return {i.object_id if i.type == "CONCEPT" else i.source_id
            for i in retriever.retrieve(request_text=query, workspace_id=ws)}



# ================================================================== Task A


@pytest.mark.parametrize("query", ["我們的預算是多少", "是什麼？", "你們的預算有沒有"])
def test_a1_cjk_function_words_are_not_a_topic_match(tmp_path: Path, query: str) -> None:
    """Old: 我們/們的 (or 什麼 as half of a two-bigram question) recalled an unrelated Source."""
    assert _keys(_retriever(tmp_path), query) == set()


@pytest.mark.parametrize("query,expected", EVAL)
def test_a2_living_004r1_evaluation_set_still_holds(tmp_path: Path, query: str, expected: set) -> None:
    assert _keys(_retriever(tmp_path, sources=SOURCES), query) == expected


@pytest.mark.parametrize("query,expected", [
    ("旅行計畫", {"source.trip"}),                     # a real zh content word still matches
    ("什麼時候澆水", {"source.quiz"}),                 # function word dropped, 澆水 still matches
    ("Kubernetes 怎麼滾動更新", {"source.k8s"}),       # English term + zh function word
])
def test_a3_meaningful_terms_still_match(tmp_path: Path, query: str, expected: set) -> None:
    assert _keys(_retriever(tmp_path), query) == expected


def test_a4_zh_query_finds_english_source_through_a_human_alias(tmp_path: Path) -> None:
    """Old: [] — the alias store was not read by retrieval."""
    r = _retriever(tmp_path, aliases=_aliases(("source.heron", "蒼鷺調查")))
    # The Concept matched before (its own alias 蒼鷺田野調查); the Source is new.
    assert _keys(r, "蒼鷺調查的重點是什麼") == {"source.heron", "concept.heron_field_research"}
    assert _keys(_retriever(tmp_path / "x"), "蒼鷺調查的重點是什麼") == {"concept.heron_field_research"}


def test_a5_en_query_finds_zh_source_through_a_human_alias(tmp_path: Path) -> None:
    r = _retriever(tmp_path, aliases=_aliases(("source.cash", "cash flow ledger")))
    # concept.cash_flow matches on its own name ("Cash Flow"); the Source needs the alias.
    assert _keys(r, "show me the cash flow ledger") == {"source.cash", "concept.cash_flow"}
    assert _keys(_retriever(tmp_path / "x"), "show me the cash flow ledger") == {"concept.cash_flow"}


def test_a6_unmarked_source_gains_no_cross_language_match(tmp_path: Path) -> None:
    """Honest limit: without an alias, a zh question still misses the English k8s Source."""
    r = _retriever(tmp_path, aliases=_aliases(("source.heron", "蒼鷺調查")))
    assert _keys(r, "滾動更新怎麼做") == set()


@pytest.mark.parametrize("query", ["我想調查一下市場", "調查", "蒼鷺"])
def test_a7_one_shared_bigram_of_an_alias_is_not_a_match(tmp_path: Path, query: str) -> None:
    r = _retriever(tmp_path, aliases=_aliases(("source.heron", "蒼鷺調查")))
    assert "source.heron" not in _keys(r, query)


def test_a8_alias_of_only_function_words_matches_nothing(tmp_path: Path) -> None:
    r = _retriever(tmp_path, aliases=_aliases(("source.heron", "我們的")))
    assert "source.heron" not in _keys(r, "我們的東西在哪")


def test_a9_alias_in_another_workspace_is_invisible(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    build_workspace(root, sources=ZH_SOURCES)
    build_workspace(root, scope_id=OTHER, concepts=CONCEPTS, sources=ZH_SOURCES)
    aliases = _aliases(("source.heron", "蒼鷺調查"), ws=OTHER)
    r = KnowledgeRetriever(WorkspaceKnowledgeStore(persist_dir=root), aliases=aliases)
    assert "source.heron" not in _keys(r, "蒼鷺調查", ws=WS)
    assert _keys(r, "蒼鷺調查", ws=OTHER) == {"source.heron", "concept.heron_field_research"}
    assert all(i.scope_id == OTHER for i in r.retrieve(request_text="蒼鷺調查", workspace_id=OTHER))


def test_a10_removed_alias_no_longer_matches(tmp_path: Path) -> None:
    aliases = _aliases(("source.heron", "蒼鷺調查"))
    [row] = aliases.list_for_source(workspace_id=WS, source_id="source.heron")
    aliases.remove(workspace_id=WS, alias_id=row.alias_id, actor="owner", supplied_by=HUMAN_SUPPLIED)
    assert _keys(_retriever(tmp_path, aliases=aliases), "蒼鷺調查") == {"concept.heron_field_research"}


def test_a11_alias_is_never_excerpt_title_or_citation(tmp_path: Path) -> None:
    r = _retriever(tmp_path, aliases=_aliases(("source.heron", "蒼鷺調查")))
    items = r.retrieve(request_text="蒼鷺調查", workspace_id=WS)
    [item] = [i for i in items if i.type == "SOURCE"]
    assert item.excerpt == SOURCES["source.heron"][1] and item.title == SOURCES["source.heron"][0]
    catalog = build_citation_catalog(items, kind_by_source={"source.heron": "ARTICLE"})
    assert "蒼鷺調查" not in json.dumps(catalog, ensure_ascii=False)


def _sandbox_alias(alias: str = "蒼鷺調查") -> None:
    """A human alias in the sandbox SAI_ROOT's default alias file."""
    SourceAliasStore().add(workspace_id=WS, source_id="source.heron", alias=alias,
                           actor="owner", supplied_by=HUMAN_SUPPLIED)


def test_a12_default_retriever_reads_aliases_of_the_default_knowledge_root() -> None:
    """core.py / server.py build KnowledgeRetriever(store); a persistent store at the
    default root reads the alias file of the same SAI_ROOT."""
    _sandbox_alias()
    build_workspace(default_workspace_root())
    assert "source.heron" in _keys(KnowledgeRetriever(WorkspaceKnowledgeStore()), "蒼鷺調查")


def test_a12b_in_memory_or_custom_root_knowledge_reads_no_alias_file(tmp_path: Path) -> None:
    """F1: the alias store follows the knowledge store's persist/root — an in-memory
    store (SaiCore's default persist_knowledge=False) or another root never reads
    the SAI_ROOT alias file."""
    _sandbox_alias()
    custom = KnowledgeRetriever(WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws")))
    memory = KnowledgeRetriever(WorkspaceKnowledgeStore(persist=False))
    for r in (custom, memory):
        assert r.aliases.stats()["persistent"] is False and r.aliases.stats()["rows"] == 0
    assert "source.heron" not in _keys(custom, "蒼鷺調查")


def test_a12c_saicore_default_knowledge_uses_an_in_memory_alias_store() -> None:
    from sai.runtime.core import SaiCore

    _sandbox_alias()
    core = SaiCore(prefer_mock=True)
    assert core.knowledge.stats()["persistent"] is False
    assert core.assembler.knowledge_retriever.aliases.stats()["persistent"] is False


# ------------------------------------------------------------------ F4 Source scope


def _multi_segment_heron(tmp_path: Path, *, headings: bool = False) -> WorkspaceKnowledgeStore:
    """source.heron gets two more segments that share nothing with the question."""
    root = build_workspace(tmp_path / "ws", sources=ZH_SOURCES)
    seg_file = root / WS / "bundle.eval.segments.jsonl"
    extra = ["Parking is free on weekends.", "The cafe closes at five."]
    with seg_file.open("a", encoding="utf-8") as f:
        for i, text in enumerate(extra, start=100):
            heading = text.split()[0] if headings else None
            f.write(json.dumps({"id": f"segment.{i:04d}", "ordinal": i, "text": text, "heading": heading,
                                "char_start": 0, "char_end": len(text), "source_ref": "source.heron",
                                "content_hash": "0" * 64}) + "\n")
    return WorkspaceKnowledgeStore(persist_dir=root)


def test_a13_alias_hit_marks_the_source_not_each_segment_as_support(tmp_path: Path) -> None:
    """F4 boundary: an alias hit makes the Source a candidate. Every segment keeps its
    own text and the same authority/verification it has without the alias; the
    segment that shares the question's terms ranks first."""
    store = _multi_segment_heron(tmp_path)
    no_alias = KnowledgeRetriever(store, aliases=SourceAliasStore(persist=False))
    # Same scope as an existing title match: "heron" names the Source, so all 3 segments come back.
    title = [i for i in no_alias.retrieve(request_text="heron", workspace_id=WS) if i.type == "SOURCE"]
    assert len(title) == 3
    q = "蒼鷺調查 colonies"
    plain = [i for i in no_alias.retrieve(request_text=q, workspace_id=WS) if i.type == "SOURCE"]
    hit = KnowledgeRetriever(store, aliases=_aliases(("source.heron", "蒼鷺調查"))).retrieve(
        request_text=q, workspace_id=WS)
    heron = [i for i in hit if i.type == "SOURCE" and i.source_id == "source.heron"]
    assert plain == []
    assert len(heron) == 3 and heron[0].excerpt == SOURCES["source.heron"][1]
    assert all(heron[0].score > i.score for i in heron[1:])
    texts = {g.id: g.text for g in store.get_segments("source.heron", scope_id=WS, bundle_id="bundle.eval")}
    assert all(i.excerpt == texts[i.object_id] for i in heron)
    kinds = {"source.heron": "ARTICLE"}
    trust = ("authority", "verification_state", "independence_key", "source_label")
    base = {k: build_citation_catalog(title, kind_by_source=kinds)[0][k] for k in trust}
    for entry in build_citation_catalog(heron, kind_by_source=kinds):
        assert {k: entry[k] for k in trust} == base  # relevance never raises authority


def test_a14_the_prompt_says_relevance_is_not_support(tmp_path: Path) -> None:
    from sai.runtime.citations import format_knowledge_for_prompt

    store = _multi_segment_heron(tmp_path)
    hit = KnowledgeRetriever(store, aliases=_aliases(("source.heron", "蒼鷺調查"))).retrieve(
        request_text="蒼鷺調查", workspace_id=WS)
    block = format_knowledge_for_prompt(build_citation_catalog(hit, kind_by_source={"source.heron": "ARTICLE"}))
    assert "retrieval relevance is not authority or verification" in block
    assert "When a specific claim is directly supported by an item" in block
    assert "蒼鷺調查" not in block


# ------------------------------------------------------------------ OQ-034 single-term contract

#: Content words that must survive the function-token filter, plus one title made of function words.
WORD_SOURCES = {
    **ZH_SOURCES,
    "source.budget": ("家庭預算", "每月預算三萬元，房租佔一半。"),
    "source.song": ("他們", "一首關於朋友的歌。"),
}


@pytest.mark.parametrize("query,expected", [
    ("旅行", {"source.trip"}), ("花蓮", {"source.trip"}), ("澆水", {"source.quiz"}),
    ("早上", {"source.quiz"}), ("預算", {"source.budget"}), ("朋友", {"source.song"}),
    ("預算是多少", {"source.budget"}),     # 1 of 3 content tokens after filtering, but it names the Source
    ("什麼時候澆水", {"source.quiz"}),
])
def test_a15_meaningful_single_zh_words_still_match(tmp_path: Path, query: str, expected: set) -> None:
    assert _keys(_retriever(tmp_path, sources=WORD_SOURCES), query) == expected


@pytest.mark.parametrize("query", ["他們", "他們是誰", "可以", "什麼"])
def test_a16_a_query_of_only_function_tokens_matches_nothing(tmp_path: Path, query: str) -> None:
    """Known, accepted recall loss (OQ-034): a title made only of function tokens
    (他們) is not found by those tokens alone; it is still found by a content word."""
    r = _retriever(tmp_path, sources=WORD_SOURCES)
    assert _keys(r, query) == set()
    assert _keys(r, "朋友的歌") == {"source.song"}


def test_a17_alias_scope_is_wider_than_title_scope_for_headed_segments(tmp_path: Path) -> None:
    """Characterization of current behaviour, OQ-034 item (3) — a Chief decision, not a contract.
    A headed segment is scored against its heading, so a Source-title term does not reach it;
    an alias hit does, and when the alias is the only shared term the scores tie. Authority is
    still unchanged (a13), so this is relevance breadth, not stronger evidence."""
    store = _multi_segment_heron(tmp_path, headings=True)
    no_alias = KnowledgeRetriever(store, aliases=SourceAliasStore(persist=False))
    title = [i.object_id for i in no_alias.retrieve(request_text="heron", workspace_id=WS)
             if i.type == "SOURCE" and i.source_id == "source.heron"]
    assert title == ["segment.0006"]
    hit = [i for i in KnowledgeRetriever(store, aliases=_aliases(("source.heron", "蒼鷺調查"))).retrieve(
        request_text="蒼鷺調查", workspace_id=WS) if i.type == "SOURCE" and i.source_id == "source.heron"]
    assert len(hit) == 3 and len({i.score for i in hit}) == 1

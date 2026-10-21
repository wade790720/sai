"""LIVING-004R.2 retrieval (SAI-MVP-A-KNOWLEDGE-CLOSEOUT-001 Task A).

sai.runtime.knowledge_retriever:
- a CJK function word ("我們的", "是什麼") is not a topic match;
- a human Source alias of the same Workspace takes part in scoring, but only
  when the whole alias is in the question (one shared bigram is not enough);
- an unmarked Source gains nothing; aliases never reach excerpts or citations.

Synthetic data only, in the per-test SAI_ROOT sandbox (tests/conftest.py).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import pytest

from sai.knowledge.source_alias import HUMAN_SUPPLIED, SourceAliasStore
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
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


def test_a12_default_retriever_reads_the_sandbox_alias_store(tmp_path: Path) -> None:
    """core.py / server.py build KnowledgeRetriever(store) — the default alias store is the live one."""
    SourceAliasStore().add(workspace_id=WS, source_id="source.heron", alias="蒼鷺調查",
                           actor="owner", supplied_by=HUMAN_SUPPLIED)
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws"))
    assert "source.heron" in _keys(KnowledgeRetriever(store), "蒼鷺調查")

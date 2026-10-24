"""Retrieval evaluation baseline (RUNTIME-ANSWER-THEN-RELATE-001, architect decision 2).

tests/eval_retrieval_baseline.json holds 31 queries and the sha256 of a dump
of what retrieval and context assembly return for them. A change to scoring,
ranking, excerpts, the knowledge basis or the citation catalog changes the
hash. Change the baseline only on purpose, and say why in the commit.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from sai.knowledge.source_alias import HUMAN_SUPPLIED, SourceAliasStore
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.context import ContextAssembler
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from tests.test_living_004r1 import SOURCES, WS, build_workspace
from tests.test_living_004r2_retrieval import ZH_SOURCES

BASELINE = Path(__file__).with_name("eval_retrieval_baseline.json")
#: The RetrievedKnowledgeItem fields that existed at the base commit (`strong` came later).
FIELDS = ["scope_id", "bundle_id", "object_id", "source_id", "type", "title", "excerpt", "score", "alias_only"]


def _rows(tmp_path: Path, name: str, sources: dict, queries: list[str], aliases: SourceAliasStore) -> list[dict]:
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / name, sources=sources))
    retriever = KnowledgeRetriever(store, aliases=aliases)
    assembler = ContextAssembler(knowledge_retriever=retriever, workspace_id=WS)
    rows = []
    for q in queries:
        items = [{f: getattr(i, f) for f in FIELDS} for i in retriever.retrieve(request_text=q, workspace_id=WS)]
        a = assembler.assemble(SaiRequest(input=q), ConversationSession())
        rows.append({"set": name, "query": q, "items": items, "knowledge_basis": a.knowledge_basis,
                     "citation_catalog": a.citation_catalog})
    return rows


def dump(tmp_path: Path) -> str:
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    aliases = SourceAliasStore(persist=False)
    for source_id, alias in base["r2_aliases"]:
        aliases.add(workspace_id=WS, source_id=source_id, alias=alias, actor="owner", supplied_by=HUMAN_SUPPLIED)
    rows = _rows(tmp_path, "r1", SOURCES, base["r1"], SourceAliasStore(persist=False))
    rows += _rows(tmp_path, "r2", ZH_SOURCES, base["r2"], aliases)
    return json.dumps(rows, ensure_ascii=False, sort_keys=True, indent=1)


def test_retrieval_evaluation_matches_the_committed_baseline(tmp_path: Path) -> None:
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert len(base["r1"]) + len(base["r2"]) == base["query_count"] == 31
    assert hashlib.sha256(dump(tmp_path).encode()).hexdigest() == base["sha256"]

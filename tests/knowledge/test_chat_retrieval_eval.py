"""The lexical part of the chat retrieval measuring stick (scripts/library_retrieval_eval.py) on a fixed batch.

Lexical only: no model, no retrieval server. The counts are today's; a retrieval change that
moves a support document out of the chat prompt, or further down it, fails here. A change that
improves them passes; raise the floor in the same PR so the gain is kept.
"""

from __future__ import annotations

from pathlib import Path

from scripts.library_benchmark import equivalents, load
from scripts.library_retrieval_eval import build_library, groups_for, measure, summarize
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.context import ContextAssembler
from sai.runtime.knowledge_retriever import DEFAULT_CHAR_BUDGET, KnowledgeRetriever
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID as WS

#: One or more from each group, and the lexical misses that are near the edge (Q09, Q11 not first, Q26 at pool rank 15).
BATCH = ["Q01", "Q03", "Q04", "Q05", "Q08", "Q09", "Q11", "Q13", "Q14", "Q22", "Q26"]


def test_lexical_chat_retrieval_keeps_its_hits(tmp_path: Path) -> None:
    corpus, questions = load()
    source_of = build_library(tmp_path, corpus)
    assert len(source_of) == 98  # 100 documents, the two scans unreadable
    lexical = KnowledgeRetriever(WorkspaceKnowledgeStore(persist_dir=tmp_path / "workspace"))
    batch = [q for q in questions if q["id"] in BATCH]
    rows = measure(ContextAssembler(knowledge_retriever=lexical, workspace_id=WS), lexical, batch,
                   eq=equivalents(corpus), doc_of={s: d for d, s in source_of.items()},
                   char_budget=DEFAULT_CHAR_BUDGET, setting="lexical")
    got = summarize(rows, groups_for(corpus, batch))["all"]
    assert got["n"] == 11
    assert got["recall@1"] >= 8, rows
    assert got["recall@5"] >= 10, rows
    assert got["recall@8"] >= 10, rows
    assert got["mrr"] >= 0.80, rows  # 0.803 today: Q09 at 2, Q11 at 3; either one lower fails
    assert got["quote"] >= 10, rows

"""The retriever keeps each passage's scoring tokens between questions. Every change to what
is retrievable must still reach the next rank(): a load, a merge, a withdrawal and an alias."""

from __future__ import annotations

from pathlib import Path

from sai.knowledge.source_alias import HUMAN_SUPPLIED, SourceAliasStore
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime import knowledge_retriever
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from tests.test_living_004r1 import CONCEPTS, SOURCES, WS, build_workspace


def _sources(retriever: KnowledgeRetriever, question: str) -> set[str | None]:
    return {r.candidate.source_id for r in retriever.rank(request_text=question, workspace_id=WS)}


def _objects(retriever: KnowledgeRetriever, question: str) -> set[str]:
    return {r.candidate.object_id for r in retriever.rank(request_text=question, workspace_id=WS)}


def test_a_repeat_question_does_not_tokenize_the_library_again(tmp_path: Path, monkeypatch) -> None:
    retriever = KnowledgeRetriever(WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws")))
    first = retriever.rank(request_text="Kubernetes rolling updates", workspace_id=WS)

    tokenized: list[str] = []
    real = knowledge_retriever._retrieval_tokens

    def counting(text: str) -> set[str]:
        tokenized.append(text)
        return real(text)

    monkeypatch.setattr(knowledge_retriever, "_retrieval_tokens", counting)
    again = retriever.rank(request_text="Kubernetes rolling updates", workspace_id=WS)

    assert tokenized == ["Kubernetes rolling updates"]
    assert [(r.candidate.object_id, r.score) for r in again] == [(r.candidate.object_id, r.score) for r in first]
    assert first


def test_a_source_activated_after_a_question_is_found_by_the_next_one(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    store = WorkspaceKnowledgeStore(
        persist_dir=build_workspace(root, sources={"source.k8s": SOURCES["source.k8s"]}, concepts=[])
    )
    retriever = KnowledgeRetriever(store)
    assert _sources(retriever, "PostgreSQL indexes") == set()

    build_workspace(root, concepts=[])
    store.reload()

    assert _sources(retriever, "PostgreSQL indexes") == {"source.pg"}


def test_a_merge_is_seen_by_the_next_question(tmp_path: Path) -> None:
    concepts = [*CONCEPTS, ("concept.liquidity", "Liquidity", ["週轉金"], "Cash on hand.", "source.cash")]
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", concepts=concepts))
    retriever = KnowledgeRetriever(store)
    assert "concept.cash_flow" not in _objects(retriever, "週轉金")

    store.merge_concepts(scope_id=WS, keep="concept.cash_flow", drop=["concept.liquidity"])

    assert "concept.cash_flow" in _objects(retriever, "週轉金")


def test_a_withdrawal_and_its_undo_are_seen_by_the_next_question(tmp_path: Path) -> None:
    retriever = KnowledgeRetriever(WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws")))
    gone: set[str] = set()
    retriever.withdrawn = lambda _workspace_id: gone
    assert _objects(retriever, "現金流是什麼") == {"segment.0005", "concept.cash_flow"}

    gone.add("source.cash")
    assert _objects(retriever, "現金流是什麼") == set()
    assert "source.cash" not in {c.source_id for c in retriever.candidates(WS)}

    gone.clear()
    assert _objects(retriever, "現金流是什麼") == {"segment.0005", "concept.cash_flow"}


def test_an_alias_added_after_a_question_is_seen_by_the_next_one(tmp_path: Path) -> None:
    aliases = SourceAliasStore(persist=False)
    retriever = KnowledgeRetriever(
        WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws")), aliases=aliases
    )
    assert _sources(retriever, "Bluebook") == set()

    aliases.add(workspace_id=WS, source_id="source.garden", alias="Bluebook", actor="user", supplied_by=HUMAN_SUPPLIED)

    [found] = retriever.rank(request_text="Bluebook", workspace_id=WS)
    assert found.candidate.source_id == "source.garden" and found.alias_only and found.score == 2.0

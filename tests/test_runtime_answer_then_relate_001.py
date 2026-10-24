"""RUNTIME-ANSWER-THEN-RELATE-001 — answer the essence first, then relate.

Synthetic data only, in the per-test SAI_ROOT sandbox (tests/conftest.py).
"""

from __future__ import annotations

from pathlib import Path

from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.context import GROUNDING_NO_SOURCES, GROUNDING_WORLD, RELEVANCE_PERSONAL, ContextAssembler
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from tests.test_living_004r1 import SOURCES, WS, build_workspace


def _assembler(tmp_path: Path, **kw) -> ContextAssembler:
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", sources=SOURCES))
    return ContextAssembler(knowledge_retriever=KnowledgeRetriever(store), workspace_id=WS, **kw)


# ------------------------------------------------------------------ commit 1: prompt


def test_c1_grounding_world_says_no_data_and_keeps_the_no_source_limits() -> None:
    assert "這一題沒有提供任何使用者資料或來源" in GROUNDING_WORLD
    assert "不要引用" in GROUNDING_WORLD and "不要假裝查過" in GROUNDING_WORLD
    assert GROUNDING_NO_SOURCES in GROUNDING_WORLD


def test_c1_relevance_line_sits_just_above_the_question_when_data_was_recalled(tmp_path: Path) -> None:
    a = _assembler(tmp_path).assemble(SaiRequest(input="Kubernetes"), ConversationSession())
    assert a.knowledge_basis
    blocks = a.prompt.split("\n\n")
    assert blocks[-2] == RELEVANCE_PERSONAL and blocks[-1] == "USER: Kubernetes"


def test_c1_no_relevance_line_without_recalled_data(tmp_path: Path) -> None:
    a = _assembler(tmp_path).assemble(SaiRequest(input="what should I do about the weather"), ConversationSession())
    assert not a.knowledge_basis and RELEVANCE_PERSONAL not in a.prompt


# ------------------------------------------------------------------ commit 2: strong hit


def _strong(tmp_path: Path, query: str) -> dict[str, bool]:
    r = KnowledgeRetriever(WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "s", sources=SOURCES)))
    return {(i.object_id if i.type == "CONCEPT" else i.source_id): i.strong
            for i in r.retrieve(request_text=query, workspace_id=WS)}


def test_c2_title_hit_is_strong(tmp_path: Path) -> None:
    assert _strong(tmp_path, "Kubernetes") == {"source.k8s": True}


def test_c2_two_content_words_are_strong(tmp_path: Path) -> None:
    assert _strong(tmp_path, "rolling updates") == {"source.k8s": True}


def test_c2_single_term_coverage_alone_is_relevant_but_not_strong(tmp_path: Path) -> None:
    # 'readiness' is the whole question and appears only in the body text.
    assert _strong(tmp_path, "readiness") == {"source.k8s": False}


def test_c2_concept_alias_is_a_name_hit(tmp_path: Path) -> None:
    assert _strong(tmp_path, "蒼鷺田野調查應該從哪裡開始？") == {"concept.heron_field_research": True}

"""One assembly path for every turn (RETRIEVAL-HYBRID-001, ADR-110), and the
Librarian's catalogue (RUNTIME-ANSWER-THEN-RELATE-001).

Every question looks in the Library and in Personal Context; relevance decides
what enters the prompt. Synthetic data only, in the per-test SAI_ROOT sandbox.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.context import GROUNDING_OWN_KNOWLEDGE, RELEVANCE_LINE, ContextAssembler
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from tests.test_living_004r1 import SOURCES, WS, build_workspace

pytestmark = pytest.mark.quick

SENTINEL = "pcsentinel"


def _assembler(tmp_path: Path, *, items: tuple = (), **kw) -> ContextAssembler:
    pc = PersonalContextStore(persist=False)
    for category, title, content in items:
        pc.create(category=category, title=title, content=content, workspace_id=WS)
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", sources=SOURCES))
    return ContextAssembler(knowledge_retriever=KnowledgeRetriever(store), personal_context=pc, workspace_id=WS, **kw)


GOAL = ("GOAL", "Kubernetes rollout", f"{SENTINEL} 私人目標")
LANGUAGE = ("LANGUAGE", "語言", "用繁體中文回答")


def _assemble(tmp_path: Path, question: str, **kw):
    return _assembler(tmp_path, **kw).assemble(SaiRequest(input=question), ConversationSession())


# ------------------------------------------------------------------ what a turn receives


@pytest.mark.parametrize("question", ["how do I scale Kubernetes", "Kubernetes 怎麼滾動更新", "Kubernetes"])
def test_a_question_gets_the_library_and_personal_context_whether_or_not_it_says_i(tmp_path: Path, question: str) -> None:
    a = _assemble(tmp_path, question, items=(GOAL,))
    assert a.knowledge_basis and SENTINEL in a.prompt
    assert GROUNDING_OWN_KNOWLEDGE not in a.system


def test_the_relevance_line_sits_just_above_the_question_when_data_was_recalled(tmp_path: Path) -> None:
    q = "Kubernetes 怎麼滾動更新"
    blocks = _assemble(tmp_path, q).prompt.split("\n\n")
    assert blocks[-2] == RELEVANCE_LINE and blocks[-1] == f"USER: {q}"


@pytest.mark.parametrize("question", ["what should I do about the weather", "今天天氣如何？"])
def test_when_nothing_relevant_is_found_the_prompt_has_no_user_data_and_says_so(tmp_path: Path, question: str) -> None:
    a = _assemble(tmp_path, question, items=(GOAL,))
    assert not a.knowledge_basis and not a.personal_context_ids
    assert SENTINEL not in a.prompt and RELEVANCE_LINE not in a.prompt
    assert GROUNDING_OWN_KNOWLEDGE in a.system and "以下是你自己的知識" in a.system


def test_the_language_preference_alone_is_not_recalled_data(tmp_path: Path) -> None:
    a = _assemble(tmp_path, "今天天氣如何？", items=(LANGUAGE,))
    assert "用繁體中文回答" in a.prompt and RELEVANCE_LINE not in a.prompt
    assert GROUNDING_OWN_KNOWLEDGE in a.system


def test_a_selected_context_is_not_an_own_knowledge_turn(tmp_path: Path) -> None:
    from sai.runtime.schema import SelectedContext

    request = SaiRequest(input="這段在說什麼", selected_context=SelectedContext(type="note", id="n1", label="筆記"))
    a = _assembler(tmp_path).assemble(request, ConversationSession())
    assert GROUNDING_OWN_KNOWLEDGE not in a.system


# ------------------------------------------------------------------ the Librarian's catalogue


def test_the_second_layer_flag_changes_only_the_catalogue(tmp_path: Path) -> None:
    q = "how do I scale Kubernetes"
    on = _assemble(tmp_path / "on", q, items=(GOAL,), answer_then_relate=True)
    off = _assemble(tmp_path / "off", q, items=(GOAL,))
    # Each assemble draws its own fence nonce; aside from that the prompts match.
    same = re.sub(r"(<<<S\d+ )[0-9a-f]+( )", r"\1NONCE\2", on.prompt)
    other = re.sub(r"(<<<S\d+ )[0-9a-f]+( )", r"\1NONCE\2", off.prompt)
    assert same == other and on.system == off.system and on.knowledge_basis == off.knowledge_basis
    assert [e["cite_id"] for e in on.relate_catalog] == ["S1"] and off.relate_catalog == []


def test_the_flag_reads_config_default_on(monkeypatch) -> None:
    from sai.runtime import librarian

    monkeypatch.setattr("sai.paths.load_sai_config", lambda: {})
    assert librarian.answer_then_relate_from_config() is True
    monkeypatch.setattr("sai.paths.load_sai_config", lambda: {"runtime": {"answer_then_relate": False}})
    assert librarian.answer_then_relate_from_config() is False


def test_the_catalogue_is_ranked_by_score_with_two_highlight_slots() -> None:
    from sai.runtime.context import RELATE_K, rank_catalog

    kn = [(float(s), {"cite_id": f"K{s}"}) for s in range(20, 10, -1)]  # 10 Knowledge entries, 20..11
    hl = [(30.0, {"cite_id": "H30"}), (2.0, {"cite_id": "H2"}), (1.0, {"cite_id": "H1"})]
    ids = [e["cite_id"] for e in rank_catalog(kn, hl)]
    assert len(ids) == RELATE_K
    assert ids[0] == "H30"  # a better-scoring highlight ranks above Knowledge
    assert "H2" in ids and ids[-1] == "H2"  # the second reserved slot, placed by its score
    assert "H1" not in ids and ids[1:7] == ["K20", "K19", "K18", "K17", "K16", "K15"]
    # no highlights: Knowledge by score only; fewer highlights than slots: all kept
    assert [e["cite_id"] for e in rank_catalog(kn, [])] == [f"K{s}" for s in range(20, 12, -1)]
    assert [e["cite_id"] for e in rank_catalog(kn[:1], hl[2:])] == ["K20", "H1"]

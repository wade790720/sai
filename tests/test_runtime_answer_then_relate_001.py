"""RUNTIME-ANSWER-THEN-RELATE-001 — answer the essence first, then relate.

Synthetic data only, in the per-test SAI_ROOT sandbox (tests/conftest.py).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.context import (
    GROUNDING_NO_SOURCES,
    GROUNDING_WORLD,
    GROUNDING_WORLD_LIBRARY,
    RELEVANCE_PERSONAL,
    ContextAssembler,
)
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.question_type import PERSONAL, WORLD, classify_question
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from tests.test_living_004r1 import SOURCES, WS, build_workspace

#: Spec §3: 20 WORLD and 20 PERSONAL questions pin the rules down.
WORLD_QUESTIONS = [
    "為什麼蘋果是紅色的？", "Kubernetes 怎麼滾動更新", "什麼是現金流？", "光速是多少？",
    "PostgreSQL 的 GIN 索引適合做什麼", "rolling updates", "React state 是什麼", "Why is the sky blue?",
    "What is a B-tree index?", "量子糾纏是什麼意思", "台北到花蓮多遠", "請解釋凱因斯學派",
    "How does TCP congestion control work?", "蒼鷺吃什麼", "Kubernetes", "哪一種咖啡豆比較酸",
    "第二次世界大戰何時結束", "Explain the CAP theorem", "番茄要怎麼澆水", "What does GDP measure?",
]
PERSONAL_QUESTIONS = [
    ("我該不該換工作？", {}), ("我的預算夠買房嗎", {}), ("我們團隊的下一步是什麼", {}),
    ("這個方案適不適合小公司", {}), ("幫我整理這週重點", {}), ("我想學 Kubernetes，從哪開始", {}),
    ("我要怎麼開始寫作", {}), ("我有三個專案，先做哪個", {}), ("這對我有什麼影響", {}),
    ("Should I learn Rust or Go?", {}), ("What is my next step?", {}), ("Is this a good fit for me?", {}),
    ("I keep procrastinating, any advice?", {}), ("根據我的資料，現金流怎麼樣", {}),
    ("專案知識裡有什麼重點", {}), ("知識庫裡有 React 的筆記嗎", {}),
    ("這段在說什麼", {"selected": True}), ("總結一下", {"reading": True}),
    ("那下一步呢", {"previous_user_texts": ["我該不該換工作？"]}),
    ("所以要先存錢嗎", {"previous_user_texts": ["我的預算夠買房嗎", "我想買房"]}),
]


def _assembler(tmp_path: Path, **kw) -> ContextAssembler:
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", sources=SOURCES))
    return ContextAssembler(knowledge_retriever=KnowledgeRetriever(store), workspace_id=WS, **kw)


# ------------------------------------------------------------------ commit 1: prompt


def test_c1_grounding_world_says_no_data_and_keeps_the_no_source_limits() -> None:
    assert "這一題沒有提供任何使用者資料或來源" in GROUNDING_WORLD
    assert "不要引用" in GROUNDING_WORLD and "不要假裝查過" in GROUNDING_WORLD
    assert GROUNDING_NO_SOURCES in GROUNDING_WORLD


def test_c1_relevance_line_sits_just_above_the_question_when_data_was_recalled(tmp_path: Path) -> None:
    q = "how do I scale Kubernetes"
    a = _assembler(tmp_path, answer_then_relate=True).assemble(SaiRequest(input=q), ConversationSession())
    assert a.question_type == PERSONAL and a.knowledge_basis
    blocks = a.prompt.split("\n\n")
    assert blocks[-2] == RELEVANCE_PERSONAL and blocks[-1] == f"USER: {q}"


def test_c1_no_relevance_line_without_recalled_data(tmp_path: Path) -> None:
    a = _assembler(tmp_path, answer_then_relate=True).assemble(
        SaiRequest(input="what should I do about the weather"), ConversationSession())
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


# ------------------------------------------------------------------ commit 3: question type


@pytest.mark.parametrize("question", WORLD_QUESTIONS)
def test_c3_world_questions(question: str) -> None:
    assert classify_question(question) == WORLD


@pytest.mark.parametrize("question,kw", PERSONAL_QUESTIONS)
def test_c3_personal_questions(question: str, kw: dict) -> None:
    assert classify_question(question, **kw) == PERSONAL


def test_c3_the_case_set_is_20_and_20() -> None:
    assert len(WORLD_QUESTIONS) == 20 and len(PERSONAL_QUESTIONS) == 20


def test_c3_follow_up_after_world_turns_stays_world() -> None:
    assert classify_question("那為什麼是紅色", previous_user_texts=["為什麼蘋果是紅色的？"]) == WORLD
    # a long sentence is not a follow-up
    long_q = "那如果把整個太陽系放大一百倍光速會變成多少呢請詳細說明"
    assert classify_question(long_q, previous_user_texts=["我該不該換工作？"]) == WORLD
    # only one of the last two turns is PERSONAL
    assert classify_question("那下一步呢", previous_user_texts=["我該不該換工作？", "光速是多少？"]) == WORLD


# ------------------------------------------------------------------ commit 4: assembly by type


SENTINEL = "pcsentinel"


def _full_assembler(tmp_path: Path, **kw) -> ContextAssembler:
    from sai.runtime.personal_context import PersonalContextStore

    pc = PersonalContextStore(persist=False)
    pc.create(category="GOAL", title="Kubernetes rollout", content=f"{SENTINEL} 私人目標", workspace_id=WS)
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", sources=SOURCES))
    return ContextAssembler(knowledge_retriever=KnowledgeRetriever(store), personal_context=pc,
                            workspace_id=WS, **kw)


def test_c4_world_prompt_has_no_user_data_and_no_catalog(tmp_path: Path) -> None:
    asm = _full_assembler(tmp_path, answer_then_relate=True)
    unrelated = asm.assemble(SaiRequest(input="為什麼蘋果是紅色的？"), ConversationSession())
    assert unrelated.question_type == WORLD
    assert SENTINEL not in unrelated.prompt and "Workspace Knowledge" not in unrelated.prompt
    assert unrelated.prompt == "USER: 為什麼蘋果是紅色的？" and unrelated.system.endswith(GROUNDING_WORLD)
    assert unrelated.citation_catalog == [] and unrelated.knowledge_basis == [] and unrelated.knowledge_used == []
    a = asm.assemble(SaiRequest(input="Kubernetes"), ConversationSession())
    assert a.question_type == WORLD
    assert SENTINEL not in a.prompt and "[GOAL]" not in a.prompt
    assert "Kubernetes Operations Guide" in a.prompt and "[S1]" in a.prompt
    assert a.system.endswith(GROUNDING_WORLD_LIBRARY)
    assert a.citation_catalog and a.knowledge_basis and a.knowledge_used
    assert a.personal_context_ids == []
    # the deterministic catalogue is still there for the Librarian, and it is a strong hit
    assert [e["title"] for e in a.relate_catalog] == ["Kubernetes Operations Guide"] and a.relate_strong


def test_c4_personal_prompt_keeps_todays_context(tmp_path: Path) -> None:
    on = _full_assembler(tmp_path / "on", answer_then_relate=True).assemble(
        SaiRequest(input="how do I scale Kubernetes"), ConversationSession())
    off = _full_assembler(tmp_path / "off").assemble(SaiRequest(input="how do I scale Kubernetes"),
                                                     ConversationSession())
    assert on.question_type == PERSONAL and SENTINEL in on.prompt
    # Each assemble draws its own fence nonce; aside from that and the relevance line, the prompts match.
    same = re.sub(r"(<<<S\d+ )[0-9a-f]+( )", r"\1NONCE\2", on.prompt)
    other = re.sub(r"(<<<S\d+ )[0-9a-f]+( )", r"\1NONCE\2", off.prompt)
    assert same == other.replace("\n\nUSER:", f"\n\n{RELEVANCE_PERSONAL}\n\nUSER:")
    assert on.system == off.system and on.knowledge_basis == off.knowledge_basis
    assert [e["cite_id"] for e in on.relate_catalog] == ["S1"]


def test_c4_flag_off_is_the_earlier_flow(tmp_path: Path) -> None:
    a = _full_assembler(tmp_path).assemble(SaiRequest(input="Kubernetes"), ConversationSession())
    assert a.question_type is None and a.relate_catalog == []
    assert SENTINEL in a.prompt and RELEVANCE_PERSONAL not in a.prompt and a.knowledge_basis


def test_c4_flag_reads_config_default_on(monkeypatch) -> None:
    from sai.runtime import question_type as qt

    monkeypatch.setattr("sai.paths.load_sai_config", lambda: {})
    assert qt.answer_then_relate_from_config() is True
    monkeypatch.setattr("sai.paths.load_sai_config", lambda: {"runtime": {"answer_then_relate": False}})
    assert qt.answer_then_relate_from_config() is False


# ------------------------------------------------------------------ follow-up: LANGUAGE on WORLD turns


def test_f4_world_prompt_keeps_only_the_language_preference(tmp_path: Path) -> None:
    from sai.runtime.personal_context import PersonalContextCategory, PersonalContextStore

    pc = PersonalContextStore(persist=False)
    ids = {}
    for cat in PersonalContextCategory:
        item = pc.create(category=cat.value, title=f"{cat.value} title", workspace_id=WS,
                         content="Please answer in Traditional Chinese" if cat.value == "LANGUAGE"
                         else f"{cat.value.lower()}-sentinel Kubernetes notes")
        ids[cat.value] = item.id
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", sources=SOURCES))
    asm = ContextAssembler(knowledge_retriever=KnowledgeRetriever(store), personal_context=pc, workspace_id=WS,
                           answer_then_relate=True)
    a = asm.assemble(SaiRequest(input="Kubernetes"), ConversationSession())
    assert a.question_type == WORLD
    assert "[LANGUAGE] LANGUAGE title: Please answer in Traditional Chinese" in a.prompt
    for cat in ("PROFILE", "PREFERENCE", "VALUE", "GOAL", "PROJECT", "CONSTRAINT", "INTEREST"):
        assert f"[{cat}]" not in a.prompt and f"{cat.lower()}-sentinel" not in a.prompt, cat
    assert a.personal_context_ids == [ids["LANGUAGE"]] and a.personal_context_categories == ["LANGUAGE"]
    # a PERSONAL turn still gets the relevant rest
    p = asm.assemble(SaiRequest(input="how do I scale Kubernetes"), ConversationSession())
    assert "goal-sentinel" in p.prompt or "project-sentinel" in p.prompt


# ------------------------------------------------------------------ follow-up: catalogue order (decision 7)


def test_f2_catalogue_is_ranked_by_score_with_two_highlight_slots() -> None:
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

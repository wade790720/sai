"""RUNTIME-ANSWER-THEN-RELATE-001 step 7 — the acceptance evaluation (spec §9.7, §11).

- 20 WORLD questions: zero citations, zero personal data in the prompt (the
  test reads the prompt text), no Librarian call.
- 20 PERSONAL questions: the Librarian ran, every related id is in the
  catalogue it was shown, and the dropped count is recorded.
- The committed retrieval evaluation is unchanged with the flag on.

A fake provider inside a real ModelRouter; no network, no paid call.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.models.base import ModelProvider
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime import librarian
from sai.runtime.context import GROUNDING_WORLD, ContextAssembler
from sai.runtime.core import SaiCore
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.question_type import PERSONAL, WORLD
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from tests.test_living_004r1 import EVAL, SOURCES, WS, build_workspace
from tests.test_runtime_answer_then_relate_001 import WORLD_QUESTIONS

MARK = "pcsentinel"  # every piece of personal data carries it
#: The LANGUAGE preference is kept on WORLD turns (architect decision), so it carries no MARK.
LANG_PREF = "Prefer Traditional Chinese"
EVAL_SOURCES = {
    "source.budget": ("我的預算筆記", f"預算 每月三萬，房貸 先存錢。{MARK}-budget"),
    "source.job": ("換工作評估", f"換工作 要比 薪水 和 通勤。{MARK}-job"),
    "source.writing": ("寫作習慣", f"寫作 每天五百字，先寫大綱。{MARK}-writing"),
    "source.lunch": ("Team Lunch Menu", f"The team lunch is on the third floor at noon. {MARK}-lunch"),
}
#: (question, request metadata, earlier user question in the same session or None)
PERSONAL_EVAL = [
    ("我的預算夠買房嗎", {}, None), ("我每月預算三萬夠嗎", {}, None), ("我該不該換工作？", {}, None),
    ("我換工作要看薪水嗎", {}, None), ("我想把寫作變成習慣", {}, None), ("我的寫作大綱怎麼排", {}, None),
    ("幫我看看預算還能不能存錢", {}, None), ("Where is my team lunch?", {}, None),
    ("Should I move the team lunch?", {}, None), ("Is the team lunch at noon good for me?", {}, None),
    ("專案知識裡有什麼重點", {}, None), ("知識庫裡有什麼", {}, None), ("根據我的資料，房貸怎麼辦", {}, None),
    ("我的通勤和薪水怎麼取捨", {}, None), ("我要每天寫五百字嗎", {}, None), ("對我來說換工作的薪水夠嗎", {}, None),
    ("我的房貸和存錢怎麼排", {}, None), ("適不適合我現在換工作", {}, None),
    ("這段在說什麼", {"selected_knowledge_refs": [{"bundle_id": "bundle.eval", "object_id": "segment.0000"}]}, None),
    ("那房貸跟存錢呢", {}, "我的預算夠買房嗎"),
]
_ROW = re.compile(r"^\{.*\}$", re.M)


class EvalFake(ModelProvider):
    """The answer cites [S1] (a WORLD answer must lose it). The Librarian picks the
    first catalogue id and one id that is not in the catalogue."""

    name = "groq"

    def __init__(self) -> None:
        self.model = "fake-1"
        self.answer_calls: list[ModelRequest] = []
        self.librarian_calls: list[ModelRequest] = []

    def available(self) -> bool:
        return True

    def configured(self) -> bool:
        return True

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        return self.generate_request(ModelRequest(prompt=prompt, system=kwargs.get("system")))

    def generate_request(self, request: ModelRequest, **kwargs: Any) -> ModelResponse:
        if request.prompt.startswith(librarian.LIBRARIAN_PROMPT_HEAD):
            self.librarian_calls.append(request)
            ids = [json.loads(r)["id"] for r in _ROW.findall(request.prompt)]
            out = {"related": [{"id": ids[0], "why": "w", "supports": "s"}, {"id": "S77", "why": "x"}], "none": False}
            return ModelResponse(text=json.dumps(out), provider=self.name, model=self.model)
        self.answer_calls.append(request)
        return ModelResponse(text="An answer. [S1]", provider=self.name, model=self.model)


def eval_core(tmp_path: Path) -> tuple[SaiCore, EvalFake]:
    fake = EvalFake()
    router = ModelRouter()
    router.providers = {"mock": router.providers["mock"], "groq": fake}
    pc = PersonalContextStore(persist=False)
    pc.create(category="GOAL", title="買房與寫作", content=f"今年存頭期款 {MARK}-goal", workspace_id=WS)
    pc.create(category="LANGUAGE", title="Language", content=LANG_PREF, workspace_id=WS)
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", concepts=[], sources=EVAL_SOURCES))
    core = SaiCore(router=router, prefer_mock=False, development_mode=False, growth_enabled=False,
                   knowledge=store, personal_context=pc, workspace_id=WS, answer_then_relate=True)
    return core, fake


@pytest.mark.parametrize("question", WORLD_QUESTIONS)
def test_e1_world_question(tmp_path: Path, question: str) -> None:
    core, fake = eval_core(tmp_path)
    resp = core.handle(SaiRequest(input=question))
    call = fake.answer_calls[-1]
    assert MARK not in call.prompt and MARK not in (call.system or "")
    assert "Workspace Knowledge" not in call.prompt and "[GOAL]" not in call.prompt
    assert f"[LANGUAGE] Language: {LANG_PREF}" in call.prompt  # the one category a WORLD turn keeps
    assert call.system.endswith(GROUNDING_WORLD)
    assert resp.metadata["citations"] == [] and "[S1]" not in resp.text and "[1]" not in resp.text
    rel = resp.metadata["relate"]
    assert rel["question_type"] == WORLD and rel["ran"] is False and fake.librarian_calls == []
    assert core.run_summary(resp.run_id)["answer_then_relate"]["librarian_ran"] is False


@pytest.mark.parametrize("question,meta,earlier", PERSONAL_EVAL)
def test_e2_personal_question(tmp_path: Path, question: str, meta: dict, earlier) -> None:
    core, fake = eval_core(tmp_path)
    if earlier:
        core.handle(SaiRequest(input=earlier))
    fake.librarian_calls.clear()
    resp = core.handle(SaiRequest(input=question, metadata=dict(meta)))
    rel = resp.metadata["relate"]
    assert rel["question_type"] == PERSONAL and rel["ran"] is True and len(fake.librarian_calls) == 1
    shown = {json.loads(r)["id"] for r in _ROW.findall(fake.librarian_calls[0].prompt)}
    assert 1 <= len(shown) <= 8 and set(rel["related_ids"]) <= shown and rel["related_ids"]
    assert rel["dropped"] == 1
    s = core.run_summary(resp.run_id)["answer_then_relate"]
    assert s["librarian_ran"] and s["dropped"] == 1 and s["k"] == len(shown) and s["related_ids"] == rel["related_ids"]
    assert MARK in fake.answer_calls[-1].prompt  # a PERSONAL answer keeps today's context


def test_e3_eval_sets_are_20_and_20() -> None:
    assert len(WORLD_QUESTIONS) == 20 and len(PERSONAL_EVAL) == 20


def test_e4_retrieval_evaluation_unchanged_with_the_flag_on(tmp_path: Path) -> None:
    """The committed LIVING-004R.1 evaluation: with the flag on, the catalogue a turn
    computes holds exactly the expected items, WORLD or PERSONAL, and a PERSONAL
    turn's knowledge_basis is byte-identical to the flag-off one."""
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", sources=SOURCES))
    off = ContextAssembler(knowledge_retriever=KnowledgeRetriever(store), workspace_id=WS)
    on = ContextAssembler(knowledge_retriever=KnowledgeRetriever(store), workspace_id=WS, answer_then_relate=True)
    for query, expected in EVAL:
        a = off.assemble(SaiRequest(input=query), ConversationSession())
        b = on.assemble(SaiRequest(input=query), ConversationSession())
        got = {e["object_id"] if str(e.get("object_id")).startswith("concept.") else e["source_ref"]
               for e in b.relate_catalog}
        assert got == expected, query
        if b.question_type == PERSONAL:
            assert json.dumps(a.knowledge_basis, sort_keys=True) == json.dumps(b.knowledge_basis, sort_keys=True)
        else:
            admitted = {e["object_id"] if str(e.get("object_id")).startswith("concept.") else e["source_id"]
                        for e in b.knowledge_basis}
            assert admitted <= expected, query
            if not expected:
                assert b.citation_catalog == []

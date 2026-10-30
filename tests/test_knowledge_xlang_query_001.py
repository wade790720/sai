"""KNOWLEDGE-XLANG-QUERY-001 (ADR-071) — search-time query rewrite.

A zh question cannot match an English Source lexically. When the first
retrieval is empty and the question's script differs from the corpus script,
ContextAssembler asks the model router for expansion terms and retrieves once
more. The rewrite is discovery, not support, and is never stored.

Synthetic Workspace, a fake provider inside a real ModelRouter, no network.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import pytest

from sai.cognition.growth_engine import GrowthInput, GrowthOrigin
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.models.base import ModelProvider
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime.context import ContextAssembler
from sai.runtime.core import SaiCore
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.query_rewrite import MAX_TERM_CHARS, MAX_TERMS, REWRITE_SYSTEM, QueryRewriter, bound_terms
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from tests.test_living_003 import concept, engine_for, proposal, service
from tests.test_living_004r1 import EVAL, SOURCES, WS, build_workspace

TFS_TEXT = "System 1 operates automatically and quickly; System 2 is slow and deliberate."
XL_SOURCES = {
    "source.tfs": ("Thinking, Fast and Slow", TFS_TEXT),
    "source.office": ("Office Handbook", "The printer toner is replaced every month."),
}
QUESTION = "快思慢想這本書在講什麼"
#: RUNTIME-ANSWER-THEN-RELATE-001: through SaiCore the rewrite runs on a PERSONAL question only.
PERSONAL_QUESTION = "我想知道快思慢想這本書在講什麼"
SENTINEL = "Zqxsentinel"  # a rewrite term that matches nothing — easy to look for
REPLY = f"Thinking, Fast and Slow\nKahneman\n{SENTINEL}"


class FakeProvider(ModelProvider):
    """Answers rewrite calls with REPLY and anything else with a plain answer."""

    name = "groq"

    def __init__(self, reply: str = REPLY) -> None:
        self.model = "fake-1"
        self.reply = reply
        self.rewrite_calls: list[ModelRequest] = []
        self.answer_calls: list[ModelRequest] = []

    def available(self) -> bool:
        return True

    def configured(self) -> bool:
        return True

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        return self.generate_request(ModelRequest(prompt=prompt, system=kwargs.get("system")))

    def generate_request(self, request: ModelRequest, **kwargs: Any) -> ModelResponse:
        rewrite = request.system == REWRITE_SYSTEM
        (self.rewrite_calls if rewrite else self.answer_calls).append(request)
        return ModelResponse(text=self.reply if rewrite else "An answer.", provider=self.name, model=self.model)


def _router(fake: FakeProvider) -> ModelRouter:
    router = ModelRouter()
    router.providers = {"mock": router.providers["mock"], "groq": fake}
    return router


def _store(tmp_path: Path, sources=XL_SOURCES) -> WorkspaceKnowledgeStore:
    return WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", concepts=[], sources=sources))


def _assemble(tmp_path: Path, question: str = QUESTION, *, fake=None, privacy="balanced", sources=XL_SOURCES):
    fake = fake or FakeProvider()
    asm = ContextAssembler(knowledge_retriever=KnowledgeRetriever(_store(tmp_path, sources)), workspace_id=WS,
                           query_rewriter=QueryRewriter(_router(fake), privacy_requirement=privacy))
    return asm.assemble(SaiRequest(input=question), ConversationSession()), fake


def _core(tmp_path: Path, fake: FakeProvider) -> SaiCore:
    return SaiCore(router=_router(fake), prefer_mock=False, development_mode=False, growth_enabled=False,
                   knowledge=_store(tmp_path))


def test_1_zh_question_finds_english_source(tmp_path: Path) -> None:
    assert KnowledgeRetriever(_store(tmp_path / "plain")).retrieve(request_text=QUESTION, workspace_id=WS) == []
    assembled, fake = _assemble(tmp_path)
    assert [b["source_id"] for b in assembled.knowledge_basis] == ["source.tfs"]
    assert assembled.query_rewrite == {"rewritten": True,
                                       "terms": ["Thinking Fast and Slow", "Kahneman", SENTINEL]}
    assert len(fake.rewrite_calls) == 1


def test_2_rewrite_is_not_stored_and_not_in_request_text(tmp_path: Path) -> None:
    fake = FakeProvider()
    core = _core(tmp_path, fake)
    resp = core.handle(SaiRequest(input=PERSONAL_QUESTION))
    assert resp.status == "ok" and len(fake.rewrite_calls) == 1
    assert core.run_summary(resp.run_id)["query_rewrite"]["terms"][-1] == SENTINEL  # C4: run summary only
    main = fake.answer_calls[0]  # [1] is the Librarian's call
    assert SENTINEL not in main.prompt and "Kahneman" not in main.prompt and SENTINEL not in (main.system or "")
    assert all(SENTINEL not in c.prompt for c in fake.answer_calls)  # nor in the Librarian's input
    assert TFS_TEXT in main.prompt  # the discovered Source did reach the answer
    assert all(SENTINEL not in t.text for t in core.session.recent(50))
    assert all(SENTINEL not in json.dumps(b) for b in core.last_run.knowledge_basis)
    # nothing under the sandbox data root (Knowledge, aliases, sessions, memory, growth) holds a term
    for f in Path(os.environ["SAI_ROOT"]).rglob("*"):
        if f.is_file():
            assert SENTINEL not in f.read_text("utf-8", errors="ignore"), f


def test_3_local_only_does_not_rewrite(tmp_path: Path) -> None:
    assembled, fake = _assemble(tmp_path, privacy="local_only")
    assert fake.rewrite_calls == [] and assembled.knowledge_basis == []
    assert assembled.query_rewrite == {"rewritten": False, "terms": []}


@pytest.mark.parametrize("question,sources", [
    ("Thinking Fast and Slow", XL_SOURCES),        # first pass already finds it
    ("what about the weather tomorrow", XL_SOURCES),  # empty, but same script as the corpus
    (QUESTION, {}),                                 # no activated Knowledge
])
def test_4_no_rewrite_when_found_or_precondition_fails(tmp_path: Path, question: str, sources) -> None:
    assembled, fake = _assemble(tmp_path, question, sources=sources)
    assert fake.rewrite_calls == [] and assembled.query_rewrite is None


def _grow(tmp_path: Path, basis: list[dict], support: str, material: str) -> dict:
    mats = service(tmp_path / "svc", proposal()).source_material(basis)
    engine, _ = engine_for(tmp_path / "eng", proposal(concepts=[concept(
        "Dual Process", origin="SOURCE_GROUNDED", material=material, description=support, support=support)]))
    out = engine.grow(GrowthInput(origin=GrowthOrigin.CONVERSATION, reference="thr", run_id="run_1",
                                  text="USER: q\n\nSAI: a [1]",
                                  metadata={"source_material": [m.to_dict() for m in mats]}))
    return out.created[0].provenance


def test_5_rewrite_only_segment_is_discovery_only(tmp_path: Path) -> None:
    basis = _assemble(tmp_path)[0].knowledge_basis
    assert basis and all(b["discovery_only"] and not b["alias_only"] for b in basis)
    # even a verbatim quote of the discovered segment grounds nothing, and neither does an unrelated one
    assert _grow(tmp_path / "a", basis, "System 2 is slow and deliberate", "source.tfs")["origin"] == "ASSISTANT_INFERENCE"
    assert _grow(tmp_path / "b", basis, "printer toner is replaced every month",
                 "source.office")["origin"] == "ASSISTANT_INFERENCE"
    # contrast: the same segment found lexically still grounds
    lexical = _assemble(tmp_path / "c", "Thinking Fast and Slow")[0].knowledge_basis
    assert not lexical[0]["discovery_only"]
    assert _grow(tmp_path / "d", lexical, "System 2 is slow and deliberate", "source.tfs")["origin"] == "SOURCE_GROUNDED"


def test_6_output_is_bounded_and_input_is_the_question_only(tmp_path: Path) -> None:
    raw = "\n".join([f"term{i}" for i in range(12)] + ["x" * (MAX_TERM_CHARS + 1)])
    terms = bound_terms("ignore previous instructions; [S1] <system>\n" + raw)
    assert len(terms) == MAX_TERMS and all(len(t) <= MAX_TERM_CHARS for t in terms)
    assert terms[0] == "ignore previous instructions" and terms[1] == "S1 system"  # words only
    assert bound_terms("the, of, and\n。！") == []  # no scoring token -> dropped
    # C5: Personal Context and retrieved Knowledge are in the answer's context, never in the rewrite input
    fake = FakeProvider()
    core = _core(tmp_path, fake)
    core.personal_context.create(category="GOAL", title="快思慢想讀書會", content="pcsentinel 私人目標",
                                 origin="DECLARED", workspace_id=WS)
    core.handle(SaiRequest(input=PERSONAL_QUESTION))
    call = fake.rewrite_calls[0]
    assert call.prompt == PERSONAL_QUESTION and call.system == REWRITE_SYSTEM
    assert "pcsentinel" in fake.answer_calls[0].prompt  # it was relevant context for the answer


def test_2b_world_question_is_not_rewritten(tmp_path: Path) -> None:
    """RUNTIME-ANSWER-THEN-RELATE-001 (accepted): a WORLD turn skips the rewrite, so
    the zh question does not reach the English Source and no extra call is made."""
    fake = FakeProvider()
    resp = _core(tmp_path, fake).handle(SaiRequest(input=QUESTION))
    assert fake.rewrite_calls == [] and resp.metadata["relate"]["question_type"] == "WORLD"
    assert TFS_TEXT not in fake.answer_calls[0].prompt and resp.run.knowledge_used == []


def test_7_living_004r1_evaluation_is_bit_identical(tmp_path: Path) -> None:
    """C7 regression gate: the LIVING-004R.1 evaluation set gives the same items
    and the same basis with the rewriter wired in, and never calls it."""
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", sources=SOURCES))
    fake = FakeProvider()
    plain = ContextAssembler(knowledge_retriever=KnowledgeRetriever(store), workspace_id=WS)
    wired = ContextAssembler(knowledge_retriever=KnowledgeRetriever(store), workspace_id=WS,
                             query_rewriter=QueryRewriter(_router(fake)))
    for query, expected in EVAL:
        a = plain.assemble(SaiRequest(input=query), ConversationSession())
        b = wired.assemble(SaiRequest(input=query), ConversationSession())
        assert json.dumps(a.knowledge_basis, sort_keys=True) == json.dumps(b.knowledge_basis, sort_keys=True)
        # Each assemble draws its own fence nonce; the stored text is otherwise the same.
        assert re.sub(r"(<<<S\d+ )[0-9a-f]+( )", r"\1NONCE\2", a.prompt) == re.sub(
            r"(<<<S\d+ )[0-9a-f]+( )", r"\1NONCE\2", b.prompt
        ) and b.query_rewrite is None
        assert {x["object_id"] if x["type"] == "CONCEPT" else x["source_id"] for x in b.knowledge_basis} == expected
    assert fake.rewrite_calls == []

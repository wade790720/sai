"""CHAT-KNOWLEDGE-ALWAYS-001. WORLD how-to questions cite activated library
sources without 問這份. Conversation-grown notes and non-LANGUAGE personal
context stay out. No model call in the gate. The answer provider is a fake.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from sai.knowledge.models import Concept
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.models.base import ModelProvider
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime import librarian
from sai.runtime.candidate_recall import RecalledCandidate
from sai.runtime.context import GROUNDING_WORLD, ContextAssembler
from sai.runtime.core import SaiCore
from sai.runtime.knowledge_retriever import (
    KnowledgeRetriever,
    _retrieval_tokens,
    world_relevance_gate,
)
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.question_type import PERSONAL, classify_question
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from tests.test_living_004r1 import WS, build_workspace

pytestmark = pytest.mark.quick

LIBRARY = {
    "source.story": ("故事行銷", "故事行銷先找一個人物，再讓產品出現在轉折。"),
    "source.price": ("定價", "定價先寫出客戶得到的結果，再定一個對得起那個結果的數字。"),
    "source.solo": ("一人公司", "一人公司先選一個你能每週交付的服務，再找第一個付費客戶。"),
    "source.hook": ("自媒體標題", "標題的 hook 要在第一句讓人停下來。"),
    "source.other": ("園藝日課", "番茄在早晨澆水。"),
}

POSITIVES = {
    "故事行銷要怎麼做？": "故事行銷",
    "怎麼定價？": "定價",
    "一人公司怎麼開始？": "一人公司",
    "Hook 怎麼寫？": "hook",
}
NEGATIVES = ("Python 怎麼排序？", "今天天氣如何？")


def _tokens(text: str) -> set[str]:
    return _retrieval_tokens(text)


def test_straddle_bigrams_drop_the_particle_boundary() -> None:
    started = _tokens("一人公司怎麼開始")
    assert "司怎" not in started and "么开" not in started
    assert {"一人", "人公", "公司", "开始"} <= started
    priced = _tokens("怎麼定價")
    assert "么定" not in priced and "定价" in priced


def test_two_common_tokens_do_not_open_the_gate() -> None:
    gate = world_relevance_gate("一人公司怎麼開始？", title="其他", body="公司開始營業")
    assert gate.admitted is False and gate.reason == "low_coverage"


def test_title_hit_opens_the_gate() -> None:
    gate = world_relevance_gate("故事行銷要怎麼做？", title="故事行銷", body="先找人物。")
    assert gate.admitted and gate.title_hit and gate.reason == "title"


class _Growth:
    def __init__(self, rows: list[RecalledCandidate]) -> None:
        self.rows = rows

    def recall(self, _text: str) -> list[RecalledCandidate]:
        return list(self.rows)


def _library(tmp_path: Path) -> Path:
    root = build_workspace(tmp_path / "ws", sources=LIBRARY, concepts=[])
    path = root / WS / "bundle.eval.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["concepts"].append(
        Concept(
            id="concept.chat_price",
            canonical_name="定價閒聊",
            description="CONVERSATION_SENTINEL 定價要靠當天的感覺",
        ).model_dump(mode="json")
    )
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return root


def _assembler(tmp_path: Path) -> ContextAssembler:
    store = WorkspaceKnowledgeStore(persist_dir=_library(tmp_path))
    pc = PersonalContextStore(persist=False)
    pc.create(category="GOAL", title="目標", content="GOAL_SENTINEL 我想漲價", workspace_id=WS)
    pc.create(category="LANGUAGE", title="語言", content="請用繁體中文", workspace_id=WS)
    growth = _Growth(
        [
            RecalledCandidate(
                id="cand.chat",
                kind="CONCEPT",
                status="CANDIDATE",
                title="定價",
                excerpt="CHAT_GROWN_SENTINEL 定價隨口說說",
                score=3,
                provenance_origin="USER_STATEMENT",
            ),
            RecalledCandidate(
                id="cand.quote",
                kind="CONCEPT",
                status="CANDIDATE",
                title="定價",
                excerpt="CHAT_QUOTE_SENTINEL 定價引文核過這回合",
                score=3,
                provenance_origin="SOURCE_GROUNDED",
                grounding="QUOTE_CHECKED",
            ),
            RecalledCandidate(
                id="cand.source",
                kind="CONCEPT",
                status="CONFIRMED",
                title="定價",
                excerpt="SOURCE_GROWN_SENTINEL 定價來自來源裡的結果",
                score=3,
                provenance_origin="SOURCE_GROUNDED",
                activated_source=True,
            ),
        ]
    )
    return ContextAssembler(
        knowledge_retriever=KnowledgeRetriever(store),
        personal_context=pc,
        growth=growth,
        workspace_id=WS,
        answer_then_relate=True,
    )


def test_world_prompt_keeps_library_and_drops_conversation_notes(tmp_path: Path) -> None:
    asm = _assembler(tmp_path)
    priced = asm.assemble(SaiRequest(input="怎麼定價？"), ConversationSession())
    assert priced.question_type == "WORLD"
    assert "定價先寫出客戶得到的結果" in priced.prompt
    assert "SOURCE_GROWN_SENTINEL" in priced.prompt
    assert "CONVERSATION_SENTINEL" not in priced.prompt
    assert "CHAT_GROWN_SENTINEL" not in priced.prompt
    assert "CHAT_QUOTE_SENTINEL" not in priced.prompt
    assert "GOAL_SENTINEL" not in priced.prompt
    assert "[LANGUAGE]" in priced.prompt and "[GOAL]" not in priced.prompt
    assert priced.personal_context_categories == ["LANGUAGE"]
    assert priced.knowledge_used and any(c["cite_id"] == "S1" for c in priced.citation_catalog)


@pytest.mark.parametrize("question", NEGATIVES)
def test_unrelated_world_question_has_no_knowledge_block(tmp_path: Path, question: str) -> None:
    asm = _assembler(tmp_path)
    got = asm.assemble(SaiRequest(input=question), ConversationSession())
    assert got.question_type == "WORLD"
    assert got.citation_catalog == [] and got.knowledge_used == []
    assert "Workspace Knowledge" not in got.prompt
    assert got.system.endswith(GROUNDING_WORLD)


def test_ask_this_source_stays_on_the_personal_path(tmp_path: Path) -> None:
    question = "故事行銷要怎麼做？"
    assert classify_question(question, selected=True) == PERSONAL
    asm = _assembler(tmp_path)
    got = asm.assemble(
        SaiRequest(
            input=question,
            metadata={"selected_knowledge_refs": [{"bundle_id": "bundle.eval", "object_id": "segment.0000"}]},
        ),
        ConversationSession(),
    )
    assert got.question_type == PERSONAL
    assert "故事行銷先找一個人物" in got.prompt


class _CiteIfListed(ModelProvider):
    name = "groq"

    def __init__(self) -> None:
        self.model = "fake-library"
        self.prompts: list[str] = []

    def available(self) -> bool:
        return True

    def configured(self) -> bool:
        return True

    def generate(self, prompt: str, **kwargs) -> ModelResponse:
        return self.generate_request(ModelRequest(prompt=prompt, system=kwargs.get("system")))

    def generate_request(self, request: ModelRequest, **kwargs) -> ModelResponse:
        if request.prompt.startswith(librarian.LIBRARIAN_PROMPT_HEAD):
            return ModelResponse(
                text='{"related": [], "none": true}',
                provider=self.name,
                model=self.model,
            )
        self.prompts.append(request.prompt)
        ids = re.findall(r"^\[(S\d+)\] ", request.prompt, re.M)
        text = "圖書館裡是這樣寫的。" + "".join(f" [{i}]" for i in ids)
        return ModelResponse(text=text, provider=self.name, model=self.model)


def _core(tmp_path: Path) -> tuple[SaiCore, _CiteIfListed]:
    fake = _CiteIfListed()
    router = ModelRouter()
    router.providers = {"mock": router.providers["mock"], "groq": fake}
    store = WorkspaceKnowledgeStore(persist_dir=_library(tmp_path))
    core = SaiCore(
        router=router,
        prefer_mock=False,
        development_mode=False,
        growth_enabled=False,
        knowledge=store,
        workspace_id=WS,
        answer_then_relate=True,
    )
    return core, fake


@pytest.mark.parametrize("question,needle", list(POSITIVES.items()))
def test_world_how_to_cites_the_library_source(tmp_path: Path, question: str, needle: str) -> None:
    core, fake = _core(tmp_path)
    resp = core.handle(SaiRequest(input=question))
    assert resp.status == "ok"
    assert resp.metadata["knowledge_basis"]
    titles = " ".join(item["title"] for item in resp.metadata["knowledge_basis"])
    bodies = " ".join(item.get("excerpt") or "" for item in resp.metadata["knowledge_basis"])
    assert needle.lower() in f"{titles} {bodies}".lower()
    assert resp.metadata["citations"]
    cited = {c["cite_id"] for c in resp.metadata["citations"]}
    matched = [c for c in resp.metadata["citations"] if needle.lower() in f"{c.get('title','')} {c.get('snippet','')}".lower()]
    assert matched, cited
    assert "[1]" in resp.text or "[S1]" in resp.text
    assert fake.prompts and "Workspace Knowledge" in fake.prompts[-1]
    assert resp.metadata["relate"]["ran"] is False
    assert resp.metadata["relate"]["reason"] == "world_already_cited"


@pytest.mark.parametrize("question", NEGATIVES)
def test_unrelated_world_answer_has_zero_citations(tmp_path: Path, question: str) -> None:
    core, fake = _core(tmp_path)
    resp = core.handle(SaiRequest(input=question))
    assert resp.metadata["citations"] == []
    assert resp.metadata["knowledge_basis"] == []
    assert "Workspace Knowledge" not in fake.prompts[-1]


def test_recall_marks_activated_source_and_not_a_conversation_quote() -> None:
    from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
    from sai.cognition.capabilities import UniverseRef
    from sai.runtime.candidate_recall import retrieve_candidates

    owner = UniverseRef.for_workspace(WS)
    store = KnowledgeCandidateStore(persist=False)
    store.append(KnowledgeCandidate(
        kind=CandidateKind.CONCEPT,
        owner=owner,
        title="故事行銷定價文件",
        payload={"canonical_name": "故事行銷定價文件", "description": "故事行銷定價寫在啟用的來源裡"},
        provenance={"origin": "SOURCE_GROUNDED", "run_id": "ingest-9"},
        run_id="ingest-9",
    ))
    store.append(KnowledgeCandidate(
        kind=CandidateKind.CONCEPT,
        owner=owner,
        title="故事行銷定價閒聊",
        payload={"canonical_name": "故事行銷定價閒聊", "description": "故事行銷定價這回合引文核過"},
        provenance={"origin": "SOURCE_GROUNDED", "support": "quoted", "run_id": "run_abc123def456"},
        run_id="run_abc123def456",
    ))
    rows = retrieve_candidates(request_text="故事行銷定價", owner=owner, store=store)
    by_title = {row.title: row.activated_source for row in rows}
    assert by_title["故事行銷定價文件"] is True
    assert by_title["故事行銷定價閒聊"] is False

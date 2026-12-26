"""RUNTIME-ANSWER-THEN-RELATE-001: the Librarian (spec §5, §6), through SaiCore."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.models.base import ModelProvider
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime import librarian
from sai.runtime.core import SaiCore
from sai.runtime.schema import SaiRequest
from tests.test_living_004r1 import SOURCES, WS, build_workspace

ANSWER = "Kubernetes rolls pods one at a time. [S1] Readiness probes gate traffic."


class LibrarianFake(ModelProvider):
    name = "groq"

    def __init__(self, verdict: Any = None, answer: str = ANSWER) -> None:
        self.model = "fake-1"
        self.verdict = verdict
        self.answer = answer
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
            v = self.verdict
            return ModelResponse(text=v if isinstance(v, str) else json.dumps(v or {"related": [], "none": True}),
                                 provider=self.name, model=self.model)
        self.answer_calls.append(request)
        return ModelResponse(text=self.answer, provider=self.name, model=self.model)


@pytest.mark.parametrize(
    "reply, readable",
    [
        ('{"related": [], "none": true}\nNote: {none} fits.', True),
        ('<think>{"related": "draft"}</think>{"related": [], "none": true}', True),
        ('```json\n{"related": [], "none": true}\n```', True),
        ('{"related": [], "none": true}\nCorrection: {"related": [{"id": "S1"}]}', False),
        ('{"related": [', False),
    ],
)
def test_a_reply_is_read_past_notes_and_reasoning_but_not_past_a_second_answer(reply, readable):
    assert librarian.parse(reply, {"S1"}) == (([], 0) if readable else None)


def make_core(tmp_path: Path, fake: LibrarianFake, sources=SOURCES, **kw) -> SaiCore:
    router = ModelRouter()
    router.providers = {"mock": router.providers["mock"], "groq": fake}
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", sources=sources))
    kw.setdefault("answer_then_relate", True)
    return SaiCore(router=router, prefer_mock=False, development_mode=False, growth_enabled=False,
                   knowledge=store, workspace_id=WS, **kw)


def test_c5_a_turn_runs_the_librarian_and_drops_unknown_ids(tmp_path: Path) -> None:
    fake = LibrarianFake({"related": [{"id": "S1", "why": "同一份指南", "supports": "Kubernetes rolls pods"},
                                      {"id": "S7", "why": "made up", "supports": ""}], "none": False})
    core = make_core(tmp_path, fake)
    resp = core.handle(SaiRequest(input="how do I scale Kubernetes"))
    rel = resp.metadata["relate"]
    assert rel["ran"] and rel["k"] == 1
    assert rel["related_ids"] == ["S1"] and rel["dropped"] == 1 and rel["none"] is False
    assert rel["related"][0]["title"] == "Kubernetes Operations Guide" and rel["related"][0]["why"] == "同一份指南"
    call = fake.librarian_calls[0]
    assert "how do I scale Kubernetes" in call.prompt and ANSWER[:40] in call.prompt
    assert call.system == librarian.LIBRARIAN_SYSTEM and "Recent conversation" not in call.prompt
    assert [c["cite_id"] for c in resp.metadata["citations"]] == ["S1"]
    s = core.run_summary(resp.run_id)
    assert "question_type" not in s
    assert s["answer_then_relate"] == {"librarian_ran": True, "reason": None, "k": 1,
                                       "related_ids": ["S1"], "dropped": 1}


def test_a_question_that_does_not_say_i_runs_the_librarian_too(tmp_path: Path) -> None:
    fake = LibrarianFake({"related": [{"id": "S1", "why": "同一份指南", "supports": ""}], "none": False})
    rel = make_core(tmp_path, fake).handle(SaiRequest(input="Kubernetes rolling updates")).metadata["relate"]
    assert rel["ran"] and rel["related_ids"] == ["S1"] and len(fake.librarian_calls) == 1


def test_a_source_taken_away_during_the_answer_is_not_in_the_catalogue(tmp_path: Path) -> None:
    fake = LibrarianFake()
    core = make_core(tmp_path, fake)
    core.assembler.taken_away = set
    rel = core.handle(SaiRequest(input="how do I scale Kubernetes")).metadata["relate"]
    assert rel["reason"] == "empty_catalogue" and fake.librarian_calls == [] and fake.answer_calls


def test_c5_invalid_json_is_none_and_not_retried(tmp_path: Path) -> None:
    fake = LibrarianFake("I think S1 is related.")
    rel = make_core(tmp_path, fake).handle(SaiRequest(input="how do I scale Kubernetes")).metadata["relate"]
    assert rel["ran"] and rel["reason"] == "invalid_json" and rel["none"] and rel["related"] == []
    assert len(fake.librarian_calls) == 1


def test_c5_at_most_four_related() -> None:
    ids = {f"S{i}" for i in range(1, 7)}
    parsed = librarian.parse(json.dumps({"related": [{"id": f"S{i}"} for i in range(1, 7)]}), ids)
    assert parsed is not None
    kept, dropped = parsed
    assert [k["id"] for k in kept] == ["S1", "S2", "S3", "S4"] and dropped == 2
    assert librarian.parse('{"related": "S1"}', ids) is None and librarian.parse("", ids) is None


def test_c5_no_usable_model_skips(tmp_path: Path) -> None:
    class Down(LibrarianFake):
        def generate_request(self, request: ModelRequest, **kwargs: Any) -> ModelResponse:
            if request.prompt.startswith(librarian.LIBRARIAN_PROMPT_HEAD):
                return ModelResponse(text="", provider=self.name, model=self.model, status="error", error="down")
            return super().generate_request(request)

    core = make_core(tmp_path, Down(), allow_fallback=False)
    resp = core.handle(SaiRequest(input="how do I scale Kubernetes"))
    assert resp.status == "ok" and resp.metadata["relate"]["reason"] == "no_model"


def test_c5_flag_off_has_no_relate_and_no_extra_call(tmp_path: Path) -> None:
    fake = LibrarianFake({"related": [{"id": "S1"}]})
    core = make_core(tmp_path, fake, answer_then_relate=False)
    resp = core.handle(SaiRequest(input="how do I scale Kubernetes"))
    assert "relate" not in resp.metadata and fake.librarian_calls == []
    s = core.run_summary(resp.run_id)
    assert s["answer_then_relate"] is None


def test_the_second_layer_is_kept_with_the_message_across_a_reload(tmp_path: Path) -> None:
    from sai.runtime.conversation import ConversationStore

    fake = LibrarianFake({"related": [{"id": "S1", "why": "同一份指南", "supports": "s"}], "none": False})
    store = ConversationStore(persist=True, persist_dir=tmp_path / "conv")
    core = make_core(tmp_path, fake, conversations=store)
    resp, thread = core.chat(SaiRequest(input="Kubernetes rolling updates"))
    assert resp.metadata["relate"]["related_ids"] == ["S1"]
    reloaded = ConversationStore(persist=True, persist_dir=tmp_path / "conv")
    answer = [m for m in reloaded.list_messages(thread["id"], workspace_id=WS) if m.run_id == resp.run_id][-1]
    assert answer.metadata["relate"]["related_ids"] == ["S1"]
    assert answer.metadata["relate"]["related"][0]["why"] == "同一份指南"
    assert reloaded.stats()["skipped_lines"] == 0 and answer.content == resp.text


def test_f3_a_turn_with_an_empty_catalogue_skips_the_librarian(tmp_path: Path) -> None:
    """Architect decision 1: the Librarian runs only when there is a catalogue."""
    fake = LibrarianFake({"related": [{"id": "S1"}]})
    rel = make_core(tmp_path, fake).handle(SaiRequest(input="what should I do about the weather")).metadata["relate"]
    assert not rel["ran"] and rel["reason"] == "empty_catalogue"
    assert rel["none"] and fake.librarian_calls == []

"""RUNTIME-ANSWER-THEN-RELATE-001 — the Librarian (spec §5, §6), through SaiCore.

A fake provider inside a real ModelRouter; no network, no paid call.
"""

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
from sai.runtime.question_type import PERSONAL, WORLD
from sai.runtime.schema import SaiRequest
from tests.test_living_004r1 import SOURCES, WS, build_workspace

ANSWER = "Kubernetes rolls pods one at a time. [S1] Readiness probes gate traffic."


class LibrarianFake(ModelProvider):
    """Answers the turn with ANSWER and a Librarian prompt with `verdict` (a dict or raw text)."""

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


def make_core(tmp_path: Path, fake: LibrarianFake, sources=SOURCES, **kw) -> SaiCore:
    router = ModelRouter()
    router.providers = {"mock": router.providers["mock"], "groq": fake}
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", sources=sources))
    kw.setdefault("answer_then_relate", True)  # the suite default is off (tests/conftest.py)
    return SaiCore(router=router, prefer_mock=False, development_mode=False, growth_enabled=False,
                   knowledge=store, workspace_id=WS, **kw)


def test_c5_personal_turn_runs_the_librarian_and_drops_unknown_ids(tmp_path: Path) -> None:
    fake = LibrarianFake({"related": [{"id": "S1", "why": "同一份指南", "supports": "Kubernetes rolls pods"},
                                      {"id": "S7", "why": "made up", "supports": ""}], "none": False})
    core = make_core(tmp_path, fake)
    resp = core.handle(SaiRequest(input="how do I scale Kubernetes"))
    rel = resp.metadata["relate"]
    assert rel["question_type"] == PERSONAL and rel["ran"] and rel["k"] == 1
    assert rel["related_ids"] == ["S1"] and rel["dropped"] == 1 and rel["none"] is False
    assert rel["related"][0]["title"] == "Kubernetes Operations Guide" and rel["related"][0]["why"] == "同一份指南"
    # the Librarian saw the question, the answer's start and the catalogue only
    call = fake.librarian_calls[0]
    assert "how do I scale Kubernetes" in call.prompt and ANSWER[:40] in call.prompt
    assert call.system == librarian.LIBRARIAN_SYSTEM and "Recent conversation" not in call.prompt
    # the top layer keeps its own [S#] citation, stored apart from the Librarian's
    assert [c["cite_id"] for c in resp.metadata["citations"]] == ["S1"]
    s = core.run_summary(resp.run_id)
    assert s["question_type"] == PERSONAL
    assert s["answer_then_relate"] == {"question_type": PERSONAL, "librarian_ran": True, "reason": None, "k": 1,
                                       "related_ids": ["S1"], "dropped": 1}


def test_c5_invalid_json_is_none_and_not_retried(tmp_path: Path) -> None:
    fake = LibrarianFake("I think S1 is related.")
    rel = make_core(tmp_path, fake).handle(SaiRequest(input="how do I scale Kubernetes")).metadata["relate"]
    assert rel["ran"] and rel["reason"] == "invalid_json" and rel["none"] and rel["related"] == []
    assert len(fake.librarian_calls) == 1


def test_c5_at_most_four_related() -> None:
    ids = {f"S{i}" for i in range(1, 7)}
    kept, dropped = librarian.parse(json.dumps({"related": [{"id": f"S{i}"} for i in range(1, 7)]}), ids)
    assert [k["id"] for k in kept] == ["S1", "S2", "S3", "S4"] and dropped == 2
    assert librarian.parse('{"related": "S1"}', ids) is None and librarian.parse("", ids) is None


def test_c5_world_turn_without_a_strong_hit_makes_no_second_call(tmp_path: Path) -> None:
    fake = LibrarianFake({"related": [{"id": "S1"}]}, answer="Readiness probes gate traffic.")
    resp = make_core(tmp_path, fake).handle(SaiRequest(input="readiness"))  # relevant, not strong
    rel = resp.metadata["relate"]
    assert rel["question_type"] == WORLD and not rel["ran"] and rel["reason"] == "world_not_strong"
    assert fake.librarian_calls == [] and resp.metadata["citations"] == []


def test_c5_world_cited_answer_skips_the_second_layer(tmp_path: Path) -> None:
    fake = LibrarianFake({"related": [{"id": "S1", "why": "w", "supports": "s"}], "none": False})
    resp = make_core(tmp_path, fake).handle(SaiRequest(input="Kubernetes"))
    rel = resp.metadata["relate"]
    assert rel["question_type"] == WORLD and not rel["ran"] and rel["reason"] == "world_already_cited"
    assert fake.librarian_calls == []
    assert [c["cite_id"] for c in resp.metadata["citations"]] == ["S1"]
    assert "Kubernetes Operations Guide" in fake.answer_calls[0].prompt


def test_c5_world_turn_with_a_strong_hit_runs_the_librarian(tmp_path: Path) -> None:
    fake = LibrarianFake(
        {"related": [{"id": "S1", "why": "w", "supports": "s"}], "none": False},
        answer="Kubernetes rolls pods one at a time. Readiness probes gate traffic.",
    )
    resp = make_core(tmp_path, fake).handle(SaiRequest(input="Kubernetes"))
    rel = resp.metadata["relate"]
    assert rel["question_type"] == WORLD and rel["ran"] and rel["related_ids"] == ["S1"]
    assert resp.metadata["citations"] == []
    assert "Kubernetes Operations Guide" in fake.answer_calls[0].prompt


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
    assert s["question_type"] is None and s["answer_then_relate"] is None


def test_c5_relate_is_kept_on_the_message_and_manual_relate_works(tmp_path: Path) -> None:
    fake = LibrarianFake(
        {"related": [{"id": "S1", "why": "w", "supports": "s"}], "none": False},
        answer="Readiness probes gate traffic.",
    )
    core = make_core(tmp_path, fake)
    resp, _thread = core.chat(SaiRequest(input="readiness"))
    stored = [m for m in core.conversations.all_messages(WS) if m.run_id == resp.run_id][-1]
    assert stored.metadata["relate"]["reason"] == "world_not_strong"
    rel = core.relate_run(resp.run_id)
    assert rel["manual"] and rel["question_type"] == WORLD and rel["related_ids"] == ["S1"]
    with pytest.raises(PermissionError):
        core.relate_run("run-that-does-not-exist")


def test_c5_demo_provider_answers_the_librarian_with_scripted_json() -> None:
    from sai.sandbox.provider import DemoProvider

    rows = [{"id": "S1", "title": "深度工作", "excerpt": "", "kind": "WORKSPACE", "source": None}]
    out = DemoProvider().generate(librarian.build_prompt("我該怎麼專心", "先關掉通知。再排兩小時。", rows))
    data = json.loads(out.text)
    assert out.mock and [r["id"] for r in data["related"]] == ["S1", "S99"]
    assert data["related"][0]["supports"] == "先關掉通知。"
    kept, dropped = librarian.parse(out.text, {"S1"})
    assert [k["id"] for k in kept] == ["S1"] and dropped == 1


def test_f3_manual_relate_is_kept_on_the_message_across_a_reload(tmp_path: Path) -> None:
    """Architect decision 8: after a reload the block shows, not the button."""
    from sai.runtime.conversation import ConversationStore

    fake = LibrarianFake(
        {"related": [{"id": "S1", "why": "w", "supports": "s"}], "none": False},
        answer="Readiness probes gate traffic.",
    )
    store = ConversationStore(persist=True, persist_dir=tmp_path / "conv")
    core = make_core(tmp_path, fake, conversations=store)
    resp, thread = core.chat(SaiRequest(input="readiness"))
    core.relate_run(resp.run_id)
    reloaded = ConversationStore(persist=True, persist_dir=tmp_path / "conv")
    answer = [m for m in reloaded.list_messages(thread["id"], workspace_id=WS) if m.run_id == resp.run_id][0]
    rel = answer.metadata["relate"]
    assert rel["manual"] and rel["related_ids"] == ["S1"] and rel["related"][0]["why"] == "w"
    assert reloaded.stats()["skipped_lines"] == 0 and answer.content == resp.text  # transcript untouched
    # the replayed turn carries it too
    assert core.conversations.list_messages(thread["id"], workspace_id=WS)[-1].metadata["relate"]["manual"]
    with pytest.raises(KeyError):
        reloaded.annotate_message(answer.id, workspace_id="workspace.other", metadata={"relate": {}})


def test_f3_personal_turn_with_an_empty_catalogue_skips_the_librarian(tmp_path: Path) -> None:
    """Architect decision 1: the Librarian runs only when there is a catalogue."""
    fake = LibrarianFake({"related": [{"id": "S1"}]})
    rel = make_core(tmp_path, fake).handle(SaiRequest(input="what should I do about the weather")).metadata["relate"]
    assert rel["question_type"] == PERSONAL and not rel["ran"] and rel["reason"] == "empty_catalogue"
    assert rel["none"] and fake.librarian_calls == []


def test_f1_world_turn_keeps_the_persons_skills(tmp_path: Path) -> None:
    """Architect decision 5: skills tell Sai how to answer; they are not data."""
    fake = LibrarianFake()
    core = make_core(tmp_path, fake)
    sk = core.skills.save(WS, {"SKILL.md": b"---\nname: weather-style\ndescription: Use for weather questions.\n---\n"
                                          b"SKILL-BODY-MARKER\n"}, {"kind": "INSTALLED"})
    core.skills.set_status(sk.id, WS, "ENABLED", install=True)
    resp = core.handle(SaiRequest(input="/weather-style what is the weather"))
    prompt = fake.answer_calls[-1].prompt
    assert resp.metadata["relate"]["question_type"] == WORLD
    assert "weather-style" in prompt and "SKILL-BODY-MARKER" in prompt
    assert resp.metadata["skills_used"] == [{"skill_id": sk.id, "name": "weather-style"}]

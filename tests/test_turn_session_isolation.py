"""Each chat turn reads only its own conversation, whatever other requests run beside it."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from sai.attachments import AttachmentService
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.conversation import ConversationStore, MessageRole
from sai.runtime.core import SaiCore
from sai.runtime.schema import SaiRequest


def _core(root: Path) -> SaiCore:
    """A core whose transcript is on disk under `root`, so a second one reads it as after a restart."""
    return SaiCore(
        prefer_mock=True,
        development_mode=True,
        conversations=ConversationStore(persist=True, persist_dir=root / "conversations"),
        knowledge=WorkspaceKnowledgeStore(persist_dir=root / "knowledge"),
        attachments=AttachmentService(root=root / "attachments"),
    )


def _record_sessions(core: SaiCore, monkeypatch: pytest.MonkeyPatch) -> dict[str, list[str]]:
    """Maps each question to the recent turns the assembler was given for it."""
    seen: dict[str, list[str]] = {}
    real = core.assembler.assemble

    def assemble(request: SaiRequest, session: Any, **kwargs: Any) -> Any:
        seen[request.input] = [turn.text for turn in session.recent(50)]
        return real(request, session, **kwargs)

    monkeypatch.setattr(core.assembler, "assemble", assemble)
    return seen


def test_turn_in_one_thread_never_reads_a_thread_answered_beside_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = _core(tmp_path)
    _, thread_a = core.chat(SaiRequest(input="ALPHA one"))
    _, thread_b = core.chat(SaiRequest(input="BRAVO one"))
    seen = _record_sessions(core, monkeypatch)

    saving = threading.Event()
    release = threading.Event()
    real_append = core.conversations.append_message

    def append_message(**kwargs: Any) -> Any:
        if kwargs["content"] == "ALPHA two" and kwargs["role"] == MessageRole.USER.value:
            saving.set()
            assert release.wait(10), "the ALPHA turn was never released"
        return real_append(**kwargs)

    monkeypatch.setattr(core.conversations, "append_message", append_message)
    errors: list[BaseException] = []

    def alpha_turn() -> None:
        try:
            core.chat(SaiRequest(input="ALPHA two"), thread_id=thread_a["id"])
        except BaseException as exc:
            errors.append(exc)

    worker = threading.Thread(target=alpha_turn, name="alpha-turn")
    worker.start()
    try:
        assert saving.wait(10), "the ALPHA turn never reached its save"
        core.chat(SaiRequest(input="BRAVO two"), thread_id=thread_b["id"])
    finally:
        release.set()
        worker.join(20)
    assert errors == []

    assert seen["ALPHA two"][0] == "ALPHA one"
    assert not any("BRAVO" in text for text in seen["ALPHA two"])

    core.chat(SaiRequest(input="BRAVO three"), thread_id=thread_b["id"])
    assert not any("ALPHA" in text for text in seen["BRAVO three"])


def test_reading_a_thread_while_it_answers_keeps_the_question_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = _core(tmp_path)
    _, thread = core.chat(SaiRequest(input="first question"))
    seen = _record_sessions(core, monkeypatch)

    real_generate = core.router.generate_request
    reopened: list[bool] = []

    def generate(request: Any, *args: Any, **kwargs: Any) -> Any:
        # Only the answer call: the passes after the turn name the question too.
        if "second question" in request.prompt and not reopened:
            reopened.append(True)
            core.get_thread(thread["id"])
        return real_generate(request, *args, **kwargs)

    monkeypatch.setattr(core.router, "generate_request", generate)
    core.chat(SaiRequest(input="second question"), thread_id=thread["id"])
    core.chat(SaiRequest(input="third question"), thread_id=thread["id"])

    assert seen["third question"].count("second question") == 1
    assert seen["third question"][0] == "first question"


def test_failed_turn_stays_out_of_later_turns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    core = _core(tmp_path)
    _, thread = core.chat(SaiRequest(input="good question"))

    real_generate = core.router.generate_request

    def failing(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("provider down")

    monkeypatch.setattr(core.router, "generate_request", failing)
    failed, _ = core.chat(SaiRequest(input="broken question"), thread_id=thread["id"])
    assert failed.status == "error"
    monkeypatch.setattr(core.router, "generate_request", real_generate)

    restarted = _core(tmp_path)
    seen = _record_sessions(restarted, monkeypatch)
    restarted.chat(SaiRequest(input="next question"), thread_id=thread["id"])

    assert len(seen["next question"]) == 2
    assert seen["next question"][0] == "good question"
    assert "broken question" not in seen["next question"]

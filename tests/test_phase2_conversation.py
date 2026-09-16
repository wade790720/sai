"""PHASE2-FOUNDATION-001 — persistent conversation + cognitive surfaces.

Restart is simulated the way every prior phase does it: drop the object
graph, construct fresh stores pointed at the same directories.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sai.core.event_bus import EventBus
from sai.runtime.conversation import TITLE_MAX_CHARS, ConversationStore, derive_title
from sai.runtime.core import SaiCore
from sai.runtime.integrity import RunIntegrityStore
from sai.runtime.memory import MemoryRecord, MemoryStore
from sai.runtime.outcome import OutcomeStore
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID
from sai.runtime.proposal import ProposalStore
from sai.runtime.review import SelfReviewStore
from sai.runtime.schema import SaiRequest
from sai.runtime.stream import RuntimeEventPublisher, RuntimeEventStore


def _dirs(tmp_path: Path) -> dict:
    return {
        "events": tmp_path / "events",
        "integrity": tmp_path / "integrity",
        "memory": tmp_path / "memory",
        "outcomes": tmp_path / "outcomes",
        "reviews": tmp_path / "reviews",
        "proposals": tmp_path / "proposals",
        "conversations": tmp_path / "conversations",
    }


def _build_core(dirs: dict, *, workspace_id: str = DEFAULT_WORKSPACE_ID) -> SaiCore:
    store = RuntimeEventStore(persist=True, persist_dir=dirs["events"])
    integrity = RunIntegrityStore(persist=True, persist_dir=dirs["integrity"])
    pub = RuntimeEventPublisher(bus=EventBus(), store=store, persist=True, integrity_store=integrity)
    return SaiCore(
        prefer_mock=True,
        development_mode=True,
        events=pub,
        persist_events=True,
        memory=MemoryStore(persist=True, persist_dir=dirs["memory"]),
        persist_memory=True,
        outcomes=OutcomeStore(persist=True, persist_dir=dirs["outcomes"]),
        persist_outcomes=True,
        reviews=SelfReviewStore(persist=True, persist_dir=dirs["reviews"]),
        persist_reviews=True,
        proposals=ProposalStore(persist=True, persist_dir=dirs["proposals"]),
        persist_proposals=True,
        conversations=ConversationStore(persist=True, persist_dir=dirs["conversations"]),
        persist_conversations=True,
        workspace_id=workspace_id,
    )


# 1/2/3. thread + messages persist, in order.
def test_thread_and_messages_persist_in_order(tmp_path: Path):
    dirs = _dirs(tmp_path)
    core = _build_core(dirs)
    _, thread = core.chat(SaiRequest(input="first"))
    core.chat(SaiRequest(input="second"), thread_id=thread["id"])

    reloaded = _build_core(dirs)
    detail = reloaded.get_thread(thread["id"])
    assert detail is not None
    roles = [m["role"] for m in detail["messages"]]
    assert roles == ["USER", "ASSISTANT", "USER", "ASSISTANT"]
    assert detail["messages"][0]["content"] == "first"
    assert detail["messages"][2]["content"] == "second"


# 4. assistant message links a run_id that resolves to provenance.
def test_assistant_message_links_run_id(tmp_path: Path):
    dirs = _dirs(tmp_path)
    core = _build_core(dirs)
    response, thread = core.chat(SaiRequest(input="hello"))

    detail = core.get_thread(thread["id"])
    assistant = [m for m in detail["messages"] if m["role"] == "ASSISTANT"][0]
    assert assistant["run_id"] == response.run_id

    summary = core.run_summary(assistant["run_id"])
    assert summary["run_id"] == response.run_id
    assert summary["history_integrity"]["status"] == "COMPLETE"


# 5. workspace isolation.
def test_workspace_isolation(tmp_path: Path):
    dirs = _dirs(tmp_path)
    core_a = _build_core(dirs, workspace_id="workspace.A")
    _, thread_a = core_a.chat(SaiRequest(input="private to A"))

    core_b = _build_core(dirs, workspace_id="workspace.B")
    assert core_b.list_threads() == []
    assert core_b.get_thread(thread_a["id"]) is None
    assert core_b.list_thread_messages(thread_a["id"]) is None
    with pytest.raises(KeyError):
        core_b.chat(SaiRequest(input="sneak in"), thread_id=thread_a["id"])


# 6/7. reopening rebuilds a bounded session; visible transcript may exceed it.
def test_reopen_rebuilds_bounded_session(tmp_path: Path):
    dirs = _dirs(tmp_path)
    core = _build_core(dirs)
    _, thread = core.chat(SaiRequest(input="turn 1"))
    for i in range(2, 10):
        core.chat(SaiRequest(input=f"turn {i}"), thread_id=thread["id"])

    visible = core.get_thread(thread["id"])["message_count"]
    assert visible == 18  # 9 exchanges

    reloaded = _build_core(dirs)
    assert reloaded.session.turn_count() == 0
    reloaded.open_thread(thread["id"])

    # Visible history is long; active model context stays bounded.
    assert reloaded.get_thread(thread["id"])["message_count"] == visible
    assert reloaded.session.turn_count() <= reloaded.session.max_turns
    assert reloaded.session.turn_count() > 0
    assert visible > reloaded.session.turn_count()


# 8. a new conversation does not delete long-term memory.
def test_new_conversation_keeps_long_term_memory(tmp_path: Path):
    dirs = _dirs(tmp_path)
    core = _build_core(dirs)
    core.memory.append(
        MemoryRecord(kind="CASE", workspace_id=core.workspace_id, title="kept", content="x")
    )
    core.personal_context.create(category="GOAL", title="goal", content="ship", workspace_id=core.workspace_id)
    core.chat(SaiRequest(input="hi"))

    before_memory = core.memory.count()
    before_context = len(core.personal_context.list_active(workspace_id=core.workspace_id))

    core.new_thread()

    assert core.session.turn_count() == 0
    assert core.memory.count() == before_memory
    assert len(core.personal_context.list_active(workspace_id=core.workspace_id)) == before_context


# 9/10. restart preserves transcript and provenance reachability.
def test_restart_preserves_transcript_and_provenance(tmp_path: Path):
    dirs = _dirs(tmp_path)
    core = _build_core(dirs)
    _, thread = core.chat(SaiRequest(input="alpha"))
    core.chat(SaiRequest(input="beta"), thread_id=thread["id"])

    reloaded = _build_core(dirs)
    detail = reloaded.get_thread(thread["id"])
    assert detail["message_count"] == 4
    run_ids = [m["run_id"] for m in detail["messages"] if m["run_id"]]
    assert len(run_ids) == 2
    for run_id in run_ids:
        assert reloaded.run_summary(run_id)["run_id"] == run_id
    # The session itself is deliberately not restored.
    assert reloaded.session.turn_count() == 0


# 11. incomplete run history stays visible as a warning signal.
def test_incomplete_history_surfaces_in_provenance(tmp_path: Path):
    dirs = _dirs(tmp_path)
    core = _build_core(dirs)
    _, thread = core.chat(SaiRequest(input="alpha"))
    detail = core.get_thread(thread["id"])
    run_id = [m["run_id"] for m in detail["messages"] if m["run_id"]][0]

    # Drop one event line so the run's history is genuinely incomplete.
    jsonl = next(dirs["events"].glob("*.jsonl"))
    lines = jsonl.read_text(encoding="utf-8").splitlines()
    kept = [ln for ln in lines if not (json.loads(ln)["run_id"] == run_id and json.loads(ln)["sequence"] == 2)]
    jsonl.write_text("\n".join(kept) + "\n", encoding="utf-8")

    reloaded = _build_core(dirs)
    summary = reloaded.run_summary(run_id)
    assert summary["history_integrity"]["status"] != "COMPLETE"
    assert summary["provenance_complete"] is False


# 12. no chain-of-thought or raw prompt scaffolding is stored in the transcript.
def test_transcript_stores_only_visible_turns(tmp_path: Path):
    dirs = _dirs(tmp_path)
    core = _build_core(dirs)
    core.personal_context.create(
        category="GOAL", title="secret goal", content="internal only", workspace_id=core.workspace_id
    )
    _, thread = core.chat(SaiRequest(input="what should I do"))

    raw = (dirs["conversations"] / "messages.jsonl").read_text(encoding="utf-8")
    # The assembled prompt (which embeds declared context) must never land here.
    assert "Declared Workspace context" not in raw
    assert "Recent conversation (bounded" not in raw
    stored_user = [m for m in core.get_thread(thread["id"])["messages"] if m["role"] == "USER"][0]
    assert stored_user["content"] == "what should I do"


# 13/14. home state seam is workspace safe and counts only.
def test_cognitive_home_state_is_workspace_safe(tmp_path: Path):
    dirs = _dirs(tmp_path)
    core_a = _build_core(dirs, workspace_id="workspace.A")
    core_a.memory.append(
        MemoryRecord(kind="PATTERN", workspace_id="workspace.A", title="p", content="c", status="CANDIDATE")
    )
    core_a.chat(SaiRequest(input="hello"))

    home_a = core_a.cognitive_home_state()
    assert home_a["workspace_id"] == "workspace.A"
    assert home_a["recent_learning"] == 1

    core_b = _build_core(dirs, workspace_id="workspace.B")
    home_b = core_b.cognitive_home_state()
    assert home_b["recent_learning"] == 0
    assert home_b["pending_proposals"] == 0
    assert home_b["active_thread_id"] is None

    blob = json.dumps(home_a)
    assert "hello" not in blob  # counts and refs only, never content


def test_thread_title_is_deterministic():
    assert derive_title("  hello   there ") == "hello there"
    assert derive_title("") == "New conversation"
    long = "x" * 200
    assert len(derive_title(long)) <= 60


def test_archive_thread_hides_from_active_list(tmp_path: Path):
    dirs = _dirs(tmp_path)
    core = _build_core(dirs)
    _, thread = core.chat(SaiRequest(input="to archive"))
    core.update_thread(thread["id"], status="ARCHIVED")

    assert [t["id"] for t in core.list_threads(status="ACTIVE")] == []
    assert [t["id"] for t in core.list_threads(status="ARCHIVED")] == [thread["id"]]
    # Still retrievable directly — archiving is not deletion.
    assert core.get_thread(thread["id"])["message_count"] == 2


def test_delete_thread_is_unreachable_and_clears_session(tmp_path: Path) -> None:
    """Delete is a tombstone, but it must be indistinguishable from absent."""
    dirs = _dirs(tmp_path)
    core = _build_core(dirs)
    _, thread = core.chat(SaiRequest(input="keep this one"))
    _, doomed = core.chat(SaiRequest(input="delete this one"))

    assert core.session.turn_count() > 0
    core.delete_thread(doomed["id"])

    listed = [t["id"] for t in core.list_threads()]
    assert doomed["id"] not in listed
    assert thread["id"] in listed

    # Every read path reports it as simply gone, and the model is no longer
    # carrying the deleted conversation in its bounded context.
    assert core.get_thread(doomed["id"]) is None
    assert core.open_thread(doomed["id"]) is None
    assert core.list_thread_messages(doomed["id"]) is None
    assert core.session.turn_count() == 0
    with pytest.raises(KeyError):
        core.chat(SaiRequest(input="still there?"), thread_id=doomed["id"])
    with pytest.raises(KeyError):
        core.delete_thread(doomed["id"])

    # And it survives a restart as deleted, rather than resurrecting.
    restarted = _build_core(dirs)
    assert restarted.get_thread(doomed["id"]) is None
    assert [t["id"] for t in restarted.list_threads()] == [thread["id"]]


def test_rename_thread_normalises_and_rejects_empty(tmp_path: Path) -> None:
    core = _build_core(_dirs(tmp_path))
    _, thread = core.chat(SaiRequest(input="original question"))

    renamed = core.update_thread(thread["id"], title="  Quarterly   review  ")
    assert renamed["title"] == "Quarterly review"

    long_title = "x" * 200
    assert len(core.update_thread(thread["id"], title=long_title)["title"]) == TITLE_MAX_CHARS

    with pytest.raises(ValueError):
        core.update_thread(thread["id"], title="   ")

    # Renaming must not disturb the transcript or its ordering.
    messages = core.list_thread_messages(thread["id"]) or []
    assert [m["role"] for m in messages] == ["USER", "ASSISTANT"]


def test_empty_threads_never_appear_in_history(tmp_path: Path) -> None:
    """A thread with no messages is not a conversation the user had.

    Anything that calls create_thread — the API, a retry, a stress test —
    must not be able to fill the history with identical "New conversation"
    rows. Only a first message makes a thread real.
    """
    core = _build_core(_dirs(tmp_path))

    for _ in range(5):
        core.conversations.create_thread(workspace_id=core.workspace_id)
    assert core.list_threads() == []

    # Diagnostics can still see them; the UI path cannot.
    assert len(core.list_threads(include_empty=True)) == 5

    _, thread = core.chat(SaiRequest(input="now it is a real conversation"))
    listed = core.list_threads()
    assert [t["id"] for t in listed] == [thread["id"]]
    assert listed[0]["message_count"] == 2

    # Filtering must not shrink a requested page below what is available.
    for i in range(4):
        core.chat(SaiRequest(input=f"another conversation {i}"))
    for _ in range(10):
        core.conversations.create_thread(workspace_id=core.workspace_id)
    page = core.list_threads(limit=3)
    assert len(page) == 3
    assert all(t["message_count"] > 0 for t in page)

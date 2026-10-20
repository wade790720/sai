"""CORE-APPEND-INTEGRITY-001 — a torn last line must not swallow the next record.

A crash mid-append leaves a last line with no b"\\n". A plain open("a") append
then joins the next record onto it, and the per-line reader drops the merged
line: an acknowledged record is gone after restart. Every canonical JSONL
writer now goes through sai.jsonl_store.append_jsonl_line, which ends a torn
tail before it writes. Everything here runs in the per-test SAI_ROOT sandbox.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any, Callable

import pytest

from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.knowledge.source_alias import HUMAN_SUPPLIED, SourceAliasStore
from sai.models.usage import UsageLedger
from sai.runtime.cognition_job import CognitionJobStore
from sai.runtime.conversation import ConversationStore, MessageRole
from sai.runtime.memory import MemoryRecord, MemoryRecordKind, MemoryStore
from sai.runtime.outcome import OutcomeRecord, OutcomeStore
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID, PersonalContextStore
from sai.runtime.proposal import AdjustmentProposal, ProposalStore
from sai.runtime.research import ResearchStore
from sai.runtime.review import SelfReviewRecord, SelfReviewStore
from sai.runtime.search import SearchBudget
from sai.runtime.stream import RuntimeEventStore

REPO = Path(__file__).resolve().parents[1]
A = b'{"id": "a", "v": 1}\n'
TORN = b'{"id": "b", "v": "\xe4\xb8'  # truncated multibyte UTF-8, no newline


def _ids(path: Path) -> list[str]:
    rows, _ = read_jsonl_safe(path)
    return [r["id"] for r in rows]


# -- the seam ---------------------------------------------------------------------


def test_torn_tail_then_append_keeps_both_neighbours(tmp_path: Path) -> None:
    f = tmp_path / "x.jsonl"
    f.write_bytes(A + b'{"id": "b", "v": 2')
    assert append_jsonl_line(f, json.dumps({"id": "c"})) is True
    raw = f.read_bytes()
    assert raw.startswith(A)  # A's bytes unchanged
    assert raw == A + b'{"id": "b", "v": 2' + b"\n" + b'{"id": "c"}\n'
    rows, stats = read_jsonl_safe(f)
    assert [r["id"] for r in rows] == ["a", "c"]
    assert stats["skipped_lines"] == 1


def test_valid_last_line_without_newline_is_kept(tmp_path: Path) -> None:
    f = tmp_path / "x.jsonl"
    f.write_bytes(A.rstrip(b"\n"))
    assert append_jsonl_line(f, '{"id": "c"}') is True
    assert _ids(f) == ["a", "c"]


def test_torn_malformed_utf8_tail_then_append(tmp_path: Path) -> None:
    f = tmp_path / "x.jsonl"
    f.write_bytes(A + TORN)
    append_jsonl_line(f, json.dumps({"id": "c", "t": "中文"}, ensure_ascii=False))
    assert f.read_bytes().startswith(A + TORN + b"\n")
    assert _ids(f) == ["a", "c"]


def test_clean_file_gets_no_repair_and_crlf_legacy_is_readable(tmp_path: Path) -> None:
    f = tmp_path / "x.jsonl"
    assert append_jsonl_line(f, '{"id": "a"}') is False  # new file
    assert append_jsonl_line(f, b'{"id": "b"}\n') is False
    assert f.read_bytes() == b'{"id": "a"}\n{"id": "b"}\n'
    legacy = tmp_path / "legacy.jsonl"
    legacy.write_bytes(b'{"id": "a"}\r\n{"id": "b"}\r\n')  # Windows text-mode writer
    append_jsonl_line(legacy, '{"id": "c"}')
    assert legacy.read_bytes().startswith(b'{"id": "a"}\r\n{"id": "b"}\r\n')
    assert _ids(legacy) == ["a", "b", "c"]


def test_multiline_record_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        append_jsonl_line(tmp_path / "x.jsonl", '{"a": 1}\n{"b": 2}')


def test_seam_concurrent_appends_are_whole_lines(tmp_path: Path) -> None:
    f = tmp_path / "x.jsonl"
    f.write_bytes(TORN)

    def worker(n: int) -> None:
        for i in range(50):
            append_jsonl_line(f, json.dumps({"id": f"{n}-{i}", "pad": "x" * 200}))

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    rows, stats = read_jsonl_safe(f)
    assert len(rows) == 400 and len({r["id"] for r in rows}) == 400
    assert stats["skipped_lines"] == 1  # only the original torn line


# -- failure injection --------------------------------------------------------------


def _memory_record(title: str) -> MemoryRecord:
    return MemoryRecord(kind=MemoryRecordKind.CASE.value, workspace_id=DEFAULT_WORKSPACE_ID,
                        title=title, content=title, status="OBSERVED")


class _FailingFile:
    """Wraps a real unbuffered file; fails at one boundary of the write."""

    def __init__(self, real: Any, fail_at: str) -> None:
        self._real, self._fail_at = real, fail_at

    def __enter__(self) -> "_FailingFile":
        return self

    def __exit__(self, *exc: Any) -> None:
        self._real.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    def write(self, data: bytes) -> int:
        if self._fail_at == "write":
            self._real.write(data[: len(data) // 2])  # a partial write, then the error (disk full)
            raise OSError("disk full")
        if self._fail_at == "short":
            return self._real.write(data[: len(data) // 2])  # the OS took only part of it
        return self._real.write(data)


@pytest.mark.parametrize("fail_at", ["open", "write", "short"])
def test_failed_append_is_honest_and_not_published(tmp_path: Path, monkeypatch, fail_at: str) -> None:
    store = MemoryStore(persist=True, persist_dir=tmp_path)
    store.append(_memory_record("kept"))
    real_open = Path.open

    def failing_open(self: Path, mode: str = "r", *a: Any, **k: Any) -> Any:
        if self.suffix == ".jsonl" and "a" in mode:
            if fail_at == "open":
                raise OSError("disk full")
            return _FailingFile(real_open(self, mode, *a, **k), fail_at)
        return real_open(self, mode, *a, **k)

    monkeypatch.setattr(Path, "open", failing_open)
    doomed = _memory_record("doomed")
    with pytest.raises(PersistenceError):
        store.append(doomed)
    monkeypatch.undo()
    assert store.get(doomed.id) is None  # not visible in RAM

    later = store.append(_memory_record("later"))  # a later append still recovers
    reloaded = MemoryStore(persist=True, persist_dir=tmp_path)
    titles = [r.title for r in reloaded.list_recent(100)]
    assert sorted(titles) == ["kept", "later"]
    assert reloaded.get(later.id) is not None


# -- real stores ----------------------------------------------------------------------


def test_memory_store_concurrent_appends(tmp_path: Path) -> None:
    store = MemoryStore(persist=True, persist_dir=tmp_path)

    def worker(n: int) -> None:
        for i in range(25):
            store.append(_memory_record(f"{n}-{i}"))

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    (path,) = list(tmp_path.rglob("*.jsonl"))
    rows, stats = read_jsonl_safe(path)
    assert len(rows) == 200 and stats["skipped_lines"] == 0
    assert len(MemoryStore(persist=True, persist_dir=tmp_path).list_recent(1000)) == 200


def test_conversation_store_concurrent_appends(tmp_path: Path) -> None:
    store = ConversationStore(persist=True, persist_dir=tmp_path)
    thread_id = store.create_thread(workspace_id=DEFAULT_WORKSPACE_ID, title="t").id

    def worker(n: int) -> None:
        for i in range(25):
            store.append_message(thread_id=thread_id, role=MessageRole.USER.value,
                                 content=f"{n}-{i}", workspace_id=DEFAULT_WORKSPACE_ID)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    reloaded = ConversationStore(persist=True, persist_dir=tmp_path)
    assert reloaded._load_stats["skipped_lines"] == 0
    msgs = reloaded.list_messages(thread_id, workspace_id=DEFAULT_WORKSPACE_ID)
    assert len({m.content for m in msgs}) == 200


# Each case: name -> (build, write(store, tag), tags visible after reload)
def _memory(d: Path):
    return (lambda: MemoryStore(persist=True, persist_dir=d),
            lambda s, tag: s.append(_memory_record(tag)),
            lambda s: {r.title for r in s.list_recent(1000)})


def _personal_context(d: Path):
    return (lambda: PersonalContextStore(persist=True, persist_dir=d),
            lambda s, tag: s.create(category="preference", title=tag, content=tag),
            lambda s: {i.title for i in s.list_active()})


def _review(d: Path):
    return (lambda: SelfReviewStore(persist=True, persist_dir=d),
            lambda s, tag: s.append(SelfReviewRecord(workspace_id=DEFAULT_WORKSPACE_ID, observation=tag)),
            lambda s: {r.observation for r in s.list_recent(1000)})


def _proposal(d: Path):
    return (lambda: ProposalStore(persist=True, persist_dir=d),
            lambda s, tag: s.append(AdjustmentProposal(workspace_id=DEFAULT_WORKSPACE_ID, observation=tag)),
            lambda s: {p.observation for p in s.list_recent(1000)})


def _conversation(d: Path):
    return (lambda: ConversationStore(persist=True, persist_dir=d),
            lambda s, tag: s.create_thread(workspace_id=DEFAULT_WORKSPACE_ID, title=tag),
            lambda s: {t.title for t in s.list_threads()})


def _cognition_job(d: Path):
    def write(s: CognitionJobStore, tag: str) -> None:
        s.enqueue(run_id=tag, thread_id="t", workspace_id=DEFAULT_WORKSPACE_ID, universe_id="u",
                  user_text=tag, assistant_text="")
    return (lambda: CognitionJobStore(persist=True, persist_dir=d), write,
            lambda s: {j.run_id for j in s.list_recent(limit=1000)})


def _research(d: Path):
    return (lambda: ResearchStore(persist=True, persist_dir=d),
            lambda s, tag: s.save({"research_run_id": tag, "workspace_id": DEFAULT_WORKSPACE_ID}),
            lambda s: {r["research_run_id"] for r in s.list(workspace_id=DEFAULT_WORKSPACE_ID, limit=1000)})


def _search_budget(d: Path):
    return (lambda: SearchBudget(d / "search.jsonl", monthly_limit=100, cost_per_search=1),
            lambda s, tag: s.reserve(tag),
            lambda s: {r["research_run_id"] for r in s._rows.values()})


def _usage(d: Path):
    return (lambda: UsageLedger(d / "usage.jsonl"),
            lambda s, tag: s.record("p", tag, {"input_tokens": 1, "output_tokens": 1}),
            lambda s: {r["model"] for r in s._rows})


def _source_alias(d: Path):
    return (lambda: SourceAliasStore(persist=True, persist_dir=d),
            lambda s, tag: s.add(workspace_id=DEFAULT_WORKSPACE_ID, source_id=f"source.{tag}", alias=tag,
                                 actor="owner", supplied_by=HUMAN_SUPPLIED),
            lambda s: {a.alias for a in s._history})


def _outcome(d: Path):
    return (lambda: OutcomeStore(persist=True, persist_dir=d),
            lambda s, tag: s.append(OutcomeRecord(run_id=tag, feedback=tag)),
            lambda s: {o.feedback for o in s.list_recent(1000)})


def _runtime_events(d: Path):
    from sai.runtime.events import RuntimeEvent

    def write(s: RuntimeEventStore, tag: str) -> None:
        s.append(RuntimeEvent(event_id=f"ev-{tag}", run_id=tag, event_type="core.request.received",
                              timestamp="2026-01-01T00:00:00+00:00", source="test", sequence=1))
    return (lambda: RuntimeEventStore(persist=True, persist_dir=d), write,
            lambda s: set(s.all_run_ids()))


STORE_CASES: dict[str, Callable[[Path], tuple]] = {
    "outcome": _outcome,
    "runtime_events": _runtime_events,
    "memory": _memory,
    "personal_context": _personal_context,
    "review": _review,
    "proposal": _proposal,
    "conversation": _conversation,
    "cognition_job": _cognition_job,
    "research": _research,
    "search_budget": _search_budget,
    "usage": _usage,
    "source_alias": _source_alias,
}


@pytest.mark.parametrize("name", sorted(STORE_CASES))
def test_store_recovers_after_torn_tail_and_restart(name: str, tmp_path: Path) -> None:
    build, write, visible = STORE_CASES[name](tmp_path)
    store = build()
    write(store, "first")
    files = sorted(tmp_path.rglob("*.jsonl"))
    assert files, "store wrote no JSONL file"
    before = {p: p.read_bytes() for p in files}
    for p in files:
        with p.open("ab") as fh:
            fh.write(TORN)  # crash mid-append on every file of the store
    write(store, "second")
    for p, raw in before.items():
        assert p.read_bytes().startswith(raw + TORN)  # history byte-identical
    reloaded = build()
    assert {"first", "second"} <= visible(reloaded)
    assert visible(reloaded) == visible(store)


def test_restart_sees_exactly_the_persisted_records(tmp_path: Path) -> None:
    store = MemoryStore(persist=True, persist_dir=tmp_path)
    ids = [store.append(_memory_record(f"r{i}")).id for i in range(5)]
    assert [r.id for r in MemoryStore(persist=True, persist_dir=tmp_path).list_recent(100)][::-1] == ids


# -- coverage guard -------------------------------------------------------------------

MIGRATED = [
    "sai/attachments/store.py", "sai/cognition/candidates.py", "sai/cognition/collection.py",
    "sai/cognition/growth.py", "sai/knowledge/source_alias.py", "sai/models/usage.py",
    "sai/runtime/cognition_job.py", "sai/runtime/conversation.py", "sai/runtime/domain_candidate.py",
    "sai/runtime/domain_placement.py", "sai/runtime/domain_signal.py", "sai/runtime/integrity.py",
    "sai/runtime/memory.py", "sai/runtime/personal_context.py", "sai/runtime/proposal.py",
    "sai/runtime/read_now.py", "sai/runtime/research.py", "sai/runtime/review.py",
    "sai/runtime/search.py", "sai/runtime/world_reset.py",
    "sai/runtime/outcome.py", "sai/runtime/stream.py",  # Lead, after W1 (shared-file serialization)
]


@pytest.mark.parametrize("rel", MIGRATED)
def test_migrated_writers_use_the_seam(rel: str) -> None:
    src = (REPO / rel).read_text(encoding="utf-8")
    assert "append_jsonl_line(" in src
    assert not re.search(r"""open\(\s*["']a[b+]*["']""", src), f"{rel} has a raw append"

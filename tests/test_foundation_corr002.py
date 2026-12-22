"""FOUNDATION-CORR-002: Durable Runtime History Integrity Across Restart.

Restart is simulated the same way FOUNDATION-CORR-001 does: drop the object
graph, construct fresh RuntimeEventStore/RunIntegrityStore/Publisher pointed
at the same directories. A "missing" event is simulated by running a real
clean SaiCore.handle() to completion (so every event/finalization write
genuinely succeeds first), then editing the resulting JSONL on disk to
remove specific lines, the most direct, deterministic way to reproduce
"this exact line failed to persist" without needing to inject a mid-stream
disk failure into a live run.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from sai.core.event_bus import EventBus
from sai.runtime.core import SaiCore
from sai.runtime.integrity import (
    HistoryIntegrityStatus,
    RunIntegrityRecord,
    RunIntegrityStore,
    derive_history_integrity,
)
from sai.runtime.schema import SaiRequest
from sai.runtime.stream import RuntimeEventPublisher, RuntimeEventStore


def _block_directory(path: Path) -> None:
    if path.exists():
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    path.write_text("not a directory", encoding="utf-8")


def _run_clean(tmp_path: Path, *, prefer_mock: bool = True):
    events_dir = tmp_path / "events"
    integrity_dir = tmp_path / "integrity"
    store = RuntimeEventStore(persist=True, persist_dir=events_dir)
    integrity_store = RunIntegrityStore(persist=True, persist_dir=integrity_dir)
    pub = RuntimeEventPublisher(bus=EventBus(), store=store, persist=True, integrity_store=integrity_store)
    core = SaiCore(prefer_mock=prefer_mock, development_mode=True, events=pub, persist_events=True)
    resp = core.handle(SaiRequest(input="hello"))
    return resp.run_id, events_dir, integrity_dir, pub


def _reload(events_dir: Path, integrity_dir: Path) -> RuntimeEventPublisher:
    store = RuntimeEventStore(persist=True, persist_dir=events_dir)
    integrity_store = RunIntegrityStore(persist=True, persist_dir=integrity_dir)
    return RuntimeEventPublisher(bus=EventBus(), store=store, persist=True, integrity_store=integrity_store)


def _rewrite_events_keeping_sequences(events_dir: Path, run_id: str, keep_seqs: set[int]) -> None:
    jsonl_file = next(events_dir.glob("*.jsonl"))
    lines = jsonl_file.read_text(encoding="utf-8").splitlines()
    kept = []
    for line in lines:
        row = json.loads(line)
        if row["run_id"] == run_id and row["sequence"] not in keep_seqs:
            continue
        kept.append(line)
    jsonl_file.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")


def _delete_integrity_records(integrity_dir: Path) -> None:
    shutil.rmtree(integrity_dir)


def test_clean_finalized_run_reloads_complete(tmp_path: Path):
    run_id, events_dir, integrity_dir, pub = _run_clean(tmp_path)
    live = pub.history_integrity(run_id)
    assert live["status"] == "COMPLETE"

    reloaded = _reload(events_dir, integrity_dir)
    result = reloaded.history_integrity(run_id)
    assert result["status"] == "COMPLETE"
    assert result["durable"] is True
    assert result["missing_sequence_ranges"] == []
    assert result["expected_event_count"] == result["persisted_event_count"]


def test_middle_event_missing_is_incomplete(tmp_path: Path):
    run_id, events_dir, integrity_dir, pub = _run_clean(tmp_path)
    all_seqs = {e.sequence for e in pub.get_events_for_run(run_id)}
    middle = sorted(all_seqs)[len(all_seqs) // 2]
    _rewrite_events_keeping_sequences(events_dir, run_id, all_seqs - {middle})

    reloaded = _reload(events_dir, integrity_dir)
    result = reloaded.history_integrity(run_id)
    assert result["status"] == "INCOMPLETE"
    assert [middle, middle] in result["missing_sequence_ranges"]


def test_work_counterexample_1_3_survives_restart_incomplete(tmp_path: Path):
    run_id, events_dir, integrity_dir, pub = _run_clean(tmp_path)
    _rewrite_events_keeping_sequences(events_dir, run_id, {1, 3})

    reloaded = _reload(events_dir, integrity_dir)
    result = reloaded.history_integrity(run_id)
    assert result["status"] == "INCOMPLETE"
    assert [2, 2] in result["missing_sequence_ranges"]
    assert result["persisted_event_count"] == 2

    summary = reloaded.run_summary(run_id)
    assert summary["history_integrity"]["status"] == "INCOMPLETE"
    assert summary["provenance_complete"] is False


def test_missing_range_reported_correctly():
    from sai.runtime.events import RuntimeEvent

    def ev(seq):
        return RuntimeEvent(
            event_id=f"evt_{seq}", run_id="r1", event_type="core.run.completed",
            timestamp="t", source="s", sequence=seq,
        )

    result = derive_history_integrity(
        events=[ev(1), ev(2), ev(5), ev(6)],
        write_errors=0,
        integrity_record=RunIntegrityRecord(run_id="r1", expected_event_count=6, expected_max_sequence=6),
    )
    assert result["missing_sequence_ranges"] == [[3, 4]]
    assert result["status"] == "INCOMPLETE"


def test_tail_loss_cannot_become_complete(tmp_path: Path):
    run_id, events_dir, integrity_dir, pub = _run_clean(tmp_path)
    _rewrite_events_keeping_sequences(events_dir, run_id, {1})

    reloaded = _reload(events_dir, integrity_dir)
    result = reloaded.history_integrity(run_id)
    assert result["status"] != "COMPLETE"
    assert result["status"] in {"INCOMPLETE", "UNKNOWN"}


def test_legacy_contiguous_run_without_manifest_is_unknown(tmp_path: Path):
    run_id, events_dir, integrity_dir, pub = _run_clean(tmp_path)
    _delete_integrity_records(integrity_dir)

    reloaded = _reload(events_dir, integrity_dir)
    result = reloaded.history_integrity(run_id)
    assert result["status"] == "UNKNOWN"
    assert result["finalized"] is False
    assert result["missing_sequence_ranges"] == []


def test_legacy_run_with_gap_is_incomplete(tmp_path: Path):
    run_id, events_dir, integrity_dir, pub = _run_clean(tmp_path)
    all_seqs = {e.sequence for e in pub.get_events_for_run(run_id)}
    _rewrite_events_keeping_sequences(events_dir, run_id, all_seqs - {2})
    _delete_integrity_records(integrity_dir)

    reloaded = _reload(events_dir, integrity_dir)
    result = reloaded.history_integrity(run_id)
    assert result["status"] == "INCOMPLETE"
    assert [2, 2] in result["missing_sequence_ranges"]


def test_integrity_finalization_write_failure_not_complete(tmp_path: Path):
    events_dir = tmp_path / "events"
    integrity_dir = tmp_path / "integrity"
    integrity_store = RunIntegrityStore(persist=True, persist_dir=integrity_dir)
    _block_directory(integrity_dir)

    store = RuntimeEventStore(persist=True, persist_dir=events_dir)
    pub = RuntimeEventPublisher(bus=EventBus(), store=store, persist=True, integrity_store=integrity_store)
    core = SaiCore(prefer_mock=True, development_mode=True, events=pub, persist_events=True)
    resp = core.handle(SaiRequest(input="hello"))

    live = pub.history_integrity(resp.run_id)
    assert live["status"] != "COMPLETE"
    assert live["finalized"] is False

    reloaded_events = RuntimeEventStore(persist=True, persist_dir=events_dir)
    reloaded_integrity = RunIntegrityStore(persist=True, persist_dir=tmp_path / "integrity_reloaded")
    reloaded_pub = RuntimeEventPublisher(
        bus=EventBus(), store=reloaded_events, persist=True, integrity_store=reloaded_integrity
    )
    result = reloaded_pub.history_integrity(resp.run_id)
    assert result["status"] == "UNKNOWN"


def test_execution_ok_but_history_incomplete_coexist(tmp_path: Path):
    run_id, events_dir, integrity_dir, pub = _run_clean(tmp_path)
    finished = pub.run_summary(run_id)["final_status"]
    assert finished in ("ok", "degraded")
    all_seqs = {e.sequence for e in pub.get_events_for_run(run_id)}
    middle = sorted(all_seqs)[len(all_seqs) // 2]
    _rewrite_events_keeping_sequences(events_dir, run_id, all_seqs - {middle})

    reloaded = _reload(events_dir, integrity_dir)
    summary = reloaded.run_summary(run_id)
    assert summary["final_status"] == finished
    assert summary["history_integrity"]["status"] == "INCOMPLETE"


def test_execution_degraded_but_history_complete_coexist(tmp_path: Path):
    events_dir = tmp_path / "events"
    integrity_dir = tmp_path / "integrity"
    store = RuntimeEventStore(persist=True, persist_dir=events_dir)
    integrity_store = RunIntegrityStore(persist=True, persist_dir=integrity_dir)
    pub = RuntimeEventPublisher(bus=EventBus(), store=store, persist=True, integrity_store=integrity_store)
    core = SaiCore(prefer_mock=True, development_mode=True, events=pub, persist_events=True)
    resp = core.handle(SaiRequest(input="hello"))
    assert resp.development_fallback is True

    reloaded = _reload(events_dir, integrity_dir)
    summary = reloaded.run_summary(resp.run_id)
    assert summary["final_status"] == "degraded"
    assert summary["history_integrity"]["status"] == "COMPLETE"


def test_duplicate_raw_row_counts_once_for_integrity(tmp_path: Path):
    run_id, events_dir, integrity_dir, pub = _run_clean(tmp_path)
    jsonl_file = next(events_dir.glob("*.jsonl"))
    lines = jsonl_file.read_text(encoding="utf-8").splitlines()
    with jsonl_file.open("a", encoding="utf-8") as f:
        f.write(lines[0] + "\n")

    reloaded = _reload(events_dir, integrity_dir)
    result = reloaded.history_integrity(run_id)
    assert result["status"] == "COMPLETE"
    assert result["persisted_event_count"] == result["expected_event_count"]


def test_empty_provenance_with_incomplete_history_is_non_authoritative(tmp_path: Path):
    run_id, events_dir, integrity_dir, pub = _run_clean(tmp_path)
    _rewrite_events_keeping_sequences(events_dir, run_id, {1})

    reloaded = _reload(events_dir, integrity_dir)
    summary = reloaded.run_summary(run_id)
    assert summary["personal_context_used"] == []
    assert summary["knowledge_used"] == []
    assert summary["history_integrity"]["status"] != "COMPLETE"
    assert summary["provenance_complete"] is False


def test_integrity_record_has_no_sensitive_payload(tmp_path: Path):
    run_id, events_dir, integrity_dir, pub = _run_clean(tmp_path)
    jsonl_file = next((tmp_path / "integrity").glob("*.jsonl"))
    blob = jsonl_file.read_text(encoding="utf-8")
    row = json.loads(blob.splitlines()[0])
    assert set(row.keys()) == {
        "run_id", "finalized_at", "expected_event_count", "expected_max_sequence",
        "persistence_write_errors", "persistence_degraded", "schema_version",
    }
    assert "hello" not in blob


def test_a_run_id_used_again_after_a_restart_keeps_counting(tmp_path: Path):
    dirs = tmp_path / "events", tmp_path / "integrity"
    before = _reload(*dirs)
    before.emit(run_id="job:refine:s1", event_type="job.finished", status="failed")
    before.emit(run_id="job:refine:s1", event_type="job.finished", status="failed2")

    restarted = _reload(*dirs)
    restarted.emit(run_id="job:refine:s1", event_type="job.finished", status="done")
    restarted.emit(run_id="job:refine:s2", event_type="job.finished", status="first")

    history = _reload(*dirs)
    assert [(e.sequence, e.status) for e in history.get_events_for_run("job:refine:s1")] == [
        (1, "failed"),
        (2, "failed2"),
        (3, "done"),
    ]
    assert [e.sequence for e in history.get_events_for_run("job:refine:s2")] == [1]


def test_rows_with_repeated_numbers_load_in_time_order(tmp_path: Path):
    events_dir = tmp_path / "events"
    events_dir.mkdir()
    written = [(1, "failed", "10:00:00"), (2, "failed2", "11:00:00"), (1, "done", "12:00:00")]
    with (events_dir / "2026-12-01.jsonl").open("w", encoding="utf-8") as f:
        for n, status, at in written:
            f.write(
                json.dumps(
                    {
                        "event_id": f"evt_{status}",
                        "run_id": "job:refine:s1",
                        "event_type": "job.finished",
                        "timestamp": f"2026-12-01T{at}+00:00",
                        "source": "sai.runtime",
                        "sequence": n,
                        "status": status,
                    }
                )
                + "\n"
            )

    pub = _reload(events_dir, tmp_path / "integrity")
    assert [e.status for e in pub.get_events_for_run("job:refine:s1")] == ["failed", "failed2", "done"]
    assert pub.emit(run_id="job:refine:s1", event_type="job.finished").sequence == 3

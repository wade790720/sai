"""MVP-001 — Persistent Runtime History & Minimal Memory Foundation.

Restart is simulated the same way test_jsonl_persist_optional (RUNTIME-003)
already does: construct a fresh store/publisher/core pointed at the same
tmp_path. That is a faithful "process restart" test for a JSONL-backed
store — the object graph is dropped and rebuilt purely from disk.
"""

from __future__ import annotations

import json
from pathlib import Path

from sai.core.event_bus import EventBus
from sai.runtime.core import SaiCore
from sai.runtime.events import RuntimeEventType
from sai.runtime.memory import MemoryRecord, MemoryRecordKind, MemoryStore
from sai.runtime.schema import SaiRequest
from sai.runtime.stream import RuntimeEventPublisher, RuntimeEventStore


def _core_with_persist(tmp_path: Path) -> SaiCore:
    store = RuntimeEventStore(persist=True, persist_dir=tmp_path)
    pub = RuntimeEventPublisher(bus=EventBus(), store=store, persist=True)
    return SaiCore(prefer_mock=True, development_mode=True, events=pub, persist_events=True)


# 1. RuntimeEvent persists.
def test_runtime_event_persists(tmp_path: Path):
    core = _core_with_persist(tmp_path)
    resp = core.handle(SaiRequest(input="hello"))
    files = list(tmp_path.glob("*.jsonl"))
    assert files
    text = files[0].read_text(encoding="utf-8")
    assert resp.run_id in text


# 2. Restart/load restores event.
def test_restart_restores_events(tmp_path: Path):
    core = _core_with_persist(tmp_path)
    core.handle(SaiRequest(input="before restart"))

    # --- simulate process restart: fresh object graph, same disk dir ---
    reloaded_store = RuntimeEventStore(persist=True, persist_dir=tmp_path)
    assert reloaded_store.recent(50)
    assert reloaded_store.stats()["loaded_events"] > 0


# 3. Multiple events restore in sequence order.
def test_restart_preserves_sequence_order(tmp_path: Path):
    core = _core_with_persist(tmp_path)
    resp = core.handle(SaiRequest(input="ordering check"))

    reloaded_store = RuntimeEventStore(persist=True, persist_dir=tmp_path)
    events = reloaded_store.get_events_for_run(resp.run_id)
    seqs = [e.sequence for e in events]
    assert seqs == sorted(seqs)
    assert seqs == list(range(1, len(seqs) + 1))


# 4. get_events_for_run works after reload.
def test_get_events_for_run_after_reload(tmp_path: Path):
    core = _core_with_persist(tmp_path)
    resp = core.handle(SaiRequest(input="reload lookup"))

    reloaded_pub = RuntimeEventPublisher(
        bus=EventBus(), store=RuntimeEventStore(persist=True, persist_dir=tmp_path), persist=True
    )
    events = reloaded_pub.get_events_for_run(resp.run_id)
    assert events
    assert all(e.run_id == resp.run_id for e in events)
    assert events[0].event_type == RuntimeEventType.CORE_REQUEST_RECEIVED.value


# 5. run summary works after reload.
def test_run_summary_after_reload(tmp_path: Path):
    core = _core_with_persist(tmp_path)
    resp = core.handle(SaiRequest(input="summary after reload"))

    reloaded_pub = RuntimeEventPublisher(
        bus=EventBus(), store=RuntimeEventStore(persist=True, persist_dir=tmp_path), persist=True
    )
    summary = reloaded_pub.run_summary(resp.run_id)
    assert summary["run_id"] == resp.run_id
    assert summary["event_count"] > 0
    assert summary["started_at"] is not None
    assert summary["completed_at"] is not None
    # mock/dev-fallback runs are genuinely degraded — must not be reported "ok"
    assert summary["final_status"] == "degraded"
    assert summary["degraded"] is True
    assert summary["request_id"] == resp.run.request_id


# 6. multiple runs remain separated.
def test_multiple_runs_remain_separated_after_reload(tmp_path: Path):
    core = _core_with_persist(tmp_path)
    r1 = core.handle(SaiRequest(input="run one"))
    r2 = core.handle(SaiRequest(input="run two"))

    reloaded_store = RuntimeEventStore(persist=True, persist_dir=tmp_path)
    e1 = reloaded_store.get_events_for_run(r1.run_id)
    e2 = reloaded_store.get_events_for_run(r2.run_id)
    assert e1 and e2
    assert all(e.run_id == r1.run_id for e in e1)
    assert all(e.run_id == r2.run_id for e in e2)
    assert {e.sequence for e in e1} == set(range(1, len(e1) + 1))
    assert {e.sequence for e in e2} == set(range(1, len(e2) + 1))


# 7. malformed JSONL line does not crash startup.
def test_malformed_line_does_not_crash_startup(tmp_path: Path):
    core = _core_with_persist(tmp_path)
    core.handle(SaiRequest(input="good line"))
    jsonl_file = next(tmp_path.glob("*.jsonl"))
    with jsonl_file.open("a", encoding="utf-8") as f:
        f.write("{not valid json at all\n")
        f.write("\n")  # blank line must also be tolerated

    reloaded_store = RuntimeEventStore(persist=True, persist_dir=tmp_path)  # must not raise
    assert reloaded_store.stats()["loaded_events"] > 0


# 8. corrupt event is skipped/reported safely.
def test_corrupt_line_is_skipped_and_reported(tmp_path: Path):
    core = _core_with_persist(tmp_path)
    core.handle(SaiRequest(input="good line"))
    jsonl_file = next(tmp_path.glob("*.jsonl"))
    with jsonl_file.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"not_a_runtime_event": True}) + "\n")  # valid JSON, missing required fields
        f.write("{broken\n")  # invalid JSON

    reloaded_store = RuntimeEventStore(persist=True, persist_dir=tmp_path)
    stats = reloaded_store.stats()
    assert stats["skipped_lines"] >= 2
    assert stats["loaded_events"] > 0  # the good lines still loaded


# 9. secret-like metadata remains scrubbed (through persist + reload).
def test_secret_like_metadata_scrubbed_after_reload(tmp_path: Path):
    core = _core_with_persist(tmp_path)
    resp = core.handle(SaiRequest(input="secret sk-ant-abcdefghijklmnop"))

    jsonl_file = next(tmp_path.glob("*.jsonl"))
    assert "sk-ant-abcdefghijklmnop" not in jsonl_file.read_text(encoding="utf-8")

    reloaded_store = RuntimeEventStore(persist=True, persist_dir=tmp_path)
    events = reloaded_store.get_events_for_run(resp.run_id)
    blob = json.dumps([e.to_safe_dict() for e in events])
    assert "sk-ant-abcdefghijklmnop" not in blob


# 10. recent runs endpoint returns compact summaries.
def test_list_runs_returns_compact_summaries(tmp_path: Path):
    core = _core_with_persist(tmp_path)
    r1 = core.handle(SaiRequest(input="first"))
    r2 = core.handle(SaiRequest(input="second"))

    runs = core.list_runs(limit=10)
    run_ids = {r["run_id"] for r in runs}
    assert {r1.run_id, r2.run_id}.issubset(run_ids)
    for r in runs:
        assert "event_sequence" in r  # type names only
        assert "event_count" in r
        assert "safe_metadata" not in json.dumps(r)  # no raw per-event payloads


# --- Memory Record contract -------------------------------------------------


# 11 / 12 / 13. CASE / PATTERN / PROCEDURE persist and reload.
def test_memory_records_persist_and_reload_all_kinds(tmp_path: Path):
    store = MemoryStore(persist=True, persist_dir=tmp_path)
    case = store.append(MemoryRecord(kind=MemoryRecordKind.CASE.value, title="A case", content="c"))
    pattern = store.append(MemoryRecord(kind=MemoryRecordKind.PATTERN.value, title="A pattern", content="p"))
    procedure = store.append(MemoryRecord(kind=MemoryRecordKind.PROCEDURE.value, title="A procedure", content="pr"))

    reloaded = MemoryStore(persist=True, persist_dir=tmp_path)
    assert reloaded.get(case.id) is not None
    assert reloaded.get(case.id).kind == "CASE"
    assert reloaded.get(pattern.id).kind == "PATTERN"
    assert reloaded.get(procedure.id).kind == "PROCEDURE"
    assert reloaded.count() == 3


# 14. memory filter by kind works.
def test_memory_filter_by_kind(tmp_path: Path):
    store = MemoryStore(persist=True, persist_dir=tmp_path)
    store.append(MemoryRecord(kind=MemoryRecordKind.CASE.value, title="c1", content="x"))
    store.append(MemoryRecord(kind=MemoryRecordKind.CASE.value, title="c2", content="x"))
    store.append(MemoryRecord(kind=MemoryRecordKind.PATTERN.value, title="p1", content="x"))

    reloaded = MemoryStore(persist=True, persist_dir=tmp_path)
    cases = reloaded.list_by_kind("CASE")
    patterns = reloaded.list_by_kind("PATTERN")
    assert len(cases) == 2
    assert len(patterns) == 1
    assert all(r.kind == "CASE" for r in cases)


def test_memory_malformed_line_is_skipped_safely(tmp_path: Path):
    store = MemoryStore(persist=True, persist_dir=tmp_path)
    store.append(MemoryRecord(kind=MemoryRecordKind.CASE.value, title="good", content="x"))
    (tmp_path / "records.jsonl").open("a", encoding="utf-8").write("{not json\n")

    reloaded = MemoryStore(persist=True, persist_dir=tmp_path)  # must not raise
    assert reloaded.count() == 1
    assert reloaded.stats()["skipped_lines"] >= 1


# 15. conversation session is NOT automatically persisted as MemoryRecord.
def test_conversation_session_not_auto_persisted_as_memory(tmp_path: Path):
    memory_dir = tmp_path / "memory"
    memory_store = MemoryStore(persist=True, persist_dir=memory_dir)
    core = SaiCore(prefer_mock=True, development_mode=True, memory=memory_store)

    core.handle(SaiRequest(input="hello"))
    core.handle(SaiRequest(input="how are you"))

    assert core.session.turn_count() > 0  # conversation session did get turns
    assert memory_store.count() == 0  # but nothing auto-flowed into MemoryRecord


# 16. existing RUNTIME-002/003 tests remain passing — see full-suite run in the
# completion report; this file does not re-import them to avoid coupling.


# --- HTTP surface: GET /v1/runs ---------------------------------------------


def test_http_runs_endpoint_compact(tmp_path: Path):
    from http.server import ThreadingHTTPServer
    from threading import Thread
    import time
    import urllib.request

    import sai.runtime.server as srv

    store = RuntimeEventStore(persist=True, persist_dir=tmp_path)
    pub = RuntimeEventPublisher(bus=EventBus(), store=store, persist=True)
    srv._CORE = SaiCore(
        prefer_mock=True,
        development_mode=True,
        events=pub,
        persist_events=True,
        memory=MemoryStore(persist=True, persist_dir=tmp_path / "memory"),
    )
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    Thread(target=httpd.serve_forever, daemon=True).start()
    time.sleep(0.15)
    try:
        req = urllib.request.Request(
            f"{base}/v1/chat",
            data=json.dumps({"input": "hello"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as r:
            json.loads(r.read().decode())

        with urllib.request.urlopen(f"{base}/v1/runs?limit=5") as r:
            data = json.loads(r.read().decode())
    finally:
        httpd.shutdown()

    assert data["ok"] is True
    assert data["count"] >= 1
    assert "runs" in data
    assert "event_sequence" in data["runs"][0]
    assert "safe_metadata" not in json.dumps(data)

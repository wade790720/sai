"""PR #5 P1 regressions: isolated HTTP/store races and prefix scan work."""
import threading

import pytest

from sai.runtime import citations, world_reset
from sai.runtime.personal_context import PersonalContextStore
from tests.test_world_001e1 import stores, service  # noqa: F401
from tests.test_reset_context_workspace import _core, _serve
from tests.test_runtime_settings_002 import _post


@pytest.mark.parametrize("operation", ["reset", "restore"])
@pytest.mark.parametrize("writer", ["http", "other_workspace", "append"])
def test_create_serializes_with_replace_and_reload(stores, service, monkeypatch, tmp_path, operation, writer):
    pc = stores["pc"]
    snapshot = service.snapshot(actor="test", action="manual")
    core = _core(tmp_path / "http")
    core.personal_context = pc
    httpd, base = _serve(monkeypatch, core)
    attempted, finished = threading.Event(), threading.Event()
    real_lock, real_replace = pc._write, world_reset._atomic_replace
    results, errors, racers = [], [], []
    owner = threading.current_thread()

    class ObservedLock:
        def __enter__(self):
            if threading.current_thread() is not owner:
                attempted.set()
            return real_lock.__enter__()

        def __exit__(self, *args):
            return real_lock.__exit__(*args)

    monkeypatch.setattr(pc, "_write", ObservedLock())

    def write():
        try:
            if writer == "http":
                status, body = _post(base + "/v1/context", {"title": "late", "content": "tea"})
                assert status == 200 and body["ok"]
                results.append(body["item"]["id"])
            elif writer == "append":
                from sai.runtime.personal_context import PersonalContextItem
                item = PersonalContextItem(workspace_id=core.workspace_id, category="PREFERENCE",
                                           title="late", content="tea")
                results.append(pc._append_and_index(item).id)
            else:
                results.append(pc.create(category="PREFERENCE", title="late", content="tea",
                                         workspace_id="workspace.other").id)
        except Exception as exc:
            errors.append(exc)
        finally:
            finished.set()

    def before_replace(path, text):
        if not racers:
            racer = threading.Thread(target=write, daemon=True)
            racers.append(racer)
            racer.start()
            # We are after reset's reads and before replacement, holding _write.
            assert attempted.wait(3), f"writer bypassed the shared write lock: {errors!r}"
            assert not finished.wait(0.05), "write completed inside replace window"
        real_replace(path, text)

    monkeypatch.setattr(world_reset, "_atomic_replace", before_replace)
    try:
        if operation == "reset":
            service.reset(actor="test", confirm=world_reset.RESET_CONFIRM_VALUE)
        else:
            service.restore(actor="test", snapshot_id=snapshot.snapshot_id)
    finally:
        for racer in racers:
            racer.join(5)
        httpd.shutdown()
        httpd.server_close()
    assert finished.is_set() and not errors, errors
    assert len(results) == 1
    item_id = results[0]
    assert pc.get(item_id) is not None
    restarted = PersonalContextStore(persist=True, persist_dir=pc.file_path().parent)
    assert restarted.get(item_id) is not None
    if writer == "other_workspace":
        assert restarted.get(item_id).workspace_id == "workspace.other"


def test_repeated_marker_prefix_has_linear_column_work(monkeypatch):
    original = citations._cols
    work = 0

    def measured(text, col=0):
        nonlocal work
        work += len(text)
        return original(text, col)

    monkeypatch.setattr(citations, "_cols", measured)
    counts = []
    for n in (500, 1000, 2000):
        work = 0
        text = "1. " * n + "`x[1]`"
        assert [text[a:b] for a, b in citations.code_spans(text)] == ["`x[1]`"]
        counts.append(work)
    assert all(count > 0 for count in counts), counts
    assert counts[-1] <= 5 * counts[0], counts

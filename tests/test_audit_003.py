"""AUDIT-003 — a failed write must not become a delete.

Two regressions from the 2026-10-30 audit (findings 4 and 5). Each test
fails on the pre-fix code for the reason the ticket names. Temp directories
only; no real data/.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.world_reset import WorldResetError
from tests.test_world_001e1 import _seed_world_data, service, stores  # noqa: F401


def test_unreadable_capture_aborts_snapshot_without_a_directory(service, stores, monkeypatch) -> None:
    """Finding 4: an OSError while reading a live file aborts the snapshot.

    The pre-fix reader turns that error into an empty string, so snapshot()
    succeeds and a later restore would write the empty file over the live one.
    """
    _seed_world_data(stores)
    target = stores["pc"].file_path()
    assert target.exists() and target.read_text(encoding="utf-8").strip()
    real_open = Path.open

    def locked(self: Path, *args: object, **kwargs: object):
        if Path(self).resolve() == target.resolve():
            raise OSError("indexer lock")
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", locked)
    with pytest.raises(WorldResetError):
        service.snapshot(actor="tester")
    assert not service._snapshot_root.exists()


def test_update_supersede_create_failure_keeps_the_old_item_active(tmp_path: Path, monkeypatch) -> None:
    """Finding 5: if creating the new row fails, the old row stays active.

    The pre-fix order archives first. A failure on create then leaves only
    the archived row, which is a delete.
    """
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    item = store.create(category="PROJECT", title="keep", content="OLD-SECRET")

    def fail_create(*_args: object, **_kwargs: object):
        raise OSError("disk full")

    monkeypatch.setattr(store, "create", fail_create)
    with pytest.raises(OSError):
        store.update_supersede(item.id, content="NEW-SECRET")

    store.reload_from_disk()
    current = store.get(item.id)
    assert current is not None
    assert current.status == "active"
    assert current.content == "OLD-SECRET"

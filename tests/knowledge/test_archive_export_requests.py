"""When the archive folder is brought in line after a write: at once, or on the background worker."""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from sai.knowledge import archive_export as archive_module
from sai.knowledge.archive_export import ArchiveExport
from sai.knowledge.ingestion.stored import CollectionBusy
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.domain_placement import DomainPlacementStore
from tests.knowledge.test_archive_export import WS, _core_with_source, _files, _region, _settle, _source
from tests.knowledge.test_sai683_import_edges import _held_by_another_program
from tests.knowledge.test_sai_705_personal_reimport import GOAL, NOTE, OTHER
from tests.knowledge.test_sai_712_personal_always_leaves import _active, _start


def test_a_region_rename_alone_updates_the_folder(tmp_path: Path):
    core, export, region = _core_with_source(tmp_path)
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    assert _files(root) == {"舊名/a.txt": b"aaa"}
    core.domain_candidates.rename(region, workspace_id=WS, new_label="新名")
    _settle(export)
    assert _files(root) == {"新名/a.txt": b"aaa"}
    core.domain_candidates.set_display_name(region, workspace_id=WS, name="顯示名")
    _settle(export)
    assert _files(root) == {"顯示名/a.txt": b"aaa"}


def test_attach_detach_and_reject_outside_the_library_update_the_folder(tmp_path: Path):
    core, export, region = _core_with_source(tmp_path)
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    other = _region(core.library, "別區")
    placement = core.domain_placements.attach(workspace_id=WS, knowledge_ref="s-a", domain_ref=other)
    _settle(export)
    assert _files(root) == {"別區/a.txt": b"aaa"}
    core.domain_placements.detach(placement.id)
    _settle(export)
    assert _files(root) == {"舊名/a.txt": b"aaa"}
    core.domain_candidates.reject(region, workspace_id=WS)
    _settle(export)
    assert _files(root) == {f"{archive_module.UNPLACED}/a.txt": b"aaa"}


def _two_imports(tmp_path: Path):
    """A running Sai with two imports of one file name, exported. The first one's record is `held` in a test."""
    core = _start()
    (record, _run), (_other, free) = _active(core, NOTE), _active(core, OTHER)
    export = core.library.archive_export
    export.debounce = 0
    export.update(enabled=True, path=str(tmp_path / "out"))
    _settle(export)
    before = _files(tmp_path / "out")
    assert sorted(before.values()) == sorted([NOTE, OTHER])
    core.collections._parsed.clear()
    return core, export, core.collections._state_path(record), f"source.ingest.{free}", before


def test_a_held_import_record_keeps_its_own_copy_and_stops_no_other_source(tmp_path: Path, monkeypatch):
    core, export, record, free, before = _two_imports(tmp_path)
    kept = next(rel for rel, data in before.items() if data == NOTE)
    row = next(row for row in export._load()["entries"].values() if row["rel"] == kept)
    with monkeypatch.context() as held:
        _held_by_another_program(held, record)
        core.library.delete(free)
        assert _files(tmp_path / "out") == {kept: NOTE}
        _active(core, GOAL)
        _settle(export)
        export.sync()
        during = _files(tmp_path / "out")
        assert during.pop(kept) == NOTE and list(during.values()) == [GOAL]
        assert row in export._load()["entries"].values()
        assert record.name in export.status()["last_error"]
        with pytest.raises(CollectionBusy):
            export.zip_bytes()
    export.sync()
    assert sorted(_files(tmp_path / "out").values()) == sorted([NOTE, GOAL])
    assert export.status()["last_error"] == ""


@pytest.mark.parametrize("restarted", [False, True])
def test_the_folder_is_tried_again_until_a_held_record_can_be_read(tmp_path: Path, monkeypatch, restarted: bool):
    core, export, record, _free, before = _two_imports(tmp_path)
    if restarted:
        core = _start()
        export = core.library.archive_export
        export.debounce = 0
    waits: list[float] = []

    class Timer(threading.Thread):
        def __init__(self, after: float, ask) -> None:
            waits.append(after)
            super().__init__(target=ask)

    with monkeypatch.context() as held:
        _held_by_another_program(held, record)
        if restarted:
            core.collections._kept._kept.clear()
            core.collections._kept._ids = None
        released = threading.Event()
        monkeypatch.setattr(
            archive_module.threading, "Timer", lambda after, ask: Timer(after, lambda: released.wait(20) and ask())
        )
        export.sync()
        export.sync()
        assert len(waits) == 1 and record.name in export.status()["last_error"]
        assert _files(tmp_path / "out") == before
        again = export._again
    released.set()
    again.join(20)
    _settle(export)
    assert export.status()["last_error"] == "" and _files(tmp_path / "out") == before
    assert export._again is None


def test_a_record_that_is_never_readable_is_asked_for_less_and_less_often(tmp_path: Path, monkeypatch):
    _core, export, record, _free, _before = _two_imports(tmp_path)
    waits: list[float] = []

    def timer(after: float, _ask) -> SimpleNamespace:
        waits.append(after)
        return SimpleNamespace(start=lambda: None)

    monkeypatch.setattr(archive_module.threading, "Timer", timer)
    _held_by_another_program(monkeypatch, record)
    for _ in range(8):
        export._again = None
        export.sync()
    assert waits == [15, 30, 60, 120, 240, 480, 600, 600]


def _hold_the_debounce(monkeypatch) -> threading.Event:
    gate = threading.Event()
    monkeypatch.setattr(archive_module, "time", SimpleNamespace(sleep=lambda _seconds: gate.wait(10)))
    return gate


def _count_syncs(monkeypatch, export: ArchiveExport) -> list[int]:
    runs: list[int] = []
    real = export._sync_locked

    def counted() -> None:
        runs.append(1)
        real()

    monkeypatch.setattr(export, "_sync_locked", counted)
    return runs


def test_a_burst_of_writes_runs_one_sync(tmp_path: Path, monkeypatch):
    core, export, region = _core_with_source(tmp_path)
    export.update(enabled=True, path=str(tmp_path / "out"))
    gate = _hold_the_debounce(monkeypatch)
    runs = _count_syncs(monkeypatch, export)
    for n in range(20):
        core.domain_candidates.set_display_name(region, workspace_id=WS, name=f"名{n}")
    gate.set()
    _settle(export)
    assert len(runs) == 1
    assert _files(tmp_path / "out") == {"名19/a.txt": b"aaa"}


def test_a_library_write_answers_a_waiting_request(tmp_path: Path, monkeypatch):
    core, export, _region_id = _core_with_source(tmp_path)
    export.update(enabled=True, path=str(tmp_path / "out"))
    gate = _hold_the_debounce(monkeypatch)
    runs = _count_syncs(monkeypatch, export)
    core.library.move_to_region("s-a", _region(core.library, "別區"))
    assert export._worker is not None
    gate.set()
    _settle(export)
    assert len(runs) == 1


def test_an_import_of_many_sources_runs_one_sync(tmp_path: Path, monkeypatch):
    core, export, _region_id = _core_with_source(tmp_path)
    export.read_upload = lambda source: (f"{source.id}.txt", source.id.encode())
    export.update(enabled=True, path=str(tmp_path / "out"))
    gate = _hold_the_debounce(monkeypatch)
    runs = _count_syncs(monkeypatch, export)
    for n in range(20):
        core.library.add(_source(f"s-{n}", f"題{n}"))
    assert runs == []
    gate.set()
    _settle(export)
    assert len(runs) == 1
    assert len(_files(tmp_path / "out")) == 21


def test_a_rename_that_leaves_every_region_as_it_was_reaches_the_folder(tmp_path: Path):
    core, export, _region_id = _core_with_source(tmp_path)
    core.library.add(_source("s-url", "舊題", uri="https://example.com/a"))
    export.update(enabled=True, path=str(tmp_path / "out"))
    core.library.rename("s-url", "新題")
    _settle(export)
    assert set(_files(tmp_path / "out")) == {"舊名/a.txt", f"{archive_module.UNPLACED}/新題.md"}


def test_a_withdrawn_or_deleted_source_leaves_the_folder_before_the_call_returns(tmp_path: Path, monkeypatch):
    core, export, _region_id = _core_with_source(tmp_path)
    export.read_upload = lambda source: (f"{source.id}.txt", source.id.encode())
    core.library.add(_source("s-b", "乙"))
    export.update(enabled=True, path=str(tmp_path / "out"))
    gate = _hold_the_debounce(monkeypatch)
    core.library.withdraw("s-a", reason="removed")
    assert _files(tmp_path / "out") == {f"{archive_module.UNPLACED}/s-b.txt": b"s-b"}
    core.library.delete("s-b")
    assert _files(tmp_path / "out") == {}
    gate.set()
    _settle(export)


def test_a_failed_sync_never_fails_the_region_write(tmp_path: Path, monkeypatch):
    core, export, region = _core_with_source(tmp_path)
    export.update(enabled=True, path=str(tmp_path / "out"))

    def broken():
        raise RuntimeError("disk")

    monkeypatch.setattr(export, "_sync_locked", broken)
    assert core.domain_candidates.rename(region, workspace_id=WS, new_label="新名").label == "新名"
    _settle(export)
    assert export.status()["last_error"]


def test_a_listener_error_never_fails_the_store_write():
    domains, placements = DomainCandidateStore(persist=False), DomainPlacementStore(persist=False)
    domains.on_change = placements.on_change = lambda: 1 / 0
    region = domains.form_or_reinforce(
        workspace_id=WS,
        label="甲",
        observation=DomainObservation(
            support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="x", explicit_user_named=True
        ),
    )
    assert placements.attach(workspace_id=WS, knowledge_ref="s-a", domain_ref=region.id).lifecycle


def test_without_an_export_folder_region_writes_start_no_sync(tmp_path: Path):
    core, export, region = _core_with_source(tmp_path)
    core.domain_candidates.rename(region, workspace_id=WS, new_label="新名")
    assert export._worker is None and not export.ledger_path.exists()


def _placed_concept(core, refs: list[str]):
    from sai.cognition.candidates import CandidateKind, KnowledgeCandidate
    from sai.cognition.universe import UniverseRef

    concept = core.growth.candidates.append(
        KnowledgeCandidate(
            kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace(WS), title="概念", source_refs=refs
        )
    )
    core.domain_placements.attach(workspace_id=WS, knowledge_ref=concept.id, domain_ref=_region(core.library, "定價"))
    return concept


def _core_with_unplaced_source(tmp_path: Path):
    from sai.runtime.core import SaiCore

    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True)
    export = core.library.archive_export
    export.debounce = 0
    export.read_upload = lambda source: (f"{source.id}.txt", source.id.encode())
    core.library.add(_source("s-a", "甲"))
    core.library.add(_source("s-b", "乙"))
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    return core, export, root


def test_rejecting_a_placed_concept_moves_the_sources_it_cited(tmp_path: Path):
    from sai.cognition.candidates import reject_candidate

    core, export, root = _core_with_unplaced_source(tmp_path)
    concept = _placed_concept(core, ["s-a"])
    _settle(export)
    assert _files(root) == {"定價/s-a.txt": b"s-a", f"{archive_module.UNPLACED}/s-b.txt": b"s-b"}
    reject_candidate(core.growth.candidates, concept.id, rejected_by="owner")
    _settle(export)
    assert _files(root) == {f"{archive_module.UNPLACED}/s-a.txt": b"s-a", f"{archive_module.UNPLACED}/s-b.txt": b"s-b"}


def test_a_placed_concept_that_cites_one_more_source_moves_it(tmp_path: Path):
    core, export, root = _core_with_unplaced_source(tmp_path)
    concept = _placed_concept(core, ["s-a"])
    _settle(export)
    core.growth.candidates.append(concept.model_copy(update={"source_refs": ["s-a", "s-b"]}))
    _settle(export)
    assert _files(root) == {"定價/s-a.txt": b"s-a", "定價/s-b.txt": b"s-b"}


def test_a_reload_after_reset_or_restore_asks_for_a_sync(tmp_path: Path):
    core, _export, _region_id = _core_with_source(tmp_path)
    asked = []
    core.domain_candidates.on_change = core.domain_placements.on_change = lambda: asked.append(1)
    core.domain_candidates.reload_from_disk()
    core.domain_placements.reload_from_disk()
    assert len(asked) == 2


def test_startup_asks_for_one_sync(monkeypatch):
    from sai.runtime.core import SaiCore

    asked = []
    monkeypatch.setattr(ArchiveExport, "request_sync", lambda self: asked.append(self))
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True)
    assert asked == [core.library.archive_export]

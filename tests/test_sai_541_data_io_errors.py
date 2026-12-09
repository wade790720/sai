"""A failed read or write of data/ is raised or logged, never mistaken for "no data"."""
from __future__ import annotations

import importlib
import logging
from pathlib import Path

import pytest

from sai.jsonl_store import read_jsonl_dir_safe, read_jsonl_safe
from sai.knowledge.source_alias import HUMAN_SUPPLIED
from sai.models.route_health import RouteHealth
from sai.runtime.memory import MemoryStore
from sai.runtime.self_document import CATEGORIES

pytestmark = pytest.mark.quick

EMPTY = ([], {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0})


def _unreadable(monkeypatch, target: Path) -> None:
    real = Path.read_bytes

    def read_bytes(self: Path) -> bytes:
        if self == target:
            raise PermissionError(13, "Permission denied", str(self))
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)


def test_a_missing_file_reads_as_no_data(tmp_path):
    assert read_jsonl_safe(tmp_path / "none.jsonl") == EMPTY


def test_an_unreadable_file_raises_instead_of_reading_as_no_data(tmp_path, monkeypatch):
    path = tmp_path / "rows.jsonl"
    path.write_text('{"id": "a"}\n', encoding="utf-8")
    _unreadable(monkeypatch, path)
    with pytest.raises(PermissionError):
        read_jsonl_safe(path)
    with pytest.raises(PermissionError):
        read_jsonl_dir_safe(tmp_path)


def test_a_store_on_an_unreadable_file_does_not_start_empty(tmp_path, monkeypatch):
    path = tmp_path / "records.jsonl"
    path.write_text('{"id": "m1"}\n', encoding="utf-8")
    _unreadable(monkeypatch, path)
    with pytest.raises(PermissionError):
        MemoryStore(persist=True, persist_dir=tmp_path)


def test_one_corrupt_line_still_skips_only_that_line(tmp_path):
    path = tmp_path / "rows.jsonl"
    path.write_bytes(b'{"id": "a"}\n{"id": \xff\n[1]\n{"id": "b"}\n')
    rows, stats = read_jsonl_safe(path)
    assert [r["id"] for r in rows] == ["a", "b"]
    assert stats == {"total_lines": 4, "valid_lines": 2, "skipped_lines": 2}


def test_route_health_logs_a_save_it_could_not_make(tmp_path, caplog):
    target = tmp_path / "route_health.json"
    target.mkdir()  # a folder in the file's place makes the final rename fail
    health = RouteHealth(path=target)
    with caplog.at_level(logging.WARNING, logger="sai.models.route_health"):
        health.record_success("qwen", "qwen-plus", 12.0)
    assert any("route_health.json" in r.getMessage() for r in caplog.records), caplog.text


def _reset_service(tmp_path, **extra):
    from sai.runtime.domain_candidate import DomainCandidateStore
    from sai.runtime.domain_placement import DomainPlacementStore
    from sai.runtime.domain_signal import DomainSignalStore
    from sai.runtime.personal_context import PersonalContextStore
    from sai.runtime.world_reset import PersonalWorldResetService

    return PersonalWorldResetService(
        workspace_id="workspace.local-default",
        personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path / "context"),
        domain_signals=DomainSignalStore(persist=True, persist_dir=tmp_path / "world"),
        domain_candidates=DomainCandidateStore(persist=True, persist_dir=tmp_path / "world"),
        domain_placements=DomainPlacementStore(persist=True, persist_dir=tmp_path / "world"),
        snapshot_dir=tmp_path / "snapshots",
        **extra,
    )


def test_world_reset_logs_a_count_it_could_not_read(tmp_path, caplog):
    class UnreadableEvents:
        def stats(self):
            raise PermissionError(13, "Permission denied")

    service = _reset_service(tmp_path, growth_events=UnreadableEvents())
    with caplog.at_level(logging.WARNING, logger="sai.runtime.world_reset"):
        preview = service.preview()
    assert "growth_events" not in preview.preserve
    assert any("growth_events" in r.getMessage() and "PermissionError" in r.getMessage()
               for r in caplog.records), caplog.text


def test_world_reset_preview_of_an_unreadable_store_is_a_reset_error(tmp_path, monkeypatch):
    from sai.runtime.world_reset import WorldResetError

    service = _reset_service(tmp_path)
    target = service.personal_context.file_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('{"id": "pc1"}\n', encoding="utf-8")
    _unreadable(monkeypatch, target)
    with pytest.raises(WorldResetError, match="PermissionError"):
        service.preview()


def test_a_snapshot_that_cannot_read_the_note_leaves_no_folder(tmp_path, monkeypatch):
    from sai.runtime.about_you import AboutYouRepository
    from sai.runtime.world_reset import WorldResetError

    note = AboutYouRepository(persist=True, persist_dir=tmp_path / "context")
    service = _reset_service(tmp_path, about_you=note)
    target = note.file_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('{"version_id": "v1", "markdown": "# me"}\n', encoding="utf-8")
    _unreadable(monkeypatch, target)
    with pytest.raises(WorldResetError):
        service.snapshot(actor="tester")
    assert not service._snapshot_root.exists() or not any(service._snapshot_root.iterdir())


def test_essence_lists_a_source_it_could_not_read_as_unread():
    from types import SimpleNamespace

    from sai.runtime import essence
    from tests.knowledge.test_essence_batches import _Mock, _Shelf

    class Shelf(_Shelf):
        def _text(self, source_id):
            if source_id == "s1":
                raise PermissionError(13, "Permission denied")
            return super()._text(source_id)

    router = _Mock()
    core = SimpleNamespace(library=Shelf({"s0": "甲" * 200, "s1": "乙" * 200}), router=router,
                           workspace_id="workspace.local-default", knowledge=None)
    result = essence.respond(core, {"source_ids": ["s0", "s1"], "question": "這些來源說了什麼"})
    assert [(row["id"], row["reason"]) for row in result["unread"]] == [("s1", "not_read")]
    assert result["partial"] is True
    assert '"s1"' not in "".join(router.prompts)


class _Value:
    """Converts to any field type, so a converter reaches its record class."""

    def __init__(self, text: str = "x") -> None:
        self.text = text

    def __str__(self) -> str:
        return self.text

    def __int__(self) -> int:
        return 1

    def __float__(self) -> float:
        return 1.0

    def __iter__(self):
        return iter(())


class _AnyRow(dict):
    def __init__(self, text: str = "x") -> None:
        super().__init__()
        self.value = _Value(text)

    def __contains__(self, key) -> bool:
        return True

    def __getitem__(self, key):
        return self.value

    def get(self, key, default=None):
        return self.value


_ALIAS_ROW = {"alias_id": "a1", "workspace_id": "w", "source_id": "s1", "alias": "notes", "supplied_by": HUMAN_SUPPLIED,
              "actor": "owner", "created_at": "2026-12-09T00:00:00+00:00"}

CONVERTERS = [
    ("sai.runtime.conversation", "_row_to_thread", "ConversationThread", _AnyRow()),
    ("sai.runtime.conversation", "_row_to_message", "ConversationMessage", _AnyRow()),
    ("sai.runtime.memory", "_row_to_record", "MemoryRecord", _AnyRow()),
    ("sai.runtime.history", "_row_to_event", "RuntimeEvent", _AnyRow()),
    ("sai.runtime.outcome", "_row_to_record", "OutcomeRecord", _AnyRow()),
    ("sai.runtime.proposal", "_row_to_record", "AdjustmentProposal", _AnyRow()),
    ("sai.runtime.personal_context", "_row_to_item", "PersonalContextItem", _AnyRow()),
    ("sai.runtime.domain_candidate", "_row_to_candidate", "DomainCandidate", _AnyRow()),
    ("sai.runtime.domain_signal", "_row_to_signal", "DomainSignal", _AnyRow()),
    ("sai.runtime.excerpts", "_row_to_excerpt", "Excerpt", _AnyRow()),
    ("sai.runtime.review", "_row_to_record", "SelfReviewRecord", _AnyRow()),
    ("sai.runtime.self_document", "_row_to_narrative", "SelfNarrative", _AnyRow(CATEGORIES[0])),
    ("sai.runtime.integrity", "_row_to_record", "RunIntegrityRecord", _AnyRow()),
    ("sai.knowledge.source_alias", "_row_to_alias", "SourceAlias", _ALIAS_ROW),
    ("sai.runtime.cognition_job", "_row_to_job", "CognitionJob", _AnyRow()),
    ("sai.runtime.domain_placement", "_row_to_placement", "DomainPlacement", _AnyRow()),
    ("sai.runtime.skills", "_row_to_skill", "Skill", _AnyRow()),
]


def test_a_bug_in_a_daily_row_is_raised_not_read_as_a_missing_row():
    from sai.runtime.daily import _row_to

    class Broken:
        __dataclass_fields__ = {}

        def __init__(self, **kwargs):
            raise RuntimeError("bug")

    with pytest.raises(RuntimeError):
        _row_to(Broken, lambda rec: True, {})


def test_a_failing_snapshot_protector_is_logged_and_keeps_every_snapshot(caplog):
    from sai.attachments.lifecycle import Lifecycle

    def protector():
        raise OSError("disk")

    lifecycle = Lifecycle(store=None, limits=None)
    lifecycle.snapshot_protectors.append(protector)
    with caplog.at_level(logging.WARNING, logger="sai.attachments.lifecycle"):
        assert lifecycle.protected_snapshots() == {("*", "*")}
    assert any("OSError" in r.getMessage() for r in caplog.records), caplog.text


def test_discovery_logs_shelves_it_could_not_read(monkeypatch, caplog):
    from sai.runtime import discovery

    def collect(*args):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(discovery, "collect", collect)
    with caplog.at_level(logging.WARNING, logger="sai.runtime.discovery"):
        assert discovery.safe_collect(object(), "q", []) == []
    assert any("PermissionError" in r.getMessage() for r in caplog.records), caplog.text


@pytest.mark.parametrize(("module", "converter", "record", "row"), CONVERTERS, ids=lambda v: v if isinstance(v, str) else "")
def test_a_bug_in_a_row_converter_is_raised_not_read_as_a_missing_row(monkeypatch, module, converter, record, row):
    mod = importlib.import_module(module)

    def broken(self, *args, **kwargs):
        raise RuntimeError("bug")

    monkeypatch.setattr(mod, record, type(record, (getattr(mod, record),), {"__init__": broken}))
    with pytest.raises(RuntimeError):
        getattr(mod, converter)(row)


WRONG_SHAPES = [{"metadata": [1]}, {"metadata": "x"}, {"source_run_ids": 5}, {"confidence": "high"}, {"sequence": "x"},
                {"expected_event_count": None}, {"cites": 3}, {"alias": 7}]


@pytest.mark.parametrize(("module", "converter", "record", "row"), CONVERTERS, ids=lambda v: v if isinstance(v, str) else "")
def test_a_wrong_shaped_row_does_not_raise(module, converter, record, row):
    convert = getattr(importlib.import_module(module), converter)
    base = {k: "x" for k in ("id", "kind", "created_at", "updated_at", "title", "content", "status", "thread_id", "role",
                             "run_id", "event_id", "event_type", "timestamp", "source", "outcome_type", "target_scope",
                             "label", "category", "review_status", "finalized_at", "expected_max_sequence")}
    base.update(category=CATEGORIES[0], sequence=1, expected_event_count=1, expected_max_sequence=1)
    for wrong in WRONG_SHAPES:
        source = dict(_ALIAS_ROW) if module.endswith("source_alias") else dict(base)
        source.update(wrong)
        convert(source)

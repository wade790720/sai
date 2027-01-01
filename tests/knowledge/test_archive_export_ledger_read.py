"""SAI-619 M10: only a ledger that does not parse is damage. A read that fails for now propagates and saves nothing."""

from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from sai.knowledge.archive_export import ArchiveExport


def shelf_only(base: Path) -> SimpleNamespace:
    """What a sync asks of a Library that a test plans itself."""
    return SimpleNamespace(
        file=base / "lib" / "shelves.jsonl", workspace_id="ws", hidden_rows=dict, held=lambda _ws: {}
    )


def stored_original(folder: Path, data: bytes) -> Path:
    path = folder / hashlib.sha256(data).hexdigest()
    path.write_bytes(data)
    return path


def revise(export: ArchiveExport, source_id: str, path: Path) -> None:
    before = export.read_upload
    export.read_upload = lambda source: (f"{source_id}.txt", path) if source.id == source_id else before(source)


class _EmptyExport(ArchiveExport):
    def _planned(self, *_args: object, **_named: object) -> tuple[list, dict[str, bool]]:
        return [], {}


def test_a_ledger_that_cannot_be_read_for_now_is_not_damage(tmp_path: Path, monkeypatch):
    export = _EmptyExport(shelf_only(tmp_path), lambda _source: None)
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    before = export.ledger_path.read_bytes()
    real_read = Path.read_bytes

    def locked(path: Path) -> bytes:
        if path == export.ledger_path:
            raise PermissionError(13, "locked by another program")
        return real_read(path)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", locked)
        with pytest.raises(PermissionError):
            export.status()
        with pytest.raises(PermissionError):
            export.update(enabled=False)
        export.sync()
    assert export.ledger_path.read_bytes() == before
    assert not list(export.ledger_path.parent.glob("archive.damaged-*.json"))
    status = export.status()
    assert status["enabled"] is True and status["last_error"] == {"code": "stopped"} and status["path"] == str(root)
    export.sync()
    assert export.status()["last_error"] is None and export.ledger_path.read_bytes() == before

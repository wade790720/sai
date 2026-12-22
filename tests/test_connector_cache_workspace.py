"""Each Workspace keeps its own import ledger, and ledgers written before that still load."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

from sai.cognition.universe import UniverseRef
from sai.connectors.cache import ConnectorCache
from sai.connectors.gdrive.adapter import GOOGLE_DOC, DriveAdapter
from sai.connectors.youtube import YouTubeAdapter
from tests.test_gdrive_connector import DOC_ID, FakeDrive
from tests.test_living_002c import HUMAN, VIDEO_ID, fake_youtube_client, write

DEFAULT, OTHER = "workspace.local-default", "workspace.other"


def _fake() -> FakeDrive:
    fake = FakeDrive()
    fake.add(DOC_ID, GOOGLE_DOC, b"# Plan\n\nCompound habits.", name="Plan")
    return fake


def _drive(tmp_path: Path, workspace_id: str) -> DriveAdapter:
    return DriveAdapter(
        cast(Any, _fake()),
        owner=UniverseRef.for_workspace(workspace_id),
        cache_dir=tmp_path / "cache",
        staging_root=tmp_path / "staging" / workspace_id,
    )


def _old_ledger(folder: Path, name: str, **row: Any) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.import.json").write_text(json.dumps(row), encoding="utf-8")


def _old_drive_row(run_id: str, workspace_id: str | None, content_hash: str = "old") -> dict[str, Any]:
    row = {
        "provider": "GDRIVE",
        "external_id": DOC_ID,
        "run_id": run_id,
        "content_hash": content_hash,
        "staging_scope": f"staging.{run_id}",
        "staged_at": "2026-11-01T00:00:00+00:00",
        "title": "Plan",
        "mime_type": GOOGLE_DOC,
    }
    return row if workspace_id is None else {**row, "workspace_id": workspace_id}


def test_one_drive_file_is_imported_once_in_each_workspace(tmp_path: Path) -> None:
    runs = {}
    for workspace_id in (DEFAULT, OTHER, "workspace.third"):
        first = _drive(tmp_path, workspace_id).import_file(DOC_ID)
        assert first["status"] == "STAGED"
        assert (tmp_path / "staging" / workspace_id / first["run_id"]).is_dir()
        runs[workspace_id] = first["run_id"]
    for workspace_id, run_id in runs.items():
        adapter = _drive(tmp_path, workspace_id)
        again = adapter.import_file(DOC_ID)
        assert (again["status"], again["run_id"]) == ("UNCHANGED", run_id)
        assert [row["run_id"] for row in adapter.imports()] == [run_id]


def test_a_drive_ledger_written_before_workspaces_loads_for_its_owner_only(tmp_path: Path) -> None:
    _drive(tmp_path / "probe", DEFAULT).import_file(DOC_ID)
    probe = tmp_path / "probe" / "cache" / f"{DOC_ID}.import.json"
    content_hash = json.loads(probe.read_text("utf-8"))["content_hash"]
    _old_ledger(tmp_path / "cache", DOC_ID, **_old_drive_row("r-other", OTHER, content_hash))

    owner = _drive(tmp_path, OTHER)
    assert [row["run_id"] for row in owner.imports()] == ["r-other"]
    assert owner.import_file(DOC_ID)["run_id"] == "r-other"
    assert _drive(tmp_path, DEFAULT).imports() == []

    assert _drive(tmp_path, DEFAULT).import_file(DOC_ID)["status"] == "STAGED"
    assert [row["run_id"] for row in _drive(tmp_path, OTHER).imports()] == ["r-other"]


def test_a_drive_ledger_without_a_workspace_belongs_to_the_default_one(tmp_path: Path) -> None:
    _old_ledger(tmp_path / "cache", DOC_ID, **_old_drive_row("r-old", None))
    assert [row["run_id"] for row in _drive(tmp_path, DEFAULT).imports()] == ["r-old"]
    assert _drive(tmp_path, OTHER).imports() == []


def test_one_video_is_imported_once_in_each_workspace(tmp_path: Path) -> None:
    transcript = write(tmp_path, "h.txt", HUMAN)

    def adapter(workspace_id: str) -> YouTubeAdapter:
        return YouTubeAdapter(
            fake_youtube_client(),
            owner=UniverseRef.for_workspace(workspace_id),
            cache_dir=tmp_path / "cache",
            staging_root=tmp_path / "staging" / workspace_id,
        )

    first = adapter(DEFAULT).import_video(VIDEO_ID, transcript=transcript)
    second = adapter(OTHER).import_video(VIDEO_ID, transcript=transcript)
    assert first.run is not None and second.run is not None
    assert adapter(OTHER).import_video(VIDEO_ID, transcript=transcript).reimport_of == second.run.run_id
    assert adapter(DEFAULT).import_video(VIDEO_ID, transcript=transcript).reimport_of == first.run.run_id


def test_video_ledgers_written_before_workspaces_load_for_the_default_one(tmp_path: Path) -> None:
    row = {
        "provider": "YOUTUBE",
        "external_id": VIDEO_ID,
        "run_id": "r1",
        "content_hash": "abc",
        "transcript_method": "USER_PROVIDED",
    }
    _old_ledger(tmp_path, VIDEO_ID, **row)
    _old_ledger(tmp_path / VIDEO_ID, "LOCAL_SUBTITLE", **{**row, "run_id": "r2", "variant": "LOCAL_SUBTITLE"})

    cache = ConnectorCache("youtube", cache_dir=tmp_path)
    assert cache.list_variants(VIDEO_ID) == ["LOCAL_SUBTITLE"]
    found = [cache.previous(VIDEO_ID, variant=v) for v in ("LOCAL_SUBTITLE", "USER_PROVIDED", None)]
    assert [record and record["run_id"] for record in found] == ["r2", "r1", "r1"]
    other = ConnectorCache("youtube", cache_dir=tmp_path, workspace_id=OTHER)
    assert other.previous(VIDEO_ID, variant="LOCAL_SUBTITLE") is None and other.previous(VIDEO_ID) is None

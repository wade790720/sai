"""Leftovers after a failed write or reload, and the sandbox's dir_fd removals."""

from __future__ import annotations

import logging
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from sai.models.providers import codex_cli
from sai.models.route_health import RouteHealth
from sai.runtime.domain_candidate import DomainCandidateStore
from sai.runtime.domain_placement import DomainPlacementStore
from sai.runtime.domain_signal import DomainSignalStore
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.world_reset import RESET_CONFIRM_VALUE, PersonalWorldResetService, WorldResetError
from tests import test_sai_542_silent_except as t542
from tests.sandbox import REPO

pytestmark = pytest.mark.quick


def _reset_service(tmp_path: Path) -> PersonalWorldResetService:
    return PersonalWorldResetService(
        workspace_id="workspace.local-default",
        personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path / "context"),
        domain_signals=DomainSignalStore(persist=True, persist_dir=tmp_path / "world"),
        domain_candidates=DomainCandidateStore(persist=True, persist_dir=tmp_path / "world"),
        domain_placements=DomainPlacementStore(persist=True, persist_dir=tmp_path / "world"),
        snapshot_dir=tmp_path / "snapshots",
    )


def test_a_store_that_cannot_reload_does_not_stop_the_others(tmp_path, monkeypatch, caplog):
    service = _reset_service(tmp_path)
    reloaded: list[str] = []

    def broken() -> None:
        raise OSError("locked")

    monkeypatch.setattr(service.personal_context, "reload_from_disk", broken)
    for name in ("domain_signals", "domain_candidates", "domain_placements"):
        monkeypatch.setattr(getattr(service, name), "reload_from_disk", lambda name=name: reloaded.append(name))
    with (
        caplog.at_level(logging.WARNING, logger="sai.runtime.world_reset"),
        pytest.raises(WorldResetError) as raised,
    ):
        service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    [snapshot_dir] = [p for p in (tmp_path / "snapshots").iterdir() if p.is_dir()]
    snapshot_id = snapshot_dir.name
    assert str(raised.value) == (
        "PersonalContextStore did not reload from disk and show no rows or part of their rows "
        f"until Sai restarts (snapshot_id={snapshot_id})"
    )
    assert isinstance(raised.value.__cause__, OSError)
    assert reloaded == ["domain_signals", "domain_candidates", "domain_placements"]
    assert any("PersonalContextStore" in r.getMessage() and "OSError" in r.getMessage() for r in caplog.records)


def test_a_snapshot_whose_manifest_cannot_be_written_leaves_no_folder(tmp_path, monkeypatch):
    service = _reset_service(tmp_path)
    real = Path.write_text

    def write_text(self: Path, *a, **kw):
        if self.name == "manifest.json":
            raise OSError(28, "No space left on device")
        return real(self, *a, **kw)

    monkeypatch.setattr(Path, "write_text", write_text)
    with pytest.raises(WorldResetError, match="No space left"):
        service.snapshot(actor="tester")
    assert list((tmp_path / "snapshots").iterdir()) == []


def test_a_route_health_save_that_fails_leaves_no_temp_file(tmp_path):
    target = tmp_path / "health" / "route_health.json"
    target.mkdir(parents=True)  # a folder in the file's place makes the final rename fail
    RouteHealth(path=target).record_success("qwen", "qwen-plus", 12.0)
    assert [p.name for p in target.parent.iterdir()] == ["route_health.json"]


@pytest.mark.skipif(sys.platform == "win32", reason="shutil.rmtree removes by dir_fd only off Windows")
def test_the_sandbox_reads_a_dir_fd_name_relative_to_that_folder(tmp_path, monkeypatch):
    old = tmp_path / "pytest-of-someone" / "old-run"
    (old / "data").mkdir(parents=True)
    (old / "data" / "rows.jsonl").write_text("{}\n", encoding="utf-8")
    monkeypatch.chdir(REPO)
    shutil.rmtree(old)
    assert not old.exists()


def test_a_codex_path_cached_by_an_earlier_test_does_not_decide_the_probe_test(tmp_path, monkeypatch):
    exe = tmp_path / "app" / "resources" / "codex.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setattr(codex_cli, "_desktop_seen", None)
    with monkeypatch.context() as m:
        m.setattr(codex_cli.os, "name", "nt")
        m.setattr(codex_cli.subprocess, "run", lambda *_a, **_k: SimpleNamespace(stdout=str(tmp_path)))
        assert codex_cli._desktop_app_codex() == str(exe)
    t542.test_provider_probes_that_cannot_run_report_unavailable(monkeypatch)
    assert codex_cli._desktop_seen is not None and codex_cli._desktop_seen[1] == str(exe)

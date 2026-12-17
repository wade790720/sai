"""The sandbox checks a path passed by keyword (os.rename(src=..., dst=...)) as it checks one passed by position."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from tests.sandbox import SANDBOX, canonical

pytestmark = pytest.mark.quick

# Each call names one path inside the guarded folder g by keyword; any other path is in the free folder f.
CALLS = {
    "os.replace src": lambda g, f: os.replace(src=g / "f", dst=f / "moved"),
    "os.replace dst": lambda g, f: os.replace(src=f / "f", dst=g / "moved"),
    "os.rename src": lambda g, f: os.rename(src=g / "f", dst=f / "moved"),
    "os.rename dst": lambda g, f: os.rename(src=f / "f", dst=g / "moved"),
    "os.remove path": lambda g, f: os.remove(path=g / "f"),
    "os.unlink path": lambda g, f: os.unlink(path=g / "f"),
    "os.mkdir path": lambda g, f: os.mkdir(path=g / "new"),
    "os.makedirs name": lambda g, f: os.makedirs(name=g / "new"),
    "os.rmdir path": lambda g, f: os.rmdir(path=g / "d"),
    "os.symlink dst": lambda g, f: os.symlink(src=f / "f", dst=g / "made"),
    "os.link src": lambda g, f: os.link(src=g / "f", dst=f / "hard"),
    "os.link dst": lambda g, f: os.link(src=f / "f", dst=g / "hard"),
    "os.utime path": lambda g, f: os.utime(path=g / "f", times=(0, 0)),
    "shutil.rmtree path": lambda g, f: shutil.rmtree(path=g / "d"),
    "shutil.move src": lambda g, f: shutil.move(src=g / "f", dst=f / "moved"),
    "shutil.move dst": lambda g, f: shutil.move(src=f / "f", dst=g / "moved"),
    "shutil.copy dst": lambda g, f: shutil.copy(src=f / "f", dst=g / "copied"),
    "shutil.copy2 dst": lambda g, f: shutil.copy2(src=f / "f", dst=g / "copied"),
    "shutil.copyfile dst": lambda g, f: shutil.copyfile(src=f / "f", dst=g / "copied"),
    "shutil.copytree dst": lambda g, f: shutil.copytree(src=f / "d", dst=g / "copied"),
}


def _snapshot(root: Path) -> list[tuple[str, int, bytes | None]]:
    return sorted(
        (p.relative_to(root).as_posix(), p.stat().st_mtime_ns, None if p.is_dir() else p.read_bytes())
        for p in root.rglob("*")
    )


@pytest.fixture
def folders(tmp_path, monkeypatch):
    guarded, free = tmp_path / "guarded", tmp_path / "free"
    for folder in (guarded, free):
        (folder / "d").mkdir(parents=True)
        (folder / "d" / "inner").write_text("i", encoding="utf-8")
        (folder / "f").write_text("x", encoding="utf-8")
    monkeypatch.setattr(SANDBOX, "protected", [*SANDBOX.protected, canonical(guarded)])
    return guarded, free


@pytest.mark.parametrize("call", list(CALLS))
def test_a_protected_path_passed_by_keyword_is_refused(folders, tmp_path, call):
    before = _snapshot(tmp_path)
    # the wrapped call refuses, not only a guarded call inside it (shutil.move's os.rename, shutil.copy's open)
    with SANDBOX.expect(f"{call.split()[0].split('.')[1]} into protected real data"):
        CALLS[call](*folders)
    assert _snapshot(tmp_path) == before


def test_keyword_calls_inside_a_free_folder_still_work(folders):
    _guarded, free = folders
    os.rename(src=free / "f", dst=free / "r")
    shutil.copy(src=free / "r", dst=free / "c")
    shutil.copytree(src=free / "d", dst=free / "t")
    os.remove(path=free / "r")
    shutil.rmtree(path=free / "d")
    assert sorted(p.relative_to(free).as_posix() for p in free.rglob("*")) == ["c", "t", "t/inner"]

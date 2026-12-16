"""The sandbox reads every dir_fd argument of symlink, rename, replace and link, not only the one for argument 0."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.sandbox import SANDBOX, canonical

pytestmark = [
    pytest.mark.quick,
    pytest.mark.skipif(
        not Path("/proc/self/fd").is_dir(),
        reason="needs Linux: Windows has no dir_fd, and the sandbox reads the folder from /proc",
    ),
]


def _call(op: str, fd: int, free: Path) -> None:
    """Each call names one file inside the guarded folder only through fd; the other path is absolute and free."""
    if op == "symlink dst":
        os.symlink(str(free / "f"), "made", dir_fd=fd)
    elif op.endswith(" src"):
        getattr(os, op.split()[0])("f", str(free / "moved"), src_dir_fd=fd)
    else:
        getattr(os, op.split()[0])(str(free / "f"), "moved", dst_dir_fd=fd)


@pytest.fixture
def folders(tmp_path, monkeypatch):
    guarded, free = tmp_path / "guarded", tmp_path / "free"
    for d in (guarded, free):
        d.mkdir()
        (d / "f").write_text("x", encoding="utf-8")
    monkeypatch.setattr(SANDBOX, "protected", [*SANDBOX.protected, canonical(guarded)])
    monkeypatch.chdir(free)  # names given with dir_fd would land here if the sandbox read them against the cwd
    fd = os.open(guarded, os.O_RDONLY)
    yield guarded, free, fd
    os.close(fd)


@pytest.mark.parametrize(
    "op", ["symlink dst", "rename src", "rename dst", "replace src", "replace dst", "link src", "link dst"]
)
def test_a_name_given_with_dir_fd_into_a_protected_folder_is_refused(folders, op):
    guarded, free, fd = folders
    with SANDBOX.expect("protected real data"):
        _call(op, fd, free)
    assert sorted(p.name for p in guarded.iterdir()) == ["f"]
    assert sorted(p.name for p in free.iterdir()) == ["f"]


def test_dir_fd_names_inside_a_free_folder_still_work(folders):
    _guarded, free, _fd = folders
    (free / "g").write_text("y", encoding="utf-8")
    fd = os.open(free, os.O_RDONLY)
    try:
        os.symlink("f", "s", dir_fd=fd)
        os.link("f", "h", src_dir_fd=fd, dst_dir_fd=fd)
        os.rename("g", "r", src_dir_fd=fd, dst_dir_fd=fd)
        os.replace("r", "f", src_dir_fd=fd, dst_dir_fd=fd)
    finally:
        os.close(fd)
    assert sorted(p.name for p in free.iterdir()) == ["f", "h", "s"]
    assert [(free / n).read_text(encoding="utf-8") for n in ("f", "h", "s")] == ["y", "x", "y"]

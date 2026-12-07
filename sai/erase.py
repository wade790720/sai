"""Delete all of the person's data on this machine (ADR-128).

A running runtime keeps rows in memory and writes them back, so nothing is deleted
while it runs. A request leaves a marker, and the next start deletes before it opens
any store. The marker sits beside `data/`, not in it, so no backup can carry it.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

CONFIRM_VALUE = "ERASE_ALL"
#: Part of the checkout or the developer's log, not the person's data.
KEPT = (("dev",), ("knowledge", "examples"), ("knowledge", "fixtures"))


def marker(data_dir: Path) -> Path:
    return data_dir.with_name(f"{data_dir.name}.erase-pending")


def is_pending(data_dir: Path) -> bool:
    return marker(data_dir).exists()


def request(data_dir: Path, port: int = 0) -> None:
    """`port` is the asking runtime's, so a start on another port can see that it still runs."""
    marker(data_dir).write_text(str(port), encoding="utf-8")


def requested_by(data_dir: Path) -> int:
    text = marker(data_dir).read_text(encoding="utf-8")
    return int(text) if text.isdecimal() else 0


def cancel(data_dir: Path) -> None:
    marker(data_dir).unlink(missing_ok=True)


def _is_link(path: Path) -> bool:
    """A symlink or a Windows junction. Path.is_symlink() is False for a junction."""
    info = os.lstat(path)
    return stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_reparse_tag", 0) == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1))


def _remove(path: Path, kept: frozenset[Path]) -> None:
    if path in kept:
        return
    if path.is_dir() and not _is_link(path):
        for child in list(path.iterdir()):
            _remove(child, kept)
        if not any(path.iterdir()):
            path.rmdir()
        return
    try:
        path.unlink()
    except PermissionError:
        if os.name != "nt" or _is_link(path):
            raise
        os.chmod(path, stat.S_IWRITE)  # Windows refuses to delete a read-only file
        path.unlink()


def run_pending(data_dir: Path) -> bool:
    """Delete what a request asked for. The marker goes last, so a start that fails half-way tries again."""
    if not is_pending(data_dir):
        return False
    # The checkout's placeholders sit at these two depths; an import writes its own deeper down.
    placeholders = [*data_dir.glob("*/.gitkeep"), *data_dir.glob("*/*/.gitkeep")]
    kept = frozenset([*(data_dir.joinpath(*parts) for parts in KEPT), *placeholders])
    if data_dir.is_dir():
        for child in list(data_dir.iterdir()):
            _remove(child, kept)
    for old in data_dir.parent.glob(f"{data_dir.name}.before-restore-*"):
        _remove(old, frozenset())
    cancel(data_dir)
    return True

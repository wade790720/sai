"""Delete all of the person's data on this machine (ADR-128).

A running runtime keeps rows in memory and writes them back, so nothing is deleted
while it runs. A request leaves a marker, and the next start deletes before it opens
any store. The marker sits beside `data/`, not in it, so no backup can carry it.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Callable

CONFIRM_VALUE = "ERASE_ALL"
#: Part of the checkout or the developer's log, not the person's data.
KEPT = (("dev",), ("knowledge", "examples"), ("knowledge", "fixtures"))


def marker(data_dir: Path) -> Path:
    return data_dir.with_name(f"{data_dir.name}.erase-pending")


def is_pending(data_dir: Path) -> bool:
    return marker(data_dir).exists()


def request(data_dir: Path, port: int = 0) -> None:
    """Adds `port` to the runtimes known to use this data, so no start deletes it under one of them."""
    ports = {port, *(ports_in_use(data_dir) if is_pending(data_dir) else ())}
    marker(data_dir).write_text(" ".join(map(str, sorted(ports))), encoding="utf-8")


def ports_in_use(data_dir: Path) -> list[int]:
    return [int(word) for word in marker(data_dir).read_text(encoding="utf-8").split() if word.isdecimal()]


def cancel(data_dir: Path) -> None:
    marker(data_dir).unlink(missing_ok=True)


def _is_link(path: Path) -> bool:
    """A symlink or a Windows junction. Path.is_symlink() is False for a junction."""
    info = os.lstat(path)
    return stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_reparse_tag", 0) == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1))


def _unlock_and_retry(remove: Callable[[], None], path: Path) -> None:
    try:
        remove()
    except PermissionError:
        if os.name != "nt" or _is_link(path):
            raise
        os.chmod(path, stat.S_IWRITE)  # Windows refuses to delete a read-only file or folder
        remove()


def _remove(path: Path, keep: Callable[[Path], bool]) -> None:
    if keep(path):
        return
    if path.is_dir() and not _is_link(path):
        for child in list(path.iterdir()):
            _remove(child, keep)
        if not any(path.iterdir()):
            _unlock_and_retry(path.rmdir, path)
        return
    _unlock_and_retry(path.unlink, path)


def run_pending(data_dir: Path) -> bool:
    """Delete what a request asked for. The marker goes last, so a start that fails half-way tries again."""
    if not is_pending(data_dir):
        return False

    def keep(path: Path) -> bool:
        parts = path.relative_to(data_dir).parts
        # The checkout's placeholders are at most three parts deep; an import writes its own deeper down.
        return parts in KEPT or (path.name == ".gitkeep" and len(parts) <= 3)

    if data_dir.is_dir():
        for child in list(data_dir.iterdir()):
            _remove(child, keep)
    # A restore moves the old data aside, and one that was stopped leaves its unpacked copy.
    for pattern in (f"{data_dir.name}.before-restore-*", f"{data_dir.name}.restoring-*"):
        for old in data_dir.parent.glob(pattern):
            _remove(old, lambda _: False)
    cancel(data_dir)
    return True

"""Delete all of the person's data on this machine (ADR-128).

A running runtime keeps rows in memory and writes them back, so nothing is deleted
while it runs. A request leaves a marker, and the next start deletes before it opens
any store. The marker sits beside `data/`, not in it, so no backup can carry it.

Each runtime holds a lock in `data.runtimes/` for its whole life, named by its port,
and the operating system drops it when the process ends. Whatever deletes or replaces
`data/` does so inside `starting()` and only when `runtimes()` is empty.
"""

from __future__ import annotations

import contextlib
import os
import stat
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import IO

from sai.file_lock import try_lock

CONFIRM_VALUE = "ERASE_ALL"
#: Part of the checkout or the developer's log, not the person's data.
KEPT = (("dev",), ("knowledge", "examples"), ("knowledge", "fixtures"))


def marker(data_dir: Path) -> Path:
    return data_dir.with_name(f"{data_dir.name}.erase-pending")


def is_pending(data_dir: Path) -> bool:
    return marker(data_dir).exists()


def request(data_dir: Path) -> None:
    marker(data_dir).touch()


def _held_by_runtimes(data_dir: Path) -> Path:
    return data_dir.with_name(f"{data_dir.name}.runtimes")


def hold(data_dir: Path, port: int) -> IO[bytes] | None:
    """Marks this process as a runtime with `data_dir` open, until the file closes or the process ends.

    None: another runtime on this port has the same data open."""
    path = _held_by_runtimes(data_dir) / f"{port}.lock"
    deadline = time.monotonic() + 2  # runtimes() locks each file for a moment to test it
    while (handle := try_lock(path)) is None and time.monotonic() < deadline:
        time.sleep(0.02)
    return handle


def runtimes(data_dir: Path, but: int | None = None) -> list[int]:
    """Ports of the runtimes other than `but` that have `data_dir` open."""
    live = []
    for path in sorted(_held_by_runtimes(data_dir).glob("*.lock")):
        if not path.stem.isdecimal() or int(path.stem) == but:
            continue
        handle = try_lock(path)
        if handle is None:
            live.append(int(path.stem))
        else:
            handle.close()
    return live


@contextlib.contextmanager
def starting(data_dir: Path) -> Iterator[None]:
    """Every start passes through here, so none opens its stores while a holder deletes or replaces data/."""
    lock = _held_by_runtimes(data_dir) / "start.lock"
    say_at, said = time.monotonic() + 1, False  # another start holds it for milliseconds; a restore for a whole unpack
    # The lock drops when the holding process ends, so this wait cannot outlast it.
    while (handle := try_lock(lock)) is None:
        if not said and time.monotonic() > say_at:
            print(
                f"Waiting: a restore or a delete of all data is changing {data_dir}. Going on when it ends.", flush=True
            )
            said = True
        time.sleep(0.02)
    with handle:
        yield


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

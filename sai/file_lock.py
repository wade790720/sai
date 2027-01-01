"""One exclusive lock per file, held between threads and between processes of one machine.

The operating system drops the lock when its process ends, so a crash never leaves one behind.
"""

from __future__ import annotations

import contextlib
import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import IO


def try_lock(path: Path) -> IO[bytes] | None:
    """The open, locked file, or None when someone else holds the lock. Closing the file lets go. An OSError is a file
    that cannot be opened, which says nothing about a holder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle: IO[bytes] | None = None
    mode = "ab"
    while handle is None:
        try:
            handle = open(path, mode)
        except PermissionError:
            if mode == "rb":
                raise
            mode = "rb"  # A read-only file takes a lock too.
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


@contextlib.contextmanager
def file_lock(path: Path, *, timeout: float = 30.0) -> Iterator[None]:
    deadline = time.monotonic() + timeout
    while (handle := try_lock(path)) is None:
        if time.monotonic() > deadline:
            raise TimeoutError(f"{path.name} is held by another process")
        time.sleep(0.02)
    with handle:
        yield

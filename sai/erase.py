"""Delete all of the person's data on this machine (ADR-128), and one Sai per data folder (ADR-161).

A running runtime keeps rows in memory and writes them back, so nothing is deleted
while it runs. A request leaves a marker, and the next start deletes before it opens
any store. The marker sits beside `data/`, not in it, so no backup can carry it.

The one running Sai holds a lock in `data.runtimes/` for its whole life, named by its port,
and the operating system drops it when the process ends. Whatever deletes or replaces
`data/` does so inside `starting()`, and only when no other Sai holds such a lock.

All of these stand beside the folder that `data/` really is, so two roots that share one by a link share them too.
"""

from __future__ import annotations

import contextlib
import json
import os
import socket
import stat
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import IO

from sai.file_lock import try_lock

CONFIRM_VALUE = "ERASE_ALL"
#: Part of the checkout or the developer's log, not the person's data.
KEPT = (("dev",), ("knowledge", "examples"), ("knowledge", "fixtures"))
#: Seconds a start waits for a Sai that is ending: its workers get 5 to stop (Workers.stop).
GRACE = 6.0
#: The launchers (ui/vite.config.ts, desktop runtime.rs) know a refused start by this exit code and `refused-by.txt`.
EXIT_ALREADY_OPEN = 17
#: Seconds and bytes a program on the port of a broken lock file has to show that it is a Sai.
ASK, ASK_BYTES = 2.0, 1024 * 1024


class AlreadyOpen(Exception):
    """Another Sai has the same data open, on `port`."""

    def __init__(self, port: int) -> None:
        super().__init__(port)
        self.port = port


def real(data_dir: Path) -> Path:
    """The folder behind a junction, a symlink or a substituted drive. The name given, when nothing can be made beside
    that folder: a Sai whose data is a link into such a place still starts. Only the root of the name given is made, and
    nothing above the target of a link that is gone."""
    folder = data_dir.resolve()
    try:
        data_dir.parent.mkdir(parents=True, exist_ok=True)
        folder.with_name(f"{folder.name}.runtimes").mkdir(exist_ok=True)
    except (OSError, ValueError):  # ValueError: the root of a drive has no name
        return data_dir
    return folder


def marker(data_dir: Path) -> Path:
    data_dir = real(data_dir)
    return data_dir.with_name(f"{data_dir.name}.erase-pending")


def is_pending(data_dir: Path) -> bool:
    return marker(data_dir).exists()


def request(data_dir: Path) -> None:
    marker(data_dir).touch()


def _held_by_runtimes(data_dir: Path) -> Path:
    data_dir = real(data_dir)
    return data_dir.with_name(f"{data_dir.name}.runtimes")


def _take(folder: Path, name: str) -> IO[bytes] | None:
    """Locks `<name>.lock`. A file that cannot be opened is passed over for one with a 0 in front: every start does the
    same, and `runtimes` reads the same port from it."""
    for stem in (name, f"0{name}"):
        with contextlib.suppress(OSError):
            return try_lock(folder / f"{stem}.lock")
    return try_lock(folder / f"00{name}.lock")


def hold(data_dir: Path, port: int) -> IO[bytes]:
    """Makes this process the one Sai with `data_dir` open, until the file closes or the process ends.

    Call it inside `starting()`: the look at the other locks and the lock of this one are then one step."""
    folder = _held_by_runtimes(data_dir)
    deadline = time.monotonic() + GRACE
    while (live := runtimes(data_dir)) or (handle := _take(folder, str(port))) is None:
        if time.monotonic() > deadline:
            raise AlreadyOpen(live[0] if live else port)
        time.sleep(0.02)
    return handle


def say_refused(data_dir: Path, port: int) -> None:
    """Tells the launchers the port, or 0 for one that is not known. They look beside the name they gave the data. When
    this cannot be written they find no file, or one older than their start, and show that the port is not known."""
    note = data_dir.with_name(f"{data_dir.name}.runtimes") / "refused-by.txt"
    with contextlib.suppress(OSError):
        note.parent.mkdir(exist_ok=True)
        _unlock_and_retry(lambda: note.write_text(str(port), encoding="ascii"), note)


def identity(data_dir: Path) -> str:
    """The same for every name of one folder, and it tells no name. "" when there is no folder."""
    try:
        info = os.stat(data_dir)
    except OSError:
        return ""
    return f"{info.st_dev}:{info.st_ino}"


def _sai_on(port: int, data_dir: Path) -> bool:
    """Whether a Sai answers on this port of this computer, and does not say that it has other data open. A plain
    socket uses no proxy, follows no redirect, and lets one deadline cover the whole answer."""
    answer = b""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3) as conn:
            deadline = time.monotonic() + ASK
            conn.sendall(f"GET /v1/status HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
            while (left := deadline - time.monotonic()) > 0 and len(answer) < ASK_BYTES:
                conn.settimeout(left)
                if not (part := conn.recv(65536)):
                    break
                answer += part
        sai = json.loads(answer.partition(b"\r\n\r\n")[2])["runtime_identity"]
        if sai["port"] != port or not (sai["pid"] and sai["workspace_id"]):
            return False
        # A Sai from before this check does not say which data it has.
        return not sai.get("data") or sai["data"] == identity(data_dir)
    except (OSError, OverflowError, ValueError, LookupError, TypeError, AttributeError, RecursionError):
        return False  # OverflowError: a number that is no port. The others: an answer that no Sai gives.


def runtimes(data_dir: Path) -> list[int]:
    """Ports of the runtimes that have `data_dir` open: one at most, unless a Sai from before SAI-794 runs."""
    live = set()
    for path in sorted(_held_by_runtimes(data_dir).glob("*.lock")):
        if not path.stem.isdecimal():
            continue
        port = int(path.stem)
        try:
            handle = try_lock(path)
        except OSError:  # The lock cannot be asked, so its port is.
            if _sai_on(port, data_dir):
                live.add(port)
            continue
        if handle is None:
            live.add(port)
        else:
            handle.close()
    return sorted(live)


@contextlib.contextmanager
def starting(data_dir: Path) -> Iterator[None]:
    """Every start passes through here, so none opens its stores while a holder deletes or replaces data/."""
    folder = _held_by_runtimes(data_dir)
    say_at, said = time.monotonic() + 1, False
    while (handle := _take(folder, "start")) is None:
        if not said and time.monotonic() > say_at:
            print(
                f"Waiting: a restore, a delete of all data or another start of Sai uses {data_dir}. Going on when it ends.",
                flush=True,
            )
            said = True
        time.sleep(0.02)
    with handle:
        yield


def cancel(data_dir: Path) -> None:
    marker(data_dir).unlink(missing_ok=True)


def is_link(path: Path) -> bool:
    """A symlink or a Windows junction. Path.is_symlink() is False for a junction."""
    info = os.lstat(path)
    return stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_reparse_tag", 0) == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1))


def _unlock_and_retry(remove: Callable[[], object], path: Path) -> None:
    try:
        remove()
    except PermissionError:
        if os.name != "nt" or is_link(path):
            raise
        os.chmod(path, stat.S_IWRITE)  # Windows refuses to delete a read-only file or folder
        remove()


def _remove(path: Path, keep: Callable[[Path], bool]) -> None:
    if keep(path):
        return
    if path.is_dir() and not is_link(path):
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
    data_dir = real(data_dir)

    def keep(path: Path) -> bool:
        parts = path.relative_to(data_dir).parts
        return parts in KEPT or (path.name == ".gitkeep" and len(parts) <= 3)

    if data_dir.is_dir():
        for child in list(data_dir.iterdir()):
            _remove(child, keep)
    for pattern in (f"{data_dir.name}.before-restore-*", f"{data_dir.name}.restoring-*"):
        for old in data_dir.parent.glob(pattern):
            _remove(old, lambda _: False)
    cancel(data_dir)
    return True

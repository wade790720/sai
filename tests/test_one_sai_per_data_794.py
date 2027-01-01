"""SAI-794: one Sai per data folder. A second one does not start, on any port, and names the port of the first.

Real processes on a scratch SAI_ROOT, each with its own port."""

from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from sai import backup, erase
from tests.ports import free_port
from tests.test_test_isolation_002 import _env, _get, _listening

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Sais:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.procs: list[subprocess.Popen[bytes]] = []

    def start(self, port: int) -> subprocess.Popen[bytes]:
        args = [sys.executable, "-m", "sai.runtime.server", "--mock", "--port", str(port)]
        env = _env(SAI_ROOT=str(self.root), SAI_REQUIRE_ISOLATED_ROOT="1", PYTHONIOENCODING="utf-8")
        with (self.root / f"{port}.log").open("wb") as log:
            proc = subprocess.Popen(
                args, cwd=self.root, env=env, stdout=log, stderr=subprocess.STDOUT, creationflags=HIDDEN
            )
        self.procs.append(proc)
        return proc

    def said(self, port: int) -> str:
        return (self.root / f"{port}.log").read_text(encoding="utf-8")


def _wait(done, seconds: float = 90) -> None:
    deadline = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < deadline, "took too long"
        time.sleep(0.1)


@pytest.fixture
def sais(tmp_path: Path) -> Iterator[Sais]:
    made = Sais(tmp_path)
    yield made
    for proc in made.procs:
        proc.kill()
        proc.wait(timeout=30)


def test_a_second_sai_does_not_start_and_a_killed_one_blocks_nobody(sais: Sais) -> None:
    first, second = free_port(), free_port()
    running = sais.start(first)
    _wait(lambda: _listening(first))
    pid = _get(f"http://127.0.0.1:{first}/v1/status", 30)[1]["runtime_identity"]["pid"]

    refused = sais.start(second)
    _wait(lambda: refused.poll() is not None or _listening(second))
    assert refused.poll() == 17, "the second Sai started on the same data"
    assert f"already running on port {first}" in sais.said(second)
    assert (sais.root / "data.runtimes" / "refused-by.txt").read_text() == str(first)
    assert _get(f"http://127.0.0.1:{first}/v1/status", 30)[1]["runtime_identity"]["pid"] == pid

    running.kill()
    sais.start(second)
    _wait(lambda: _listening(second))


def test_of_two_that_start_at_the_same_moment_exactly_one_runs(sais: Sais) -> None:
    ports = [free_port(), free_port()]
    pair = [sais.start(port) for port in ports]
    _wait(lambda: any(p.poll() is not None for p in pair) or all(map(_listening, ports)))
    _wait(lambda: any(map(_listening, ports)))
    assert sorted(p.poll() is None for p in pair) == [False, True]
    loser = next(p for p in pair if p.poll() is not None)
    lost = pair.index(loser)
    assert loser.returncode == 17 and f"already running on port {ports[1 - lost]}" in sais.said(ports[lost])


RACE = """
import sys, time
from pathlib import Path
from sai import erase
erase.GRACE = 0.2
time.sleep(max(0, float(sys.argv[3]) - time.time()))
data = Path(sys.argv[1])
try:
    with erase.starting(data):
        hold = erase.hold(data, int(sys.argv[2]))
    print("runs", flush=True)
    sys.stdin.read()
except erase.AlreadyOpen as exc:
    print("refused", exc.port, flush=True)
"""


def _result(proc: subprocess.Popen[str]) -> str:
    """What the process came to. On a busy machine it first says that it waits for another start."""
    assert proc.stdout
    return next((line.strip() for line in proc.stdout if not line.startswith("Waiting: ")), "")


def test_many_starts_at_once_leave_one_holder_in_every_round(tmp_path: Path) -> None:
    for _ in range(3):
        at = str(time.time() + 1.5)
        racers = {
            port: subprocess.Popen(
                [sys.executable, "-c", RACE, str(tmp_path / "data"), str(port), at],
                env=_env(),
                text=True,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                creationflags=HIDDEN,
            )
            for port in range(101, 106)
        }
        said = {port: _result(p) for port, p in racers.items()}
        for p in racers.values():
            p.communicate(timeout=30)
        runs = [port for port, line in said.items() if line == "runs"]
        assert len(runs) == 1, said
        assert all(line in ("runs", f"refused {runs[0]}") for line in said.values()), said


def _holder(data: Path, port: int) -> subprocess.Popen[str]:
    """A process that holds the data like a running Sai, until its input closes."""
    proc = subprocess.Popen(
        [sys.executable, "-c", RACE, str(data), str(port), "0"],
        env=_env(),
        text=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        creationflags=HIDDEN,
    )
    assert _result(proc) == "runs"
    return proc


def test_a_start_waits_for_a_sai_that_takes_three_seconds_to_end(sais: Sais) -> None:
    second = free_port()
    ending = _holder(sais.root / "data", 18999)
    try:
        started = sais.start(second)
        _wait(lambda: (sais.root / "data.runtimes/start.lock").exists())
        time.sleep(3)
        assert started.poll() is None and not _listening(second)
    finally:
        ending.communicate(timeout=30)
    _wait(lambda: started.poll() is not None or _listening(second))
    assert started.poll() is None, sais.said(second)


@pytest.mark.skipif(os.name == "nt", reason="Windows ends a process at once; there is no signal to stop it slowly")
def test_a_restart_waits_for_a_sai_that_is_still_ending(sais: Sais) -> None:
    first, second = free_port(), free_port()
    running = sais.start(first)
    _wait(lambda: _listening(first))
    running.send_signal(2)
    sais.start(second)
    _wait(lambda: _listening(second))


def _link(link: Path, target: Path) -> None:
    """A junction on Windows, which needs no right to make one, and a symlink elsewhere."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.fixture
def linked(tmp_path: Path) -> tuple[Path, Path]:
    """The data of one root, and the same folder as the data of another root."""
    data, other = tmp_path / "main" / "data", tmp_path / "other" / "data"
    data.mkdir(parents=True)
    other.parent.mkdir()
    _link(other, data)
    return data, other


def test_a_second_root_whose_data_is_a_link_to_the_first_does_not_start(linked: tuple[Path, Path]) -> None:
    data, other = linked
    running = _holder(data, 18999)
    sais, port = Sais(other.parent), free_port()
    try:
        refused = sais.start(port)
        _wait(lambda: refused.poll() is not None or _listening(port))
        assert refused.poll() == 17, "the second Sai started on the same data"
        assert "already running on port 18999" in sais.said(port)
        told = other.parent / "data.runtimes" / "refused-by.txt"
        assert told.read_text() == "18999", "the launchers look beside the name they started it with"
    finally:
        for proc in sais.procs:
            proc.kill()
            proc.wait(timeout=30)
        running.communicate(timeout=30)


def test_a_restore_and_a_delete_through_a_link_work_on_the_folder_itself(linked: tuple[Path, Path]) -> None:
    data, other = linked
    (data / "a.json").write_text("{}")
    archive = backup.create_backup(data, data.parent / "backups").path
    with erase.starting(data):
        running = erase.hold(data, 18999)
    with running, pytest.raises(backup.BackupError, match="18999"):
        backup.restore_backup(archive, data_dir=other, replace_live=True)
    (data / "a.json").write_text('{"later": 1}')
    backup.restore_backup(archive, data_dir=other, replace_live=True)
    assert (data / "a.json").read_text() == "{}" and erase.is_link(other)

    erase.request(other)
    assert erase.is_pending(data) and erase.run_pending(data)
    left = [path for path in data.parent.iterdir() if path.name not in ("data", "data.runtimes", "backups")]
    assert left == [] and list(data.iterdir()) == [] and not erase.is_pending(other)


def _break(path: Path, how: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if how == "a folder":
        path.mkdir()
    else:
        path.touch()
        path.chmod(stat.S_IREAD)


BROKEN = ("read-only", "a folder")


@pytest.mark.parametrize("how", BROKEN)
def test_a_start_passes_over_every_lock_file_it_cannot_open(tmp_path: Path, how: str) -> None:
    data, locks = tmp_path / "data", tmp_path / "data.runtimes"
    for name in ("18999", "18998", "start"):
        _break(locks / f"{name}.lock", how)
    with erase.starting(data):
        running = erase.hold(data, 18999)
    with running:
        assert erase.runtimes(data) == [18999]
    assert erase.runtimes(data) == []


@pytest.mark.parametrize("how", BROKEN)
def test_a_running_sai_is_seen_though_its_lock_file_is_broken(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    monkeypatch.setattr(erase, "GRACE", 0.1)
    data, locks = tmp_path / "data", tmp_path / "data.runtimes"
    _break(locks / "18999.lock", how)
    running = _holder(data, 18999)
    try:
        with pytest.raises(erase.AlreadyOpen) as refused, erase.starting(data):
            erase.hold(data, 18998)
        assert refused.value.port == 18999
    finally:
        running.communicate(timeout=30)


@contextmanager
def _program(answer: Callable[[socket.socket, int], None]) -> Iterator[int]:
    """A program on a port of this computer that reads each request and then does `answer`."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]

        def serve() -> None:
            while True:
                try:
                    conn, _ = server.accept()
                except OSError:
                    return
                with conn:
                    try:
                        conn.recv(65536)
                        answer(conn, port)
                    except OSError:
                        continue

        threading.Thread(target=serve, daemon=True).start()
        yield port


def _says(body: str) -> Callable[[socket.socket, int], None]:
    return lambda conn, port: conn.sendall(f"HTTP/1.0 200 OK\r\n\r\n{body.replace('PORT', str(port))}".encode())


def _sai_says(**more: object) -> Callable[[socket.socket, int], None]:
    identity = json.dumps({"pid": 4, "workspace_id": "w", "started_at": "now", **more})
    return _says(f'{{"ok": true, "runtime_identity": {identity[:-1]}, "port": PORT}}}}')


def _endless(conn: socket.socket, _port: int) -> None:
    conn.sendall(b"HTTP/1.0 200 OK\r\n\r\n")
    while True:
        conn.sendall(b" ")
        time.sleep(0.001)


def _silent(conn: socket.socket, _port: int) -> None:
    conn.recv(1)


def _elsewhere(conn: socket.socket, port: int) -> None:
    conn.sendall(f"HTTP/1.0 302 Found\r\nLocation: http://127.0.0.1:{port}/sai\r\n\r\n".encode())


NOT_SAI = {
    "a page": _says("<html>hello</html>"),
    "other JSON": _says('{"ok": true}'),
    "a list": _says('[{"runtime_identity": 1}]'),
    "an empty identity": _says('{"runtime_identity": {}}'),
    "deep JSON": _says("[" * 200_000),
    "bytes": lambda conn, _port: conn.sendall(bytes(range(256)) * 9),
    "nothing": lambda _conn, _port: None,
    "a redirect": _elsewhere,
    "silence": _silent,
    "no end": _endless,
}


@pytest.mark.parametrize("what", NOT_SAI)
def test_another_program_on_the_port_of_a_broken_lock_file_is_no_sai(tmp_path: Path, what: str) -> None:
    with _program(NOT_SAI[what]) as port:
        _break(tmp_path / f"data.runtimes/{port}.lock", "a folder")
        began = time.monotonic()
        assert erase.runtimes(tmp_path / "data") == []
        assert time.monotonic() - began < 5


def test_a_sai_behind_a_lock_file_nobody_can_open_counts_unless_it_has_other_data(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    for says, counts in (({}, True), ({"data": erase.identity(data)}, True), ({"data": "1:2"}, False)):
        with _program(_sai_says(**says)) as port:
            broken = tmp_path / f"data.runtimes/{port}.lock"
            _break(broken, "a folder")
            assert erase.runtimes(data) == ([port] if counts else []), says
            broken.rmdir()


def test_a_read_only_lock_that_nobody_holds_is_no_sai_though_one_answers_there(tmp_path: Path) -> None:
    with _program(_sai_says()) as port:
        _break(tmp_path / f"data.runtimes/{port}.lock", "read-only")
        assert erase.runtimes(tmp_path / "data") == []


@pytest.mark.parametrize("same", [True, False], ids=["the same data", "other data"])
def test_a_real_sai_whose_lock_file_nobody_can_open_stops_only_a_start_on_its_data(tmp_path: Path, same: bool) -> None:
    roots = [tmp_path / name for name in ("one", "two")]
    for root in roots:
        root.mkdir()
    first, second = Sais(roots[0]), Sais(roots[0] if same else roots[1])
    ports = free_port(), free_port()
    _break(second.root / f"data.runtimes/{ports[0]}.lock", "a folder")
    try:
        first.start(ports[0])
        _wait(lambda: _listening(ports[0]))
        started = second.start(ports[1])
        _wait(lambda: started.poll() is not None or _listening(ports[1]))
        assert started.poll() == (17 if same else None), second.said(ports[1])
    finally:
        for proc in first.procs + second.procs:
            proc.kill()
            proc.wait(timeout=30)


def test_a_real_start_goes_on_beside_a_program_on_the_port_of_a_broken_lock_file(sais: Sais) -> None:
    port = free_port()
    with _program(NOT_SAI["a page"]) as other:
        _break(sais.root / f"data.runtimes/{other}.lock", "a folder")
        started = sais.start(port)
        _wait(lambda: started.poll() is not None or _listening(port))
        assert started.poll() is None, sais.said(port)


def test_a_delete_marker_beside_a_link_takes_neither_restored_data_nor_the_copy_set_aside(
    linked: tuple[Path, Path],
) -> None:
    """A Sai from before ADR-161 put its marker there. The marker names no folder, and a delete cannot be undone."""
    data, other = linked
    (data / "a.json").write_text("{}")
    archive = backup.create_backup(data, data.parent / "backups").path
    (data / "later.json").write_text("{}")
    other.with_name("data.erase-pending").touch()
    backup.restore_backup(archive, data_dir=data, replace_live=True)
    with erase.starting(other):
        assert not erase.run_pending(other)
    assert not erase.is_pending(other) and (data / "a.json").exists()
    [aside] = data.parent.glob("data.before-restore-*")
    assert (aside / "later.json").exists()


def test_a_start_makes_no_folder_above_a_target_that_is_gone(linked: tuple[Path, Path]) -> None:
    data, other = linked
    data.rmdir()
    data.parent.rmdir()
    with erase.starting(other):
        pass
    assert not data.parent.exists()


def test_a_first_start_makes_its_root(tmp_path: Path) -> None:
    data = tmp_path / "new" / "root" / "data"
    with erase.starting(data):
        assert data.parent.is_dir()


def test_a_real_start_goes_on_beside_broken_lock_files(sais: Sais) -> None:
    port = free_port()
    for name in (port, 18999, 99999999):
        _break(sais.root / f"data.runtimes/{name}.lock", "a folder")
    started = sais.start(port)
    _wait(lambda: started.poll() is not None or _listening(port))
    assert started.poll() is None, sais.said(port)


@pytest.mark.parametrize("broken", ["the note", "the folder"])
def test_a_refused_start_ends_with_17_also_when_it_cannot_write(sais: Sais, broken: str) -> None:
    folder, port = sais.root / "data.runtimes", free_port()
    if broken == "the folder":
        folder.touch()
        running = None
    else:
        running = _holder(sais.root / "data", 18999)
        _break(folder / "refused-by.txt", "a folder")
    try:
        refused = sais.start(port)
        _wait(lambda: refused.poll() is not None or _listening(port))
        said = sais.said(port)
        assert refused.poll() == 17 and "Traceback" not in said
        assert ("already running on port 18999" if running else "cannot tell") in said
    finally:
        if running:
            running.communicate(timeout=30)
    assert not (sais.root / "data").exists()


def test_a_read_only_note_of_an_earlier_refusal_is_replaced(tmp_path: Path) -> None:
    note = tmp_path / "data.runtimes" / "refused-by.txt"
    _break(note, "read-only")
    replaced = os.name == "nt" or os.access(note, os.W_OK)
    erase.say_refused(tmp_path / "data", 18999)
    assert note.read_text() == ("18999" if replaced else "")

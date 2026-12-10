"""SAI-579, SAI-580: a live restore sees every Sai on this data and keeps new ones from starting
until data/ is replaced. Temp folders only; never the real data/ or 127.0.0.1:8787."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from sai import backup as bk
from sai import erase
from sai.runtime import server as srv

pytestmark = pytest.mark.quick

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def data(tmp_path: Path, monkeypatch) -> Path:
    root = tmp_path / "root"
    data = root / "data"
    (data / "context").mkdir(parents=True)
    (data / "context" / "items.jsonl").write_text('{"k": "v"}\n', encoding="utf-8")
    monkeypatch.setenv("SAI_ROOT", str(root))
    return data


@pytest.fixture
def archive(data: Path, tmp_path: Path) -> Path:
    path = bk.create_backup(data, tmp_path / "backups", ports=()).path
    (data / "context" / "items.jsonl").write_text('{"k": "newer"}\n', encoding="utf-8")
    return path


class _StoresOpen(Exception):
    pass


@pytest.fixture
def start(monkeypatch):
    """srv.serve up to the point where it opens the stores; `opened` is set when it gets there."""
    opened = threading.Event()

    def open_stores(_prefer_mock):
        opened.set()
        raise _StoresOpen

    monkeypatch.setattr(srv, "load_dotenv_once", lambda: None)
    monkeypatch.setattr(srv, "_build_core", open_stores)
    for name in ("_DATA_HOLD", "_BOUND_PORT", "_ERASE_PROBLEM"):
        monkeypatch.setattr(srv, name, None, raising=False)

    def run(port: int) -> None:
        with pytest.raises(_StoresOpen):
            srv.serve(port=port)

    run.opened = opened
    yield run
    if srv._DATA_HOLD is not None:
        srv._DATA_HOLD.close()


def _free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as s:
        return s.getsockname()[1]


def _leftovers(data: Path) -> list[str]:
    return sorted(p.name for p in data.parent.glob(f"{data.name}.*") if p.name != f"{data.name}.runtimes")


def test_restore_refuses_while_a_sai_on_another_port_has_the_data_open(data, archive, start):
    port = _free_port()
    start(port)
    out = subprocess.run(
        [sys.executable, "scripts/backup_data.py", "restore", str(archive), "--replace-live"],
        check=False,
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert out.returncode == 1 and f"Sai has this data open on 127.0.0.1:{port}" in out.stdout
    assert (data / "context" / "items.jsonl").read_text(encoding="utf-8") == '{"k": "newer"}\n'
    assert _leftovers(data) == []


def test_restore_refuses_while_a_sai_without_a_runtime_lock_answers_on_the_port(data, archive):
    with socket.create_server(("127.0.0.1", 0)) as older_sai:
        port = older_sai.getsockname()[1]
        out = subprocess.run(
            [sys.executable, "scripts/backup_data.py", "restore", str(archive), "--replace-live", "--port", str(port)],
            check=False,
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=60,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
    assert out.returncode == 1 and f"a runtime answers on port [{port}]" in out.stdout
    assert (data / "context" / "items.jsonl").read_text(encoding="utf-8") == '{"k": "newer"}\n'
    assert _leftovers(data) == []


def test_a_start_during_the_unpack_waits_until_data_is_replaced(data, archive, start, monkeypatch):
    unpacking, go_on = threading.Event(), threading.Event()
    write = Path.write_bytes

    def pause_in_the_unpack(self, payload):
        if ".restoring-" in str(self) and not unpacking.is_set():
            unpacking.set()
            go_on.wait(10)
        return write(self, payload)

    monkeypatch.setattr(Path, "write_bytes", pause_in_the_unpack)
    restore = threading.Thread(
        target=bk.restore_backup, args=(archive,), kwargs={"data_dir": data, "replace_live": True}, daemon=True
    )
    restore.start()
    assert unpacking.wait(10)
    runtime = threading.Thread(target=start, args=(_free_port(),), daemon=True)
    runtime.start()
    try:
        assert not start.opened.wait(1), "a Sai opened its stores while the restore was about to move data/"
    finally:
        go_on.set()
    restore.join(10)
    runtime.join(10)
    assert start.opened.is_set()
    assert (data / "context" / "items.jsonl").read_text(encoding="utf-8") == '{"k": "v"}\n'


def test_a_waiting_start_says_why(data, start, capsys):
    runtime = threading.Thread(target=start, args=(_free_port(),), daemon=True)
    said = ""
    with erase.starting(data):
        runtime.start()
        deadline = time.monotonic() + 10
        while "Waiting: a restore or a delete of all data" not in said and time.monotonic() < deadline:
            time.sleep(0.05)
            said += capsys.readouterr().out
        assert not start.opened.is_set()
    runtime.join(10)
    assert "Waiting: a restore or a delete of all data" in said


def test_a_restore_that_dies_mid_unpack_does_not_block_the_next_start(data, archive, start):
    dies = (
        "import os, sys\n"
        "from pathlib import Path\n"
        "from sai import backup\n"
        "Path.write_bytes = lambda *a: os._exit(3)\n"
        "backup.restore_backup(Path(sys.argv[1]), data_dir=Path(sys.argv[2]), replace_live=True)\n"
    )
    proc = subprocess.run([sys.executable, "-c", dies, str(archive), str(data)], check=False, cwd=REPO, timeout=60)
    assert proc.returncode == 3
    runtime = threading.Thread(target=start, args=(_free_port(),), daemon=True)
    runtime.start()
    assert start.opened.wait(10), "the lock of a dead restore still blocks a start"
    assert (data / "context" / "items.jsonl").read_text(encoding="utf-8") == '{"k": "newer"}\n'

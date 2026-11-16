"""Scripts that write data/ stop while the Sai that owns it listens on --port.

Each test opens its own loopback listener on a free port (never 8787) and passes that port,
so the outcome never depends on a runtime running on this machine. Temp folders only.
"""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from sai import backup as bk

REPO = Path(__file__).resolve().parents[1]


def _script(name: str):
    spec = importlib.util.spec_from_file_location(f"guard_{name}", REPO / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def busy_port():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    yield srv.getsockname()[1]
    srv.close()


@pytest.fixture
def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _stopped(exc: pytest.ExceptionInfo, port: int) -> None:
    msg = str(exc.value.code)
    assert f"127.0.0.1:{port}" in msg and "Stop Sai first" in msg


def test_require_runtime_stopped_checks_only_the_given_port(busy_port, free_port):
    with pytest.raises(SystemExit) as exc:
        bk.require_runtime_stopped(busy_port)
    _stopped(exc, busy_port)
    bk.require_runtime_stopped(free_port)  # another port listening does not block


# -- purge_records ------------------------------------------------------------


@pytest.fixture
def purge_root(tmp_path):
    root = tmp_path / "root"
    f = root / "data" / "outcomes" / "outcomes.jsonl"
    f.parent.mkdir(parents=True)
    f.write_text('{"id": "a"}\n{"id": "b"}\n', encoding="utf-8")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"outcomes": ["a"]}), encoding="utf-8")
    return root, plan


def test_purge_records_stops_while_its_sai_listens(purge_root, busy_port):
    root, plan = purge_root
    before = _tree(root)
    args = [sys.executable, str(REPO / "scripts" / "purge_records.py"), "--plan", str(plan), "--root", str(root),
            "--confirm", "--port", str(busy_port)]
    out = subprocess.run(args, capture_output=True, text=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                         timeout=60)
    assert out.returncode != 0
    assert f"127.0.0.1:{busy_port}" in out.stderr and "Stop Sai first" in out.stderr
    assert _tree(root) == before


def test_purge_records_runs_when_nothing_listens(purge_root, free_port):
    root, plan = purge_root
    pr = _script("purge_records")
    assert pr.main(["--plan", str(plan), "--root", str(root), "--confirm", "--port", str(free_port)]) == 0
    assert (root / "data" / "outcomes" / "outcomes.jsonl").read_text(encoding="utf-8") == '{"id": "b"}\n'


def test_purge_records_dry_run_is_read_only_and_not_blocked(purge_root, busy_port):
    root, plan = purge_root
    before = _tree(root)
    assert _script("purge_records").main(["--plan", str(plan), "--root", str(root), "--port", str(busy_port)]) == 0
    assert _tree(root) == before


# -- claims_check --backfill ----------------------------------------------------


def test_claims_backfill_stops_while_its_sai_listens(tmp_path, busy_port):
    root = tmp_path / "root"
    with pytest.raises(SystemExit) as exc:
        _script("claims_check").main(["--root", str(root), "--backfill", "--port", str(busy_port)])
    _stopped(exc, busy_port)
    assert not root.exists()


def test_claims_backfill_runs_when_nothing_listens_and_check_is_not_blocked(tmp_path, free_port, busy_port):
    root = tmp_path / "root"
    cc = _script("claims_check")
    assert cc.main(["--root", str(root), "--backfill", "--port", str(free_port)]) == 0
    assert cc.main(["--root", str(root), "--port", str(busy_port)]) == 0  # the read-only check


# -- ingest_knowledge -------------------------------------------------------------


def _source(tmp_path: Path) -> Path:
    src = tmp_path / "note.txt"
    src.write_text("Sai keeps sources in staging first.\n", encoding="utf-8")
    return src


def test_ingest_stops_while_its_sai_listens(tmp_path, busy_port):
    staging = tmp_path / "staging"
    with pytest.raises(SystemExit) as exc:
        _script("ingest_knowledge").main(["--source", str(_source(tmp_path)), "--staging-root", str(staging),
                                          "--port", str(busy_port)])
    _stopped(exc, busy_port)
    assert not staging.exists()


def test_ingest_runs_when_nothing_listens(tmp_path, free_port):
    staging = tmp_path / "staging"
    assert _script("ingest_knowledge").main(["--source", str(_source(tmp_path)), "--staging-root", str(staging),
                                             "--port", str(free_port)]) == 0
    assert any(staging.rglob("*"))


# -- cleanup_test_data uses the shared check ---------------------------------------


def test_cleanup_guard_uses_the_shared_check_on_its_port(busy_port, free_port):
    ctd = _script("cleanup_test_data")
    assert ctd.runtime_listening is bk.runtime_listening
    with pytest.raises(SystemExit, match=f"127.0.0.1:{busy_port}. Stop the runtime first"):
        ctd.guard_runtime_stopped(busy_port)
    ctd.guard_runtime_stopped(free_port)


# -- backup_data restore --replace-live ---------------------------------------------


def test_backup_restore_replace_live_checks_only_its_port(busy_port, free_port, tmp_path):
    from sai.paths import get_data_dir

    data = get_data_dir()
    (data / "context").mkdir(parents=True, exist_ok=True)
    (data / "context" / "items.jsonl").write_text('{"k": "v"}\n', encoding="utf-8")
    archive = bk.create_backup(data, tmp_path / "backups", ports=()).path
    bd = _script("backup_data")
    assert bd.main(["restore", str(archive), "--replace-live", "--port", str(busy_port)]) == 1
    assert not list(data.parent.glob("data.before-restore-*"))
    assert bd.main(["restore", str(archive), "--replace-live", "--port", str(free_port)]) == 0
    assert list(data.parent.glob("data.before-restore-*"))


# -- the sai CLI's writing commands ---------------------------------------------------


def _cli(*args: str):
    from sai.interfaces.cli.main import cli

    return CliRunner().invoke(cli, list(args))


@pytest.mark.parametrize("command", [
    ["record-outcome", "ep-1", "positive"],
    ["notion", "import", "abc"],
    ["youtube", "import", "dQw4w9WgXcQ", "--offline"],
    ["notebooklm", "import", "."],
])
def test_cli_writing_commands_stop_while_their_sai_listens(command, busy_port):
    result = _cli(*command, "--port", str(busy_port))
    assert result.exit_code != 0
    assert f"127.0.0.1:{busy_port}" in result.output and "Stop Sai first" in result.output


def test_cli_writing_command_runs_when_nothing_listens(free_port):
    result = _cli("record-outcome", "no-such-episode", "positive", "--port", str(free_port))
    assert "Stop Sai first" not in result.output
    assert "Episode not found" in result.output  # reached the normal path

"""TEST-ISOLATION-002 — Vite autostart and spawned runtimes fail closed.

2026-09-25: a second vite started for an isolated UI smoke ran the
sai-auto-start plugin, whose SAI_ROOT was hard-coded to the repository, and a
guardian loop wrote into the person's real data/ for ~13 minutes. Two layers
now stop that, and both are exercised here with real child processes:

1. vite: nothing is spawned unless SAI_AUTOSTART is set; `real` only for the
   repository's own root on :8787, `isolated` only for a non-real SAI_ROOT on
   another port; the ensure/restart endpoints refuse while off.
2. python: a process started with SAI_REQUIRE_ISOLATED_ROOT=1 exits before
   touching any file when its root is the person's real data.

The vite layer lives in test_test_isolation_002_vite.py (outside the quick subset).
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
UI = REPO / "ui"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if k not in ("SAI_AUTOSTART", "SAI_RUNTIME_PORT", "VITE_SAI_API", "SAI_REQUIRE_ISOLATED_ROOT")}
    # Children run with cwd=tmp_path, so `-m sai` would resolve to whatever
    # checkout is pip-installed, not this one (seen from a git worktree).
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(REPO), env.get("PYTHONPATH")) if p)
    env.update(extra)
    return env


def _get(url: str, timeout: float = 2.0) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def _listening(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


# --------------------------------------------------------------- python layer


def _guarded(args: list[str], root: str, tmp_path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, *args], cwd=tmp_path, capture_output=True, text=True, timeout=60,
        env=_env(SAI_ROOT=root, SAI_REQUIRE_ISOLATED_ROOT="1"),
    )


@pytest.mark.parametrize("variant", ["exact", "upper", "trailing", "dot-segment"])
def test_runtime_server_refuses_the_real_root(variant: str, tmp_path: Path) -> None:
    root = {"exact": str(REPO), "upper": str(REPO).upper(), "trailing": str(REPO) + os.sep,
            "dot-segment": str(REPO / "ui" / "..")}[variant]
    if variant == "upper" and not (os.path.exists(root) and os.path.samefile(root, REPO)):
        # On a case-sensitive filesystem the upper-cased path is another (missing) directory,
        # not the person's data, so there is nothing to refuse. Windows and macOS still run it.
        pytest.skip("case-sensitive filesystem: an upper-cased path is a different directory")
    port = _free_port()
    r = _guarded(["-m", "sai.runtime.server", "--port", str(port)], root, tmp_path)
    assert r.returncode != 0
    assert "ISOLATION GUARD" in r.stderr
    assert not _listening(port)


def test_runtime_server_refuses_a_root_inside_real_data(tmp_path: Path) -> None:
    r = _guarded(["-m", "sai.runtime.server", "--port", str(_free_port())], str(REPO / "data" / "scratch"), tmp_path)
    assert r.returncode != 0 and "ISOLATION GUARD" in r.stderr
    assert not (REPO / "data" / "scratch").exists()


def test_runtime_server_refuses_a_missing_root(tmp_path: Path) -> None:
    env = _env(SAI_REQUIRE_ISOLATED_ROOT="1")
    env.pop("SAI_ROOT", None)
    r = subprocess.run([sys.executable, "-m", "sai.runtime.server", "--port", str(_free_port())],
                       cwd=tmp_path, capture_output=True, text=True, timeout=60, env=env)
    assert r.returncode != 0 and "ISOLATION GUARD" in r.stderr


def test_cli_loop_refuses_the_real_root(tmp_path: Path) -> None:
    r = _guarded(["-m", "sai", "run", "--once"], str(REPO), tmp_path)
    assert r.returncode != 0 and "ISOLATION GUARD" in r.stderr


def test_isolated_root_passes_the_guard(tmp_path: Path) -> None:
    from sai.paths import assert_isolated_root

    os.environ["SAI_REQUIRE_ISOLATED_ROOT"] = "1"
    try:
        assert_isolated_root()  # conftest's SAI_ROOT is a scratch directory
    finally:
        del os.environ["SAI_REQUIRE_ISOLATED_ROOT"]


def test_windows_junction_into_real_data_is_refused(tmp_path: Path) -> None:
    if os.name != "nt":
        pytest.skip("junctions are Windows-only")
    link = tmp_path / "looks-scratch"
    made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(REPO)], capture_output=True, text=True)
    if made.returncode != 0:
        pytest.skip("cannot create a junction here")
    try:
        r = _guarded(["-m", "sai.runtime.server", "--port", str(_free_port())], str(link), tmp_path)
        assert r.returncode != 0 and "ISOLATION GUARD" in r.stderr
    finally:
        os.rmdir(link)  # removes the junction only, never its target


def test_npm_dev_is_the_only_real_opt_in() -> None:
    pkg = json.loads((UI / "package.json").read_text(encoding="utf-8"))
    assert pkg["scripts"]["start:dev"] == "node scripts/dev.mjs"
    assert pkg["scripts"]["start:prd"] == "node scripts/dev.mjs --mode prd"
    assert pkg["scripts"]["dev"] == "npm run start:dev --"
    dev = (UI / "scripts" / "dev.mjs").read_text(encoding="utf-8")
    assert "SAI_AUTOSTART: process.env.SAI_AUTOSTART || 'real'" in dev
    cfg = (UI / "vite.config.ts").read_text(encoding="utf-8")
    assert "'--loop'" not in cfg  # the guardian loop is never auto-started

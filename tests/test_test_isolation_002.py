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
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
UI = REPO / "ui"
VITE = UI / "node_modules" / "vite" / "bin" / "vite.js"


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


def _children(pid: int) -> list[str]:
    if os.name != "nt":
        return []
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"Get-CimInstance Win32_Process -Filter 'ParentProcessId={pid}' | ForEach-Object {{ $_.CommandLine }}"],
        capture_output=True, text=True, timeout=60,
    )
    return [ln for ln in out.stdout.splitlines() if ln.strip()]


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


# ----------------------------------------------------------------- vite layer

needs_vite = pytest.mark.skipif(shutil.which("node") is None or not VITE.is_file(), reason="node/vite not installed")


class Vite:
    def __init__(self, **env: str) -> None:
        self.port = _free_port()
        self.proc = subprocess.Popen(
            ["node", str(VITE), "--host", "127.0.0.1", "--port", str(self.port), "--strictPort"], cwd=UI, env=_env(**env),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                self.status = _get(self.url("/__sai/status"))[1]
                return
            except OSError:
                if self.proc.poll() is not None:
                    break
                time.sleep(0.3)
        self.close()  # never leave a half-started vite (or its children) behind
        raise RuntimeError("vite did not start")

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def close(self) -> None:
        # The whole tree this test started: `node` on PATH can be a launcher
        # whose real vite is a child, and terminate() alone left that running.
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True, timeout=30)
        else:
            self.proc.terminate()
        self.proc.wait(timeout=30)
        deadline = time.time() + 20
        while _listening(self.port) and time.time() < deadline:
            time.sleep(0.3)
        assert not _listening(self.port), "vite still listening after teardown"


@needs_vite
@pytest.mark.parametrize(
    "env, reason",
    [
        ({}, "SAI_AUTOSTART is not set"),
        ({"SAI_AUTOSTART": "real", "SAI_ROOT": "__scratch__"}, "SAI_ROOT does not match"),
        ({"SAI_AUTOSTART": "real", "VITE_SAI_API": "http://127.0.0.1:8795"}, "VITE_SAI_API"),
        ({"SAI_AUTOSTART": "isolated", "SAI_ROOT": "__repo__", "SAI_RUNTIME_PORT": "__port__"}, "real Sai data"),
        ({"SAI_AUTOSTART": "isolated", "SAI_RUNTIME_PORT": "__port__"}, "SAI_ROOT is not set"),
        ({"SAI_AUTOSTART": "isolated", "SAI_ROOT": "__scratch__", "SAI_RUNTIME_PORT": "8787"}, "port"),
        ({"SAI_AUTOSTART": "yes"}, "SAI_AUTOSTART"),
    ],
)
def test_vite_autostart_fails_closed(env: dict, reason: str, tmp_path: Path) -> None:
    port = _free_port()
    subs = {"__scratch__": str(tmp_path / "iso"), "__repo__": str(REPO), "__port__": str(port)}
    env = {k: subs.get(v, v) for k, v in env.items()}
    if "SAI_ROOT" not in env:
        env["SAI_ROOT"] = ""  # an empty value, as a shell without it would give
    vite = Vite(**env)
    try:
        assert vite.status["autostart"] == "off"
        assert reason in vite.status["reason"]
        for ep in ("/__sai/ensure", "/__sai/restart"):
            code, body = _get(vite.url(ep))
            assert code == 409 and body["ok"] is False and reason in body["runtime"]["detail"]
        time.sleep(1.0)
        assert _children(vite.proc.pid) == []  # no runtime, no loop
        assert not _listening(port)
    finally:
        vite.close()


@needs_vite
@pytest.mark.serial
def test_data_volume_route_is_off_without_the_fixtures_launch(tmp_path: Path) -> None:
    root, port = tmp_path / "iso", _free_port()
    vite = Vite(SAI_AUTOSTART="isolated", SAI_ROOT=str(root), SAI_RUNTIME_PORT=str(port),
                VITE_SAI_API=f"http://127.0.0.1:{port}")
    try:
        code, body = _get(vite.url("/__sai/volume"), timeout=10)
        assert code == 409 and body["disabled"] is True, body
    finally:
        vite.close()


@needs_vite
@pytest.mark.serial
def test_isolated_opt_in_starts_only_the_scratch_runtime(tmp_path: Path) -> None:
    root, port = tmp_path / "iso", _free_port()
    vite = Vite(SAI_AUTOSTART="isolated", SAI_ROOT=str(root), SAI_RUNTIME_PORT=str(port),
                VITE_SAI_API=f"http://127.0.0.1:{port}")
    try:
        assert vite.status["autostart"] == "isolated"
        deadline = time.time() + 60
        while not _listening(port) and time.time() < deadline:
            time.sleep(0.3)
        assert _listening(port)
        kids = _children(vite.proc.pid)
        if os.name == "nt":
            assert len(kids) == 1 and "sai.runtime.server" in kids[0] and f"--port {port}" in kids[0]
            assert not any("--loop" in k for k in kids)
        assert (root / "data").is_dir()  # the runtime wrote where it was told to
        assert _get(f"http://127.0.0.1:{port}/v1/status", timeout=10)[0] == 200
        # RUNTIME-SHUTDOWN-DEV-ONLY-001: Vite's /__sai/restart holds the token and can restart.
        before = _children(vite.proc.pid)
        code, body = _get(vite.url("/__sai/restart"), timeout=90)
        assert code == 200, body
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                if _get(f"http://127.0.0.1:{port}/v1/status", timeout=5)[0] == 200:
                    break
            except OSError:
                time.sleep(0.3)
        else:
            raise AssertionError(f"runtime did not come back after /__sai/restart: {body!r} kids_before={before!r}")
        assert body.get("ok") is True, body
    finally:
        # Direct shutdown without the Vite-held token is 404 (RUNTIME-SHUTDOWN-DEV-ONLY-001).
        # Teardown still ends the tree via vite.close().
        req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/runtime/shutdown", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json", "Origin": "http://localhost:5173"})
        try:
            urllib.request.urlopen(req, timeout=10).read()
        except (OSError, urllib.error.HTTPError):
            pass
        vite.close()
    deadline = time.time() + 20
    while _listening(port) and time.time() < deadline:
        time.sleep(0.3)
    assert not _listening(port)  # clean teardown, nothing left behind


def test_npm_dev_is_the_only_real_opt_in() -> None:
    pkg = json.loads((UI / "package.json").read_text(encoding="utf-8"))
    assert pkg["scripts"]["dev"] == "node scripts/dev.mjs"
    dev = (UI / "scripts" / "dev.mjs").read_text(encoding="utf-8")
    assert "SAI_AUTOSTART: process.env.SAI_AUTOSTART || 'real'" in dev
    cfg = (UI / "vite.config.ts").read_text(encoding="utf-8")
    assert "'--loop'" not in cfg  # the guardian loop is never auto-started

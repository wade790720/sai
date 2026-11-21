"""TEST-ISOLATION-002, vite layer: real `node vite` children fail closed.

Not in the quick subset: each case starts a real vite (up to 60 s), and local
runs failed a different set each time (WinError 10054 resets from a local
filtering proxy on loopback). In a git worktree vite's dependency cache also
goes through the ui/node_modules junction into the main checkout and is shared
with other sessions running at the same time. The full suite (CI) runs it. The python layer stays in test_test_isolation_002.py.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from tests.test_test_isolation_002 import REPO, UI, _env, _free_port, _get, _listening

VITE = UI / "node_modules" / "vite" / "bin" / "vite.js"


def _children(pid: int) -> list[str]:
    if os.name != "nt":
        return []
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"Get-CimInstance Win32_Process -Filter 'ParentProcessId={pid}' | ForEach-Object {{ $_.CommandLine }}"],
        capture_output=True, text=True, timeout=60,
    )
    return [ln for ln in out.stdout.splitlines() if ln.strip()]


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
            # A fresh vite on a busy machine can take seconds to answer; the 2 s default is for the runtime.
            code, body = _get(vite.url(ep), timeout=10)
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

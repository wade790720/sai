"""TEST-ISOLATION-002, vite layer: real `node vite` children fail closed.

Not in the quick subset: each case starts a real vite (up to 60 s), and local
runs failed a different set each time (WinError 10054 resets from a local
filtering proxy on loopback). Each vite gets its own cacheDir through
vite.fixtures.config.mts, so a worktree run never writes into the main checkout
through the ui/node_modules junction. The full suite (CI) runs it. The python layer stays in test_test_isolation_002.py.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from tests.test_test_isolation_002 import REPO, UI, _env, _free_port, _listening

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



needs_vite = pytest.mark.skipif(shutil.which("node") is None or not VITE.is_file(), reason="node/vite not installed")


def _ask(url: str, method: str = "GET", headers: dict[str, str] | None = None) -> tuple[int, bytes]:
    req = urllib.request.Request(url, method=method, headers=headers or {}, data=b"" if method == "POST" else None)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class Vite:
    def __init__(self, log: Path, **env: str) -> None:
        self.port = _free_port()
        self.log = log
        with log.open("wb") as out:
            self.proc = subprocess.Popen(
                [
                    "node",
                    str(VITE),
                    "--config",
                    "vite.fixtures.config.mts",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(self.port),
                    "--strictPort",
                ],
                cwd=UI,
                env=_env(SAI_VITE_CACHE_DIR=str(log.parent / "vite-cache"), **env),
                stdout=out,
                stderr=subprocess.STDOUT,
                stdin=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                start_new_session=os.name != "nt",
            )
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                urllib.request.urlopen(self.url("/"), timeout=2).read()
                return
            except OSError:
                if self.proc.poll() is not None:
                    break
                time.sleep(0.3)
        self.close()
        raise RuntimeError("vite did not start")

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def output(self) -> str:
        return self.log.read_text(encoding="utf-8", errors="replace")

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
        env["SAI_ROOT"] = ""
    vite = Vite(tmp_path / "vite.log", **env)
    try:
        time.sleep(1.0)
        assert "[sai-auto-start] off:" in vite.output() and reason in vite.output(), vite.output()
        assert _children(vite.proc.pid) == []
        assert not _listening(port)
    finally:
        vite.close()


@needs_vite
@pytest.mark.serial
def test_sai_routes_answer_only_this_dev_server(tmp_path: Path) -> None:
    """SAI-619 M9: any web page can send a GET or a form POST to localhost."""
    root, port = tmp_path / "iso", _free_port()
    vite = Vite(
        tmp_path / "vite.log",
        SAI_AUTOSTART="isolated",
        SAI_ROOT=str(root),
        SAI_RUNTIME_PORT=str(port),
        VITE_SAI_API=f"http://127.0.0.1:{port}",
    )
    try:
        own = f"http://127.0.0.1:{vite.port}"
        for path in ("/__sai/restart", "/__sai/ensure", "/__sai/status"):
            assert _ask(vite.url(path), headers={"Sec-Fetch-Site": "same-origin"})[0] == 404, path
        refused = [
            ("GET", {}),
            ("GET", {"Origin": "https://evil.example"}),
            ("GET", {"Sec-Fetch-Site": "cross-site"}),
            ("GET", {"Origin": f"http://127.0.0.1:{vite.port + 1}"}),
            ("POST", {}),
            ("POST", {"Sec-Fetch-Site": "same-origin"}),
            ("POST", {"Origin": "null"}),
            ("POST", {"Origin": "https://evil.example"}),
            ("PUT", {"Origin": own}),
        ]
        for method, headers in refused:
            assert _ask(vite.url("/__sai/volume/3y"), method, headers)[0] == 403, (method, headers)
        # Allowed through to the route, which is off without the fixtures launch.
        for method, headers in [
            ("GET", {"Sec-Fetch-Site": "same-origin"}),
            ("GET", {"Origin": own}),
            ("POST", {"Origin": own}),
            ("POST", {"Origin": f"http://localhost:{vite.port}"}),
        ]:
            code, body = _ask(vite.url("/__sai/volume"), method, headers)
            assert code == 409 and json.loads(body)["disabled"] is True, (method, headers, body)
    finally:
        vite.close()


@needs_vite
@pytest.mark.serial
def test_isolated_opt_in_starts_only_the_scratch_runtime(tmp_path: Path) -> None:
    root, port = tmp_path / "iso", _free_port()
    vite = Vite(
        tmp_path / "vite.log",
        SAI_AUTOSTART="isolated",
        SAI_ROOT=str(root),
        SAI_RUNTIME_PORT=str(port),
        VITE_SAI_API=f"http://127.0.0.1:{port}",
    )
    try:
        deadline = time.time() + 60
        while not _listening(port) and time.time() < deadline:
            time.sleep(0.3)
        assert _listening(port)
        kids = _children(vite.proc.pid)
        if os.name == "nt":
            assert len(kids) == 1 and "sai.runtime.server" in kids[0] and f"--port {port}" in kids[0]
            assert not any("--loop" in k for k in kids)
        assert (root / "data").is_dir()
        assert _ask(f"http://127.0.0.1:{port}/v1/status")[0] == 200
        if os.name != "nt":
            # SAI-619 M11: Ctrl+C in a terminal sends SIGINT to the whole foreground group.
            os.killpg(vite.proc.pid, signal.SIGINT)
            vite.proc.wait(timeout=30)
            deadline = time.time() + 20
            while (_listening(port) or _listening(vite.port)) and time.time() < deadline:
                time.sleep(0.3)
            assert not _listening(vite.port), "vite kept its port after Ctrl+C"
    finally:
        vite.close()
    deadline = time.time() + 20
    while _listening(port) and time.time() < deadline:
        time.sleep(0.3)
    assert not _listening(port)

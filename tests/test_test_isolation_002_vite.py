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
import re
import shutil
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from sai import erase
from tests.ports import free_port
from tests.test_test_isolation_002 import REPO, UI, _env, _listening

VITE = UI / "node_modules" / "vite" / "bin" / "vite.js"


def _started_by(pid: int, since: float) -> list[str]:
    """The command lines of the running processes that `pid`, started at `since`, started itself.

    Windows keeps the parent number of a process whose parent is gone and gives that number out again, so an older
    process is not a child. On POSIX the test starts `pid` as the leader of its own process group.
    """
    if os.name == "nt":
        query = (
            f"$since = [DateTimeOffset]::FromUnixTimeMilliseconds({int(since * 1000)}).LocalDateTime; "
            f"Get-CimInstance Win32_Process -Filter 'ParentProcessId={pid}' "
            "| Where-Object { $_.CreationDate -ge $since } | ForEach-Object { $_.CommandLine }"
        )
        cmd = ["powershell", "-NoProfile", "-Command", query]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=True).stdout
        return [ln for ln in out.splitlines() if ln.strip()]
    cmd = ["ps", "-A", "-o", "pid=,ppid=,pgid=,args="]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=True).stdout
    rows = [ln.split(None, 3) for ln in out.splitlines()]
    return [args for own, parent, group, args in rows if str(pid) in (parent, group) and own != str(pid)]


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
        self.port = 0  # the system picks it when vite listens, so no other test can take it first
        self.log = log
        self.started = time.time()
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
                    "0",
                    "--strictPort",
                ],
                cwd=UI,
                env=_env(SAI_VITE_CACHE_DIR=str(log.parent / "vite-cache"), NO_COLOR="1", **env),
                stdout=out,
                stderr=subprocess.STDOUT,
                stdin=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                start_new_session=os.name != "nt",
            )
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                if at := re.search(r"Local: +http://127\.0\.0\.1:(\d+)/", self.output()):
                    self.port = int(at[1])
                    urllib.request.urlopen(self.url("/"), timeout=2).read()
                    return
            except OSError:
                pass
            if self.proc.poll() is not None:
                break
            time.sleep(0.3)
        self.close()
        raise RuntimeError("vite did not start")

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def output(self) -> str:
        return self.log.read_text(encoding="utf-8", errors="replace")

    def children(self) -> list[str]:
        return _started_by(self.proc.pid, self.started)

    def close(self) -> None:
        # The whole tree this test started: `node` on PATH can be a launcher
        # whose real vite is a child, and terminate() alone left that running.
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True, timeout=30, check=False
            )
        else:
            self.proc.terminate()
        self.proc.wait(timeout=30)
        deadline = time.time() + 20
        while (left := self.children()) and time.time() < deadline:
            time.sleep(0.3)
        assert not left, "a process of this vite still runs after teardown"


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
    subs = {"__scratch__": str(tmp_path / "iso"), "__repo__": str(REPO), "__port__": str(free_port())}
    env = {k: subs.get(v, v) for k, v in env.items()}
    if "SAI_ROOT" not in env:
        env["SAI_ROOT"] = ""
    vite = Vite(tmp_path / "vite.log", **env)
    try:
        time.sleep(1.0)
        assert "[sai-auto-start] off:" in vite.output() and reason in vite.output(), vite.output()
        # Not "nobody listens on a free port": another test can take that port within the second above.
        assert vite.children() == []
    finally:
        vite.close()


@needs_vite
@pytest.mark.serial
def test_sai_routes_answer_only_this_dev_server(tmp_path: Path) -> None:
    """SAI-619 M9: any web page can send a GET or a form POST to localhost."""
    root, port = tmp_path / "iso", free_port()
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
@pytest.mark.parametrize("told", [True, False], ids=["port known", "port not known"])
def test_a_refused_runtime_start_gives_the_page_the_port_of_the_running_sai(tmp_path: Path, told: bool) -> None:
    """SAI-794: vite discards the output of the runtime, so the page asks vite why nothing answers."""
    root, first, port = tmp_path / "iso", free_port(), free_port()
    if not told:
        (root / "data.runtimes" / "refused-by.txt").mkdir(parents=True)
    with erase.starting(root / "data"):
        running = erase.hold(root / "data", first)
    with running:
        vite = Vite(
            tmp_path / "vite.log",
            SAI_AUTOSTART="isolated",
            SAI_ROOT=str(root),
            SAI_RUNTIME_PORT=str(port),
            VITE_SAI_API=f"http://127.0.0.1:{port}",
        )
        try:
            said, deadline = {"port": None}, time.time() + 60
            while said["port"] is None and time.time() < deadline:
                time.sleep(0.3)
                said = json.loads(_ask(vite.url("/__sai/refused-by"), headers={"Sec-Fetch-Site": "same-origin"})[1])
            assert said == {"port": first if told else 0}
            assert not _listening(port) and not (root / "data").exists()
        finally:
            vite.close()


@needs_vite
@pytest.mark.serial
def test_isolated_opt_in_starts_only_the_scratch_runtime(tmp_path: Path) -> None:
    root, port = tmp_path / "iso", free_port()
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
        kids = vite.children()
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

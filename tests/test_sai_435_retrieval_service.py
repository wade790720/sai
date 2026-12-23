"""The server started here is a MOCK script with the real server's command line and /health answer;
it loads no model. The install steps are stub commands: no pip and no network. The embedder in the core tests is the MOCK of test_retrieval_hybrid_001.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
import types
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from sai import retrieval_server
from sai.models.embedding import OpenAICompatibleEmbedding
from sai.retrieval_server import as_probability, fit_dim, load_models, repair
from sai.runtime import retrieval_install, retrieval_service
from sai.runtime.retrieval_service import RetrievalService
from tests.test_retrieval_hybrid_001 import WS, MockEmbedding, _core, _grant, _hybrid

pytestmark = pytest.mark.quick

EMBED, RERANK = "Qwen/Qwen3-Embedding-0.6B", "Qwen/Qwen3-Reranker-0.6B"
ROOT = Path(__file__).resolve().parents[1]
READ_CARD = retrieval_install.accelerator  # the `clean` fixture replaces it

STUB = """
import argparse, json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
p = argparse.ArgumentParser()
for flag in ("--host", "--port", "--embed-model", "--rerank-model"):
    p.add_argument(flag, required=True)
p.add_argument("--parent-pid", type=int)
a = p.parse_args()
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # close-per-request resets loopback connections on Windows (ADR-052)
    def do_GET(self):
        body = json.dumps({"models": {"embed": a.embed_model, "rerank": a.rerank_model}, "state": "ready"}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *args): pass
ThreadingHTTPServer((a.host, int(a.port)), H).serve_forever()
"""


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _engine(base_url: str) -> OpenAICompatibleEmbedding:
    return OpenAICompatibleEmbedding(name="local_retrieval", base_url=base_url, api_key="local", embedding_model=EMBED,
                                     dim=1024, rerank_model=RERANK, rerank_url=base_url + "/reranks")


def _local() -> OpenAICompatibleEmbedding:
    return _engine(f"http://127.0.0.1:{_free_port()}/v1")


@pytest.fixture()
def stub(tmp_path: Path, monkeypatch) -> Path:
    script = tmp_path / "server.py"
    script.write_text(STUB, encoding="utf-8")
    monkeypatch.setattr(retrieval_service, "SERVER", script)
    monkeypatch.setenv("SAI_RETRIEVAL_PYTHON", sys.executable)
    return script


@pytest.fixture()
def no_start(monkeypatch) -> None:
    monkeypatch.setattr(RetrievalService, "_spawn", lambda *a: pytest.fail("started a server"))


@pytest.fixture()
def no_install(monkeypatch) -> None:
    monkeypatch.setattr(retrieval_install.Installer, "start", lambda *a: pytest.fail("installed something"))


@pytest.fixture()
def clean(stub, tmp_path, monkeypatch) -> dict:
    """A computer with no Python for the server. `steps` are the install's stub commands, as Python code."""
    monkeypatch.delenv("SAI_RETRIEVAL_PYTHON")
    monkeypatch.setattr(retrieval_service, "DEFAULT_PYTHON", tmp_path / "missing" / "python.exe")
    monkeypatch.setattr(retrieval_install, "accelerator", lambda: "cpu")
    monkeypatch.setattr(retrieval_install, "FREE_GB", {"cpu": 0})
    monkeypatch.setattr(retrieval_install, "_env_python", lambda: Path(sys.executable))
    plan = {"steps": [("torch", "print('ok')")]}
    monkeypatch.setattr(retrieval_install, "check_command", lambda: [sys.executable, "-c", plan["steps"][-1][1]])
    monkeypatch.setattr(retrieval_install, "commands",
                        lambda _wheels: [(step, [sys.executable, "-c", code]) for step, code in plan["steps"]])
    return plan


def _until(check, seconds: float = 20):
    deadline = time.monotonic() + seconds
    while not (found := check()) and time.monotonic() < deadline:
        time.sleep(0.05)
    return found


def _wait_for(engine, state: str) -> str:
    deadline = time.monotonic() + 20
    while (seen := retrieval_service.probe(engine)) != state and time.monotonic() < deadline:
        time.sleep(0.1)
    return seen


def test_ensure_starts_the_server_on_loopback_a_second_runtime_attaches_and_stop_ends_it(stub) -> None:
    engine = _local()
    first, second = RetrievalService(engine), RetrievalService(engine)
    try:
        assert first.ensure() == "unreachable", "it is starting"
        assert first.child.args[-2:] == ["--parent-pid", str(os.getpid())]
        assert _wait_for(engine, "ours") == "ours", "the configured models answer on the configured port"
        assert first.ensure() is None
        assert second.ensure() is None and second.child is None, "a second runtime attaches instead of starting another"
        first.child.kill()
        first.child.wait(timeout=5)
        assert retrieval_service.probe(engine) == "free"
        assert first.ensure() == "unreachable", "a server that served and exited is started again at once"
        assert _wait_for(engine, "ours") == "ours"
        first.stop()
        assert first.child.poll() is not None and retrieval_service.probe(engine) == "free"
        assert first.ensure() is None and first.child.poll() is not None, "after stop() nothing starts it again"
    finally:
        first.stop()


def test_a_boot_started_server_that_crashes_in_its_first_minute_is_started_again_at_once(stub, tmp_path) -> None:
    core = _core(tmp_path, MockEmbedding())
    _grant(core)
    retriever = core.assembler.hybrid_retriever
    engine = _local()
    retriever.service = service = RetrievalService(engine)
    try:
        before = set(threading.enumerate())
        retrieval_service.on_boot(retriever)
        boot = next(t for t in set(threading.enumerate()) - before if t.name == "retrieval-server")
        boot.join(timeout=20)
        assert not boot.is_alive() and retrieval_service.probe(engine) == "ours", "the boot thread waits until it answers"
        crashed = service.child
        crashed.kill()
        crashed.wait(timeout=5)
        assert service.ensure() == "unreachable" and service.child is not crashed, "no one-minute wait after a crash"
        assert _wait_for(engine, "ours") == "ours"
    finally:
        service.stop()


def test_stop_during_the_first_build_wait_starts_no_new_server(no_start, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("SAI_RETRIEVAL_PYTHON", sys.executable)
    service = RetrievalService(_local())
    service.stop()
    started = time.monotonic()
    service.ready(timeout=10)
    assert service.child is None and time.monotonic() - started < 5, "the wait ends at stop() and starts nothing"


class _Slow(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        time.sleep(5)

    def log_message(self, *_args) -> None:
        return


def test_a_health_read_timeout_while_its_own_child_runs_counts_as_starting(no_start) -> None:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Slow)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        service = RetrievalService(_engine(f"http://127.0.0.1:{httpd.server_address[1]}/v1"))
        service.child = type("Alive", (), {"poll": lambda self: None})()
        assert service.ensure() == "unreachable", "its own server is busy loading, not another program"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_health_read_timeout_with_no_child_of_its_own_counts_as_taken(no_start) -> None:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Slow)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        service = RetrievalService(_engine(f"http://127.0.0.1:{httpd.server_address[1]}/v1"))
        assert service.child is None
        assert service.ensure() is None, "a slow program that is not ours is left alone"
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.skipif(os.name == "nt", reason="the POSIX watch compares getppid(); Windows waits on the PID itself")
def test_a_parent_pid_that_is_not_the_direct_parent_is_logged_before_the_server_exits() -> None:
    done = subprocess.run([sys.executable, "-c", "import os; from sai.retrieval_server import _exit_with; _exit_with(os.getpid())"],
                          cwd=ROOT, capture_output=True, text=True, timeout=20)
    assert done.returncode == 0 and "is not this server's parent" in done.stdout


def test_the_server_log_is_rotated_once_it_passes_its_size_cap(stub, monkeypatch) -> None:
    from sai.paths import get_data_dir

    monkeypatch.setattr(retrieval_service, "LOG_BYTES", 100)
    logs = get_data_dir() / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "retrieval_server.log").write_bytes(b"x" * 200)
    service = RetrievalService(_local())
    try:
        service.ensure()
        assert (logs / "retrieval_server.log.1").read_bytes() == b"x" * 200, "the old log is kept once"
        assert (logs / "retrieval_server.log").stat().st_size < 100, "the new start writes a fresh log"
    finally:
        service.stop()


def test_when_the_runtime_that_started_it_exits_the_other_runtime_starts_it_on_its_next_turn(stub, tmp_path) -> None:
    engine = _local()
    starter = RetrievalService(engine)
    other = _hybrid(tmp_path, embedder=engine)
    other.service = RetrievalService(engine)
    try:
        starter.ensure()
        assert _wait_for(engine, "ours") == "ours" and other.service.ensure() is None
        starter.stop()
        assert retrieval_service.probe(engine) == "free"

        found = other.retrieve(request_text="running shoes", workspace_id=WS)
        assert found.trace == {"mode": "lexical", "reason": "unreachable"}, "this turn says the server is starting"
        assert other.service.child is not None and _wait_for(engine, "ours") == "ours", "and the server is back"
    finally:
        starter.stop()
        other.service.stop()


class _Health(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # close-per-request resets loopback connections on Windows (ADR-052)
    status, body = 503, {}

    def do_GET(self) -> None:
        raw = json.dumps(self.body).encode()
        self.send_response(self.status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_args) -> None:
        return


@pytest.fixture()
def answering():
    servers = []

    def serve(status: int, body: dict) -> OpenAICompatibleEmbedding:
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), type("Handler", (_Health,), {"status": status, "body": body}))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        servers.append(httpd)
        return _engine(f"http://127.0.0.1:{httpd.server_address[1]}/v1")

    yield serve
    for httpd in servers:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.parametrize("status, body, state, reason", [
    (200, {"models": {"embed": EMBED, "rerank": RERANK}, "state": "ready"}, "ours", None),
    (200, {"models": {"embed": EMBED, "rerank": RERANK}, "state": "loading"}, "starting", "unreachable"),
    (200, {"models": {"embed": "BAAI/bge-m3", "rerank": RERANK}}, "taken", None),
    (503, {}, "taken", None),
])
def test_nothing_starts_when_the_port_already_answers(stub, no_start, answering, status, body, state, reason) -> None:
    engine = answering(status, body)
    assert retrieval_service.probe(engine) == state
    assert RetrievalService(engine).ensure() == reason


def test_a_second_server_on_a_taken_port_exits_at_once_before_it_loads_any_model() -> None:
    with socket.create_server(("127.0.0.1", 0)) as held:
        port = held.getsockname()[1]
        started = time.monotonic()
        models = ["--embed-model", EMBED, "--rerank-model", RERANK]
        command = [sys.executable, "-I", str(ROOT / "sai" / "retrieval_server.py"), "--port", str(port), *models]
        done = subprocess.run(command, capture_output=True, timeout=30)
    assert done.returncode != 0 and b"is taken" in done.stderr  # the reason beside it is in the system code page
    assert time.monotonic() - started < 10


def test_at_boot_the_server_starts_only_when_this_root_holds_a_usable_retrieval_grant(stub, tmp_path) -> None:
    core = _core(tmp_path, MockEmbedding())
    retriever = core.assembler.hybrid_retriever
    engine = _local()
    retriever.service = RetrievalService(engine)
    try:
        assert retrieval_service.on_boot(retriever) is retriever.service
        time.sleep(1)
        assert retriever.service.child is None and retrieval_service.probe(engine) == "free", "no grant, no server"

        _grant(core)
        retrieval_service.on_boot(retriever)
        assert _wait_for(engine, "ours") == "ours", "a usable grant starts it"
    finally:
        retriever.service.stop()


def test_creating_the_grant_starts_the_server_and_the_first_build_waits_for_it(stub, tmp_path, monkeypatch) -> None:
    from sai.runtime import server as srv

    core = _core(tmp_path, MockEmbedding())
    engine = _local()
    core.assembler.hybrid_retriever.service = RetrievalService(engine)
    monkeypatch.setattr(srv, "_CORE", core)
    mock = core.assembler.hybrid_retriever.embedder
    real_embed = mock.embed

    def embed(texts):
        assert retrieval_service.probe(engine) == "ours", "the build embeds only once the server answers"
        return real_embed(texts)

    monkeypatch.setattr(mock, "embed", embed)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def call(method: str, path: str, body=None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(base + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"} if data is not None else {})
        with urllib.request.urlopen(request, timeout=10) as resp:
            return json.loads(resp.read())

    try:
        view = call("GET", "/v1/library/retrieval")
        assert retrieval_service.probe(engine) == "free", "reading the consent starts nothing"
        call("POST", "/v1/library/grants", {"consent": {k: view[k] for k in ("purpose", "provider", "models", "egress_host")}})
        assert _wait_for(engine, "ours") == "ours"
        deadline = time.monotonic() + 20
        while call("GET", "/v1/library/retrieval")["index"]["pending"] and time.monotonic() < deadline:
            time.sleep(0.2)
        assert call("GET", "/v1/library/retrieval")["index"] == {"rows": 3, "pending": 0}, "the first build ran"
    finally:
        httpd.shutdown()
        httpd.server_close()
        core.assembler.hybrid_retriever.service.stop()


def test_a_server_run_by_hand_counts_as_installed(no_start, no_install, answering, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("SAI_RETRIEVAL_PYTHON", str(tmp_path / "missing" / "python.exe"))
    service = RetrievalService(answering(200, {"models": {"embed": EMBED, "rerank": RERANK}, "state": "ready"}))
    assert service.setup() == {"state": "ready"} and service.ensure() is None


def test_nothing_is_managed_for_a_hosted_server_or_no_engine() -> None:
    assert retrieval_service.local(_engine("https://retrieval.sai.example/v1")) is None
    assert retrieval_service.local(None) is None
    assert retrieval_service.local(MockEmbedding()) is None
    assert isinstance(retrieval_service.local(_engine("http://127.0.0.1:8091/v1")), RetrievalService)


def test_the_server_exits_once_its_parent_is_gone() -> None:
    # The parent passes its own PID, as the runtime does: a Windows venv launcher sits between the two.
    server = (
        "import os, socket, sys, time; from sai import retrieval_server as s; end = os._exit; "
        "os._exit = lambda code: (print('gone', flush=True), end(code)); socket.create_server = lambda *a, **k: "
        "(print('up', file=sys.stderr, flush=True), time.sleep(20), end(1)); s.main()"
    )
    parent = (
        "import os, sys, time; from subprocess import PIPE, Popen; child = Popen([sys.executable, '-c', sys.argv[1], "
        "*'--port 1 --embed-model e --rerank-model r --parent-pid'.split(), str(os.getpid())], stderr=PIPE, text=True); "
        "print(child.stderr.readline().strip(), flush=True); time.sleep(1); print('parent-done', flush=True)"
    )
    out = subprocess.check_output([sys.executable, "-c", parent, server], cwd=ROOT, text=True, timeout=60)
    assert out.split() == ["up", "parent-done", "gone"], "the server exits once its parent is gone, not before"


def test_the_server_command_names_the_configured_models_and_loopback() -> None:
    command = retrieval_service.server_command(_engine("http://127.0.0.1:8091/v1"), Path("py"))
    assert command[1:3] == ["-I", str(retrieval_service.SERVER)]
    assert command[3:] == ["--host", "127.0.0.1", "--port", "8091", "--embed-model", EMBED, "--rerank-model", RERANK]


def test_the_server_scores_on_zero_to_one_and_fits_the_asked_dimension() -> None:
    assert as_probability(0.3) == 0.3
    assert as_probability(5.0) == pytest.approx(0.9933, abs=1e-4) and as_probability(-7.0) < 0.001
    assert fit_dim([[1.0, 2.0, 3.0]], 2) == [[1.0, 2.0]] and fit_dim([[1.0]], 3) == [[1.0, 0.0, 0.0]]


def test_probe_of_an_unused_port_answers_well_before_the_old_two_seconds() -> None:
    engine = _local()
    started = time.monotonic()
    assert retrieval_service.probe(engine) == "free"
    assert time.monotonic() - started < 1.5


def test_with_no_python_the_install_runs_first_and_then_the_server_starts(clean) -> None:
    service = RetrievalService(_local())
    try:
        assert service.setup() == {"state": "absent"} and not retrieval_install.home().exists(), "a look writes nothing"
        assert service.ready(timeout=20) and service.setup() == {"state": "ready"}
        assert sorted(p.name for p in retrieval_install.home().iterdir()) == [
            retrieval_install.env_dir().name,
            "install.log",
            "step",
            "wheels.json",
        ]
    finally:
        service.stop()


def test_a_failed_step_says_why_is_not_repeated_by_a_turn_and_a_retry_recovers(clean, no_start, tmp_path) -> None:
    clean["steps"] = [("torch", "raise SystemExit('Max retries exceeded with url: /whl/cpu/torch/')")]
    engine = _local()
    turn = _hybrid(tmp_path, embedder=engine)
    turn.service = service = RetrievalService(engine)
    assert not service.ready(timeout=20)
    failed = service.setup()
    assert (failed["state"], failed["reason"]) == ("failed", "no_network")
    assert "Max retries" in Path(failed["log"]).read_text(encoding="utf-8")
    assert retrieval_service.python_path() is None, "a half-built environment is never used"

    clean["steps"] = [("torch", "print('ok')")]
    assert turn.retrieve(request_text="running shoes", workspace_id=WS).trace == {"mode": "lexical", "reason": "unreachable"}
    assert not service.installer.running() and service.setup()["state"] == "failed", "a turn downloads nothing again"
    service.retry()
    service.installer.start()
    assert _until(retrieval_service.python_path)


def test_two_runtimes_install_once_and_the_second_shows_the_step(clean, tmp_path) -> None:
    ran, go = tmp_path / "ran", tmp_path / "go"
    clean["steps"] = [("packages", f"import os, time\nopen({str(ran)!r}, 'a').write('x')\nwhile not os.path.exists({str(go)!r}): time.sleep(0.05)")]
    first, second = RetrievalService(_local()), RetrievalService(_local())
    try:
        first.ensure()
        assert _until(ran.exists)
        second.ensure()
        assert not second.installer.running() and second.setup() == {"state": "installing", "step": "packages"}
        go.touch()
        assert _until(lambda: not first.installer.running()) and ran.read_text() == "x"
        assert second.ready(timeout=20), "the second runtime uses what the first installed"
    finally:
        first.stop()
        second.stop()


def test_stop_ends_the_install_and_the_next_start_of_sai_does_it_again(clean, no_start, tmp_path) -> None:
    ran = tmp_path / "ran"
    clean["steps"] = [("torch", f"import time; open({str(ran)!r}, 'w').close(); time.sleep(60)")]
    service = RetrievalService(_local())
    service.ensure()
    assert _until(ran.exists)
    child = service.installer._child
    service.stop()
    assert child.poll() is not None and not service.installer.running() and retrieval_service.python_path() is None
    clean["steps"] = [("torch", "print('ok')")]
    RetrievalService(_local()).ensure()
    assert _until(retrieval_service.python_path)


def test_a_step_that_outlives_a_killed_runtime_still_holds_the_lock(clean, tmp_path) -> None:
    go = tmp_path / "go"
    runtime = ("import subprocess, sys; from sai.runtime.retrieval_install import _lock; "
               "subprocess.Popen([sys.executable, '-c', sys.argv[1]], stdout=_lock())")
    step = f"import os, time\nwhile not os.path.exists({str(go)!r}): time.sleep(0.05)"
    subprocess.run([sys.executable, "-c", runtime, step], cwd=ROOT, check=True, timeout=30)
    installer = retrieval_install.Installer()
    try:
        installer.start()
        assert not installer.running() and installer.step(), "nobody builds over a pip that still writes"
    finally:
        go.touch()
    assert _until(lambda: installer.step() is None)


def test_a_damaged_marker_or_a_removed_base_python_means_not_installed(clean, tmp_path) -> None:
    retrieval_install.Installer().start()
    assert _until(retrieval_install.installed_python)
    mark = retrieval_install.env_dir() / "installed.json"
    good = json.loads(mark.read_text(encoding="utf-8"))
    for bad in ({"base": str(tmp_path / "gone")}, {"v": 2}):
        mark.write_text(json.dumps({**good, **bad}), encoding="utf-8")
        assert retrieval_install.installed_python() is None
    mark.write_text("{", encoding="utf-8")
    assert retrieval_install.installed_python() is None


def test_too_little_disk_space_stops_before_any_step(clean, monkeypatch) -> None:
    monkeypatch.setattr(retrieval_install, "FREE_GB", {"cpu": 10**9})
    monkeypatch.setattr(retrieval_install, "commands", lambda _wheels: pytest.fail("ran a step"))
    service = RetrievalService(_local())
    assert not service.ready(timeout=20) and service.setup()["reason"] == "disk_full"


def test_every_pip_step_is_pinned_and_reads_one_https_index_with_no_source_builds() -> None:
    steps = [c for _step, c in retrieval_install.commands("cu124") if "pip" in c]
    assert [c[c.index("--index-url") + 1] for c in steps] == [
        "https://pypi.org/simple", "https://download.pytorch.org/whl/cu124", "https://pypi.org/simple"]
    assert all("--isolated" in c and c[c.index("--only-binary") + 1] == ":all:" for c in steps)
    assert steps[1][-2:] == ["--no-deps", "torch==2.6.0"] and all("==" in pin for pin in retrieval_install._pins())


def test_a_server_that_dies_before_it_answers_is_a_failure_with_its_reason_and_a_retry_starts_it(stub) -> None:
    good = stub.read_text(encoding="utf-8")
    stub.write_text("raise SystemExit('OSError: [Errno 28] No space left on device')", encoding="utf-8")
    service = RetrievalService(_local())
    try:
        assert not service.ready(timeout=20)
        assert (service.setup()["state"], service.setup()["reason"]) == ("failed", "disk_full")
        stub.write_text(good, encoding="utf-8")
        service.retry()
        assert service.ready(timeout=20) and service.setup() == {"state": "ready"}
    finally:
        service.stop()


def test_over_http_the_grant_installs_a_retry_needs_the_grant_and_a_revoke_ends_the_install(clean, no_start, tmp_path, monkeypatch) -> None:
    from sai.runtime import server as srv

    ran = tmp_path / "ran"
    clean["steps"] = [("torch", f"import time; open({str(ran)!r}, 'w').close(); time.sleep(60)")]
    core = _core(tmp_path, MockEmbedding())
    core.assembler.hybrid_retriever.service = service = RetrievalService(_local())
    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def call(method: str, path: str, body=None) -> tuple[int, dict]:
        request = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}/v1/library/{path}", method=method,
                                         data=json.dumps(body).encode() if body is not None else None,
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=20) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    try:
        view = call("GET", "retrieval")[1]
        assert view["setup"] is None
        assert call("POST", "retrieval/retry", {}) == (409, {"ok": False, "error": "no_grant"})
        assert not retrieval_install.home().exists(), "nothing is installed before the consent"
        grant = call("POST", "grants", {"consent": {k: view[k] for k in ("purpose", "provider", "models", "egress_host", "download")}})[1]["grant"]
        assert _until(ran.exists)
        assert call("GET", "retrieval")[1]["setup"] == {"state": "installing", "step": "torch"}
        service.installer._child.kill()
        assert _until(lambda: call("GET", "retrieval")[1]["setup"]["state"] == "failed")
        assert call("GET", "retrieval")[1]["setup"]["reason"] == "stopped"
        ran.unlink()
        assert call("POST", "retrieval/retry", {})[0] == 202 and _until(ran.exists)
        assert call("POST", f"grants/{grant['id']}/revoke", {})[0] == 200
        assert not service.installer.running(), "withdrawing the consent ends the download"
        time.sleep(2)
        assert not service.installer.running() and service.installer.failure is None
    finally:
        httpd.shutdown()
        httpd.server_close()
        service.stop()


@pytest.fixture()
def installed(clean, stub, tmp_path) -> dict:
    """Sai installed the server's Python. While `broken` exists, the import check and the server both fail; a full install removes it."""
    broken, ran = tmp_path / "broken", tmp_path / "ran"
    clean["steps"] = [("torch", f"import pathlib; open({str(ran)!r}, 'a').write('x'); pathlib.Path({str(broken)!r}).unlink(missing_ok=True)"),
                      ("packages", f"import os, sys; sys.exit('DLL load failed' if os.path.exists({str(broken)!r}) else 0)")]
    stub.write_text(f"import os, sys\nif os.path.exists({str(broken)!r}): sys.exit('DLL load failed')\n" + STUB, encoding="utf-8")
    retrieval_install.Installer().start()
    assert _until(retrieval_install.installed_python) and ran.read_text() == "x"
    return {"broken": broken, "ran": ran}


def test_a_retry_after_a_crash_builds_a_damaged_environment_again(installed) -> None:
    installed["broken"].touch()
    service = RetrievalService(_local())
    try:
        assert not service.ready(timeout=20) and service.setup()["reason"] == "stopped"
        service.retry()
        assert service.ready(timeout=20) and installed["ran"].read_text() == "xx"
    finally:
        service.stop()


def test_a_retry_after_a_crash_keeps_an_environment_that_passes_the_check(installed, stub) -> None:
    good = stub.read_text(encoding="utf-8")
    stub.write_text("raise SystemExit('a model file is gone')", encoding="utf-8")
    service = RetrievalService(_local())
    try:
        assert not service.ready(timeout=20)
        stub.write_text(good, encoding="utf-8")
        service.retry()
        assert service.ready(timeout=20) and installed["ran"].read_text() == "x", "nothing is downloaded again"
    finally:
        service.stop()


def test_a_retry_builds_again_when_the_graphics_card_now_needs_other_packages(installed, stub, monkeypatch) -> None:
    good = stub.read_text(encoding="utf-8")
    stub.write_text("raise SystemExit('CUDA error: no kernel image is available for execution on the device')", encoding="utf-8")
    service = RetrievalService(_local())
    try:
        assert not service.ready(timeout=20) and service.setup()["reason"] == "gpu"
        stub.write_text(good, encoding="utf-8")
        monkeypatch.setattr(retrieval_install, "accelerator", lambda: "cu124")
        monkeypatch.setattr(retrieval_install, "FREE_GB", {"cu124": 0})
        service.retry()
        assert service.ready(timeout=20) and installed["ran"].read_text() == "xx"
    finally:
        service.stop()


@pytest.mark.parametrize("damaged", [False, True])
@pytest.mark.parametrize("smi", ["timeout", "error", "missing"])
def test_a_retry_keeps_the_gpu_packages_when_the_graphics_card_cannot_be_read(installed, stub, monkeypatch, smi, damaged) -> None:
    mark = retrieval_install.env_dir() / "installed.json"
    mark.write_text(json.dumps({**json.loads(mark.read_text(encoding="utf-8")), "wheels": "cu124"}), encoding="utf-8")
    monkeypatch.setattr(retrieval_install, "FREE_GB", {"cpu": 0, "cu124": 0})
    good = stub.read_text(encoding="utf-8")
    stub.write_text("raise SystemExit('the driver is being updated')", encoding="utf-8")

    def run(command, **_options) -> subprocess.CompletedProcess:
        if smi == "timeout":
            raise subprocess.TimeoutExpired(command, 20)
        return subprocess.CompletedProcess(command, 9, "NVIDIA-SMI has failed", "")

    service = RetrievalService(_local())
    try:
        assert not service.ready(timeout=20)
        stub.write_text(good, encoding="utf-8")
        if damaged:
            installed["broken"].touch()
        monkeypatch.setattr(retrieval_install, "accelerator", READ_CARD)
        monkeypatch.setattr(retrieval_install.shutil, "which", lambda _name: None if smi == "missing" else "nvidia-smi")
        monkeypatch.setattr(retrieval_install.subprocess, "run", run)
        service.retry()
        assert service.ready(timeout=20) and installed["ran"].read_text() == ("xx" if damaged else "x")
        assert json.loads(mark.read_text(encoding="utf-8"))["wheels"] == "cu124"
    finally:
        service.stop()


def test_a_retry_after_a_stopped_gpu_rebuild_keeps_the_gpu_packages_when_the_card_cannot_be_read(
    installed, clean, monkeypatch, tmp_path
) -> None:
    mark = retrieval_install.env_dir() / "installed.json"
    mark.write_text(json.dumps({**json.loads(mark.read_text(encoding="utf-8")), "wheels": "cu124"}), encoding="utf-8")
    monkeypatch.setattr(retrieval_install, "FREE_GB", {"cpu": 0, "cu124": 0})
    monkeypatch.setattr(retrieval_install, "accelerator", lambda: None)  # nvidia-smi is missing, fails or times out
    built, rebuilding = [], tmp_path / "rebuilding"
    steps = clean["steps"]
    clean["steps"] = [("torch", f"import time; open({str(rebuilding)!r}, 'w').close(); time.sleep(60)"), steps[1]]

    def commands(wheels: str) -> list[tuple[str, list[str]]]:
        built.append(wheels)
        return [(step, [sys.executable, "-c", code]) for step, code in clean["steps"]]

    monkeypatch.setattr(retrieval_install, "commands", commands)
    installed["broken"].touch()
    service = RetrievalService(_local())
    try:
        assert not service.ready(timeout=20)
        service.retry()
        service.ensure()
        assert _until(rebuilding.exists), "the rebuild runs"
    finally:
        service.stop()
    assert built == ["cu124"] and not mark.exists()

    clean["steps"] = steps
    service = RetrievalService(_local())
    try:
        service.retry()
        assert service.ready(timeout=20)
        assert built == ["cu124", "cu124"] and json.loads(mark.read_text(encoding="utf-8"))["wheels"] == "cu124"
    finally:
        service.stop()


@pytest.mark.parametrize("started", [{"wheels": "cu124", "env": "env-other-pins"}, {"wheels": "rocm", "env": None}])
def test_wheels_a_build_started_with_count_only_for_its_own_pins_and_a_known_build(clean, monkeypatch, started) -> None:
    started = {**started, "env": started["env"] or retrieval_install.env_dir().name}
    retrieval_install.home().mkdir(parents=True)
    (retrieval_install.home() / "wheels.json").write_text(json.dumps(started), encoding="utf-8")
    monkeypatch.setattr(retrieval_install, "accelerator", lambda: None)
    monkeypatch.setattr(retrieval_install, "FREE_GB", {"cpu": 0, "cu124": 0})
    built = []

    def commands(wheels: str) -> list[tuple[str, list[str]]]:
        built.append(wheels)
        return [(step, [sys.executable, "-c", code]) for step, code in clean["steps"]]

    monkeypatch.setattr(retrieval_install, "commands", commands)
    retrieval_install.Installer().start()
    assert _until(retrieval_install.installed_python) and built == ["cpu"]


@pytest.mark.parametrize("card", ["cpu", "cu124"])
def test_a_good_environment_counts_again_when_sai_itself_runs_on_a_newer_python(installed, stub, monkeypatch, card) -> None:
    good = stub.read_text(encoding="utf-8")
    stub.write_text("raise SystemExit('crashed once')", encoding="utf-8")
    service = RetrievalService(_local())
    try:
        assert not service.ready(timeout=20)
        stub.write_text(good, encoding="utf-8")
        monkeypatch.setattr(retrieval_install, "PYTHONS", ((3, 0), (3, 1)))
        monkeypatch.setattr(retrieval_install, "accelerator", lambda: card)
        service.retry()
        assert service.ready(timeout=20) and installed["ran"].read_text() == "x"
    finally:
        service.stop()


def test_a_damaged_environment_is_not_built_again_with_a_python_that_torch_does_not_support(installed, monkeypatch) -> None:
    installed["broken"].touch()
    service = RetrievalService(_local())
    assert not service.ready(timeout=20)
    monkeypatch.setattr(retrieval_install, "PYTHONS", ((3, 0), (3, 1)))
    service.retry()
    assert not service.ready(timeout=20) and service.setup()["reason"] == "python" and installed["ran"].read_text() == "x"


def test_a_check_that_names_another_cause_does_not_download_the_packages_again(installed, clean) -> None:
    installed["broken"].touch()
    service = RetrievalService(_local())
    try:
        assert not service.ready(timeout=20)
        clean["steps"][-1] = ("packages", "raise SystemExit('Microsoft Visual C++ Redistributable is not installed')")
        service.retry()
        assert not service.ready(timeout=20) and service.setup()["reason"] == "vc_redist" and installed["ran"].read_text() == "x"
        clean["steps"][-1] = ("packages", "print('ok')")
        installed["broken"].unlink()
        service.retry()
        assert service.ready(timeout=20) and installed["ran"].read_text() == "x"
    finally:
        service.stop()


def test_a_python_that_a_person_provides_is_never_checked_or_built_again(installed, no_install, monkeypatch) -> None:
    monkeypatch.setenv("SAI_RETRIEVAL_PYTHON", sys.executable)
    installed["broken"].touch()
    service = RetrievalService(_local())
    assert not service.ready(timeout=20)
    service.retry()
    assert not service.ready(timeout=20) and retrieval_install.installed_python()


def test_the_import_check_fails_on_a_package_file_that_changed_after_the_install(tmp_path) -> None:
    import base64
    import hashlib

    site = tmp_path / "site"
    (site / "pkg-1.dist-info").mkdir(parents=True)
    for name in ("torch", "sentence_transformers", "fastapi", "uvicorn"):
        (site / f"{name}.py").write_text("", encoding="utf-8")
    (site / "kernels.dll").write_bytes(b"good")
    digest = base64.urlsafe_b64encode(hashlib.sha256(b"good").digest()).rstrip(b"=").decode()
    (site / "pkg-1.dist-info" / "METADATA").write_text("Name: pkg\nVersion: 1\n", encoding="utf-8")
    (site / "pkg-1.dist-info" / "RECORD").write_text(f"kernels.dll,sha256={digest},4\npkg-1.dist-info/RECORD,,\n", encoding="utf-8")

    def check() -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-S", "-c", f"import sys; sys.path.insert(0, {str(site)!r})\n" + retrieval_install.CHECK],
                              capture_output=True, text=True, timeout=30)

    assert check().returncode == 0
    (site / "kernels.dll").write_bytes(b"zero")
    assert check().returncode and "kernels.dll" in check().stderr
    (site / "kernels.dll").unlink()
    assert check().returncode and "kernels.dll" in check().stderr


def test_an_isolated_runtime_keeps_its_environment_under_its_own_root(monkeypatch) -> None:
    monkeypatch.delenv("SAI_RETRIEVAL_HOME")
    assert retrieval_install.home() == Path.home() / ".sai" / "retrieval"
    monkeypatch.setenv("SAI_REQUIRE_ISOLATED_ROOT", "1")
    assert retrieval_install.home() == Path(os.environ["SAI_ROOT"]).resolve() / "retrieval"


@pytest.mark.parametrize("card, wheels", [
    ("8192, 8.6, 610.88", "cu124"), ("24564, 8.9, 551.61\n2048, 3.5, 551.61", "cu124"),
    ("16303, 12.0, 610.88", "cpu"), ("12288, 3.5, 610.88", "cpu"), ("2048, 8.6, 610.88", "cpu"), ("8192, 8.6, 472.12", "cpu"),
    ("8192, [N/A], 610.88", None), ("", None),
])
def test_only_a_card_and_driver_that_the_pinned_torch_supports_get_the_cuda_packages(monkeypatch, card, wheels) -> None:
    monkeypatch.setattr(retrieval_install.shutil, "which", lambda _name: "nvidia-smi")
    monkeypatch.setattr(retrieval_install.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, card + "\n", ""))
    assert retrieval_install.accelerator() == wheels


class _Model:
    """MOCK of both model classes. `fails` is what raises."""
    fails, worked = "", []

    def __init__(self, name, device, local_files_only=False, **_options) -> None:
        self.worked.append(f"load {'cache' if local_files_only else 'network'}")
        if self.fails == "load":
            raise sys.modules["torch"].OutOfMemoryError("CUDA out of memory. Tried to allocate 2.00 MiB")

    def _work(self, what: str) -> list[float]:
        if self.fails == what:
            raise RuntimeError("CUDA error: no kernel image is available for execution on the device")
        self.worked.append(what)
        return [0.5]

    def encode(self, *_a, **_k) -> list[float]:
        return self._work("embed")

    def predict(self, *_a, **_k) -> list[float]:
        return self._work("rank")

    def get_embedding_dimension(self) -> int:
        return 1024


@pytest.mark.parametrize("fails", ["", "embed", "rank", "load"])
def test_the_server_is_ready_only_after_one_embedding_and_one_ranking_worked(monkeypatch, fails) -> None:
    model = type("Model", (_Model,), {"fails": fails, "worked": []})
    torch = types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: True), float32="float32",
                                  OutOfMemoryError=type("OutOfMemoryError", (RuntimeError,), {}))
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=model, CrossEncoder=model))
    monkeypatch.setitem(sys.modules, "huggingface_hub", _Cache())
    downloading = threading.Event()
    if not fails:
        assert load_models(EMBED, RERANK, None, downloading)["device"] == "cuda"
        assert model.worked == ["load cache", "load cache", "embed", "rank"]
        return
    with pytest.raises(RuntimeError) as failed:
        load_models(EMBED, RERANK, None, downloading)
    assert retrieval_install.reason_in(str(failed.value)) == "gpu"
    assert "load network" not in model.worked and not downloading.is_set(), "a full card is not a missing model"


class _Cache:
    """MOCK of huggingface_hub over a cache that holds one revision of each model; `damaged` are its bad files."""

    errors = types.SimpleNamespace(HfHubHTTPError=ConnectionRefusedError)

    def __init__(self, *damaged: tuple[str, str], cached: bool = True, ref: str = "cached-commit", refused: bool = False) -> None:
        self.damaged, self.cached, self.ref, self.refused, self.fetched = set(damaged), cached, ref, refused, []

    def try_to_load_from_cache(self, repo_id: str, filename: str) -> None:
        return None

    def verify_repo_checksums(self, repo_id: str, revision: str) -> types.SimpleNamespace:
        if self.refused:
            raise self.errors.HfHubHTTPError("404: no such revision")
        if not self.cached:
            raise ValueError("Repo is not present in cache")
        return types.SimpleNamespace(revision=self.ref, mismatches=[{"path": p} for repo, p in sorted(self.damaged) if repo == repo_id])

    def hf_hub_download(self, repo_id: str, filename: str, revision: str, force_download: bool) -> None:
        assert force_download, "without it Hugging Face keeps the file that is there"
        self.fetched.append((repo_id, filename, revision))
        self.damaged.discard((repo_id, filename))

    def model(self, name, device, local_files_only=False, revision=None, **_options) -> _Model:
        if (local_files_only and not self.cached) or any(repo == name for repo, _path in self.damaged):
            raise ValueError("header too large")
        self.revision = revision
        return _Model(name, device, local_files_only)


@pytest.mark.parametrize("cache, fetched, revision", [
    (_Cache((RERANK, "model.safetensors"), ("BAAI/bge-m3", "model.safetensors")), [(RERANK, "model.safetensors", "cached-commit")], "cached-commit"),
    (_Cache(cached=False), [], None),
    (_Cache(cached=False, refused=True), [], None),
])
def test_the_server_downloads_only_the_damaged_files_of_its_own_models_again(monkeypatch, cache, fetched, revision) -> None:
    others = {file for file in cache.damaged if file[0] not in (EMBED, RERANK)}
    torch = types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: True), OutOfMemoryError=MemoryError)
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=cache.model, CrossEncoder=cache.model))
    monkeypatch.setitem(sys.modules, "huggingface_hub", cache)
    assert load_models(EMBED, RERANK, None, threading.Event())["dim"] == 1024
    assert (cache.fetched, cache.revision, cache.damaged) == (fetched, revision, others)


class _Files(_Cache):
    """The same over real files. Their models load whatever the weights hold."""

    def __init__(self, hub: Path, links: bool) -> None:
        super().__init__()
        self.hub, self.links = hub, links
        for name in (EMBED, RERANK):
            self.write(name, f"weights of {name}".encode())

    def file(self, name: str) -> Path:
        return self.hub / name / "snapshots" / f"commit-{name[5:]}" / "model.safetensors"

    def write(self, name: str, content: bytes) -> None:
        file = self.file(name)
        file.parent.mkdir(parents=True, exist_ok=True)
        if self.links and not file.is_symlink():
            blob = self.hub / name / hashlib.sha256(content).hexdigest()
            blob.touch()
            try:
                file.symlink_to(blob)
            except OSError:
                pytest.skip("this Windows account cannot make symlinks")
        file.write_bytes(content)

    def try_to_load_from_cache(self, repo_id: str, filename: str) -> str:
        return str(self.file(repo_id).with_name(filename))

    def hf_hub_download(self, repo_id: str, filename: str, revision: str, force_download: bool) -> None:
        super().hf_hub_download(repo_id, filename, revision, force_download)
        self.write(repo_id, f"weights of {repo_id}".encode())

    def model(self, name, device, local_files_only=False, revision=None, **_options) -> _Model:
        return _Model(name, device, local_files_only)


@pytest.mark.parametrize("links", [True, False])
@pytest.mark.parametrize("name", [EMBED, RERANK])
def test_weights_that_are_damaged_but_still_load_are_downloaded_again_before_the_server_is_ready(monkeypatch, tmp_path, name, links) -> None:
    cache = _Files(tmp_path, links)
    if not links:
        monkeypatch.setattr(retrieval_server, "CHECKSUMS", {
            f"commit-{n[5:]}/model.safetensors": hashlib.sha256(f"weights of {n}".encode()).hexdigest() for n in (EMBED, RERANK)}, raising=False)
    torch = types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: True), OutOfMemoryError=MemoryError)
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=cache.model, CrossEncoder=cache.model))
    monkeypatch.setitem(sys.modules, "huggingface_hub", cache)
    load_models(EMBED, RERANK, None, threading.Event())
    assert cache.fetched == [], "good files are not downloaded again"

    good = cache.file(name).read_bytes()
    cache.write(name, good[:-4] + bytes(4))
    cache.damaged = {(name, "model.safetensors")}
    load_models(EMBED, RERANK, None, threading.Event())
    assert cache.fetched == [(name, "model.safetensors", "cached-commit")]
    assert cache.file(name).read_bytes() == good

    cache.write(name, good[:-4] + bytes(4))
    cache.refused = True  # the model still loads from the cache
    with pytest.raises(RuntimeError, match=f"{name} in the Hugging Face cache are damaged"):
        load_models(EMBED, RERANK, None, threading.Event())

    monkeypatch.setattr(cache, "verify_repo_checksums", lambda *_a, **_k: (_ for _ in ()).throw(OSError("no network")))
    with pytest.raises(OSError, match="no network"):
        load_models(EMBED, RERANK, None, threading.Event())


def test_a_large_file_that_cannot_be_read_does_not_count_as_damaged(monkeypatch, tmp_path) -> None:
    cache = _Files(tmp_path, links=False)
    cache.file(EMBED).with_name("unused.bin").mkdir()
    monkeypatch.setattr(retrieval_server, "CHECKSUMS", {f"commit-{EMBED[5:]}/unused.bin": "0" * 64})
    monkeypatch.setitem(sys.modules, "huggingface_hub", cache)
    assert not retrieval_server.damaged(EMBED)


def test_an_empty_ref_in_the_model_cache_asks_the_hub_for_the_current_revision(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "huggingface_hub", _Cache(ref=""))
    assert repair(EMBED) is None


def test_the_loser_of_a_port_race_waits_for_the_winner(stub, answering, monkeypatch) -> None:
    body = {"models": {"embed": EMBED, "rerank": RERANK}, "state": "loading"}
    service = RetrievalService(answering(200, body))
    service._spawned_at = time.monotonic()  # its own server found the port taken and exited
    threading.Timer(2, body.update, [{"state": "ready"}]).start()
    assert service.ready(timeout=20)


def test_pip_is_set_up_in_its_own_step_whose_children_hold_the_lock(clean, tmp_path) -> None:
    ran, go = tmp_path / "ran", tmp_path / "go"
    child = f"import os, time\nopen({str(ran)!r}, 'w').close()\nwhile not os.path.exists({str(go)!r}): time.sleep(0.05)"
    clean["steps"] = [("environment", f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}], check=True)")]  # as ensurepip runs pip
    installer = retrieval_install.Installer()
    try:
        installer.start()
        assert _until(ran.exists)
        installer.cancel()
        again = retrieval_install.Installer()
        again.start()
        assert not again.running() and again.step(), "pip still writes in the environment"
    finally:
        go.touch()
    assert _until(lambda: installer.step() is None)


def test_venv_itself_runs_no_pip() -> None:
    made, pip = (command for _step, command in retrieval_install.commands("cpu")[:2])
    assert "--without-pip" in made and pip[-2:] == ["-m", "ensurepip"]


def test_a_checkout_with_other_pins_builds_beside_and_replaces_nothing(clean, tmp_path, monkeypatch) -> None:
    retrieval_install.Installer().start()
    assert _until(retrieval_install.installed_python)
    with monkeypatch.context() as other:
        pins = tmp_path / "pins.txt"
        pins.write_text("torch==9.9.9\n", encoding="utf-8")
        other.setattr(retrieval_install, "REQUIREMENTS", pins)
        assert retrieval_install.installed_python() is None
        _until(lambda: retrieval_install.Installer().step() is None)
        retrieval_install.Installer().start()
        assert _until(retrieval_install.installed_python)
    assert retrieval_install.installed_python(), "the first checkout still has its own"


def _consent(core, *, download: bool) -> dict:
    view = core.library_jobs.retrieval_preview()
    return {k: view[k] for k in ("purpose", "provider", "models", "egress_host", *(["download"] if download else []))}


def test_a_grant_that_never_named_the_download_asks_instead_of_installing(clean, stub, tmp_path) -> None:
    core = _core(tmp_path, MockEmbedding())
    retriever, jobs = core.assembler.hybrid_retriever, core.library_jobs
    retriever.service = service = RetrievalService(_local())
    try:
        old = jobs.grant(consent=_consent(core, download=False))
        assert old["download"] is None
        assert not service.ready(timeout=20, wanted=retriever.consented, may_install=retriever.may_install)
        retrieval_service.on_boot(retriever)
        time.sleep(2)
        assert not retrieval_install.home().exists()
        view = jobs.retrieval_preview()
        assert (view["problem"], view["setup"]) == ("download", {"state": "absent"})

        with pytest.raises(Exception, match="consent_mismatch"):
            jobs.grant(consent={**_consent(core, download=True), "download": "other pins"})
        jobs.grant(consent=_consent(core, download=True))
        assert service.ready(timeout=20, wanted=retriever.consented, may_install=retriever.may_install)
        assert jobs.retrieval_preview()["problem"] is None
    finally:
        service.stop()


def test_a_grant_from_before_the_download_notice_goes_on_with_a_python_that_exists(stub, no_install, tmp_path) -> None:
    core = _core(tmp_path, MockEmbedding())
    retriever, jobs = core.assembler.hybrid_retriever, core.library_jobs
    retriever.service = RetrievalService(_local())
    try:
        row = jobs.grant(consent=_consent(core, download=False))
        rows = jobs.grants_file.read_text(encoding="utf-8")
        jobs.grants_file.write_text(rows.replace(', "download": null', ""), encoding="utf-8")
        assert "download" not in jobs.get_grant(row["id"]), "the row as stored before this field"
        retrieval_service.on_boot(retriever)
        assert _wait_for(retriever.service.engine, "ours") == "ours"
        assert jobs.retrieval_preview()["problem"] is None
    finally:
        retriever.service.stop()


def test_the_library_benchmark_says_which_python_is_missing_and_installs_nothing(clean, no_install, tmp_path, monkeypatch) -> None:
    from sai.runtime import server as srv
    from scripts import library_benchmark as bench

    core = _core(tmp_path, MockEmbedding())
    core.assembler.hybrid_retriever.service = RetrievalService(_local())
    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    run = bench.Bench.__new__(bench.Bench)
    run.rt = bench.Runtime(f"http://127.0.0.1:{httpd.server_address[1]}", timeout=20)
    try:
        with pytest.raises(RuntimeError, match="SAI_RETRIEVAL_PYTHON"):
            run.do_index()
    finally:
        httpd.shutdown()
        httpd.server_close()

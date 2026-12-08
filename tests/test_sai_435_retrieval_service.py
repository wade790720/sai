"""SAI-435. The runtime starts Sai's own retrieval server on this computer only when a retrieval grant
needs it, installs its Python first when there is none, shares it with another runtime and starts it again
when it is gone.

The server started here is a MOCK script with the real server's command line and /health answer;
it loads no model. The install steps are stub commands: no pip and no network. The embedder in the core tests is the MOCK of test_retrieval_hybrid_001.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from sai.models.embedding import OpenAICompatibleEmbedding
from sai.retrieval_server import as_probability, fit_dim
from sai.runtime import retrieval_install, retrieval_service
from sai.runtime.retrieval_service import RetrievalService
from tests.test_retrieval_hybrid_001 import WS, MockEmbedding, _core, _grant, _hybrid

pytestmark = pytest.mark.quick

EMBED, RERANK = "Qwen/Qwen3-Embedding-0.6B", "Qwen/Qwen3-Reranker-0.6B"
ROOT = Path(__file__).resolve().parents[1]

STUB = '''
import argparse, json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
p = argparse.ArgumentParser()
for flag in ("--host", "--port", "--embed-model", "--rerank-model"):
    p.add_argument(flag, required=True)
p.add_argument("--parent-pid", type=int)
a = p.parse_args()
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"models": {"embed": a.embed_model, "rerank": a.rerank_model}, "state": "ready"}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args):
        pass
ThreadingHTTPServer((a.host, int(a.port)), H).serve_forever()
'''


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
        done = subprocess.run([sys.executable, "-I", str(ROOT / "sai" / "retrieval_server.py"), "--port", str(port),
                               "--embed-model", EMBED, "--rerank-model", RERANK],
                              capture_output=True, text=True, timeout=30)
    assert done.returncode != 0 and "is taken" in done.stderr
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
    # The watcher is the parent's own child, as the server is the runtime's. Both share the parent's stdout,
    # so the pipe reaches EOF only once both have exited; the watcher says "gone" as it exits.
    watcher = ("import os, sys; from sai.retrieval_server import _exit_with; real = os._exit; "
               "os._exit = lambda code: (print('gone', flush=True), real(code)); _exit_with(os.getppid())")
    parent = ("import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', sys.argv[1]], stdout=sys.stdout); "
              "time.sleep(3); print('parent-done', flush=True)")
    proc = subprocess.Popen([sys.executable, "-c", parent, watcher], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    try:
        out, _ = proc.communicate(timeout=20)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert out.split() == ["parent-done", "gone"], "the server exits by itself once its parent is gone, not before"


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
        assert sorted(p.name for p in retrieval_install.home().iterdir()) == ["install.log", "installed.json", "step"]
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


def test_other_pins_or_a_removed_base_python_mean_not_installed(clean, tmp_path, monkeypatch) -> None:
    retrieval_install.Installer().start()
    assert _until(retrieval_install.installed_python)
    mark = retrieval_install.home() / "installed.json"
    good = json.loads(mark.read_text(encoding="utf-8"))
    for bad in ({"pins": "other"}, {"base": str(tmp_path / "gone")}, {"v": 2}):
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
        grant = call("POST", "grants", {"consent": {k: view[k] for k in ("purpose", "provider", "models", "egress_host")}})[1]["grant"]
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

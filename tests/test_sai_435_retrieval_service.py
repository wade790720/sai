"""SAI-435. The runtime starts Sai's own retrieval server on this computer and stops it with itself.

The server started here is a MOCK script with the real server's command line and /health answer;
it loads no model.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from sai.models.embedding import OpenAICompatibleEmbedding
from sai.retrieval_server import as_probability, fit_dim
from sai.runtime import retrieval_service

pytestmark = pytest.mark.quick

EMBED, RERANK = "Qwen/Qwen3-Embedding-0.6B", "Qwen/Qwen3-Reranker-0.6B"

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
        body = json.dumps({"models": {"embed": a.embed_model, "rerank": a.rerank_model}}).encode()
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


@pytest.fixture()
def stub(tmp_path: Path, monkeypatch) -> Path:
    script = tmp_path / "server.py"
    script.write_text(STUB, encoding="utf-8")
    monkeypatch.setattr(retrieval_service, "SERVER", script)
    monkeypatch.setenv("SAI_RETRIEVAL_PYTHON", sys.executable)
    return script


def _wait_for(engine, state: str) -> str:
    deadline = time.monotonic() + 20
    while (seen := retrieval_service.probe(engine)) != state and time.monotonic() < deadline:
        time.sleep(0.1)
    return seen


def test_the_runtime_starts_the_server_on_loopback_and_stops_it(stub) -> None:
    engine = _engine(f"http://127.0.0.1:{_free_port()}/v1")
    child = retrieval_service.start(engine)
    try:
        assert child is not None
        assert child.args[-2:] == ["--parent-pid", str(os.getpid())]
        assert _wait_for(engine, "ours") == "ours", "the configured models answer on the configured port"
        assert retrieval_service.start(engine) is None, "a second runtime attaches instead of starting another"
    finally:
        retrieval_service.stop(child)
    assert child.poll() is not None and retrieval_service.probe(engine) == "free"


def test_the_server_exits_once_its_parent_is_gone() -> None:
    parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3)"])
    watcher = subprocess.Popen([sys.executable, "-c", "import sys; from sai.retrieval_server import _exit_with; "
                                "_exit_with(int(sys.argv[1]))", str(parent.pid)],
                               cwd=Path(__file__).resolve().parents[1])
    try:
        assert watcher.wait(timeout=20) == 0, "the server exits by itself once its parent is gone"
        assert parent.poll() is not None, "and not before"
    finally:
        parent.wait(timeout=10)
        if watcher.poll() is None:
            watcher.kill()


class _Foreign(BaseHTTPRequestHandler):
    status, models = 503, None

    def do_GET(self) -> None:  # noqa: N802 — BaseHTTPRequestHandler API
        body = json.dumps({"models": self.models}).encode()
        self.send_response(self.status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args) -> None:
        return


@pytest.mark.parametrize("status, models, state", [
    (200, {"embed": EMBED, "rerank": RERANK}, "ours"),
    (200, {"embed": "BAAI/bge-m3", "rerank": RERANK}, "taken"),
    (503, None, "taken"),
])
def test_nothing_starts_when_the_port_already_answers(stub, monkeypatch, status, models, state) -> None:
    handler = type("Handler", (_Foreign,), {"status": status, "models": models})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("started a server"))
    try:
        engine = _engine(f"http://127.0.0.1:{httpd.server_address[1]}/v1")
        assert retrieval_service.probe(engine) == state
        assert retrieval_service.start(engine) is None
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_nothing_starts_for_a_hosted_server_or_without_the_servers_python(stub, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("started a server"))
    assert retrieval_service.start(_engine("https://retrieval.sai.example/v1")) is None
    assert retrieval_service.start(None) is None
    monkeypatch.setenv("SAI_RETRIEVAL_PYTHON", str(tmp_path / "missing" / "python.exe"))
    assert retrieval_service.start(_engine(f"http://127.0.0.1:{_free_port()}/v1")) is None


def test_the_server_command_names_the_configured_models_and_loopback() -> None:
    command = retrieval_service.server_command(_engine("http://127.0.0.1:8091/v1"), Path("py"))
    assert command[1:3] == ["-I", str(retrieval_service.SERVER)]
    assert command[3:] == ["--host", "127.0.0.1", "--port", "8091", "--embed-model", EMBED, "--rerank-model", RERANK]


def test_the_server_scores_on_zero_to_one_and_fits_the_asked_dimension() -> None:
    assert as_probability(0.3) == 0.3
    assert as_probability(5.0) == pytest.approx(0.9933, abs=1e-4) and as_probability(-7.0) < 0.001
    assert fit_dim([[1.0, 2.0, 3.0]], 2) == [[1.0, 2.0]] and fit_dim([[1.0]], 3) == [[1.0, 0.0, 0.0]]

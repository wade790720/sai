"""AUDIT-007: reject a multiline secret, bound GET limits, back off a failed job."""

from __future__ import annotations

import json
import threading
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

import pytest

from sai.models import secrets
from sai.runtime.cognition_worker import CognitionWorker


@pytest.fixture()
def httpd():
    from sai.runtime import server as srv

    server = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        # GET/POST through the live handler starts the process-wide worker.
        # Stop it here so later tests still see a single cognition-worker thread.
        srv.reset_core()


def _exchange(conn: HTTPConnection, method: str, path: str, body: bytes | None = None) -> tuple[int, bytes]:
    headers = {
        "Origin": "http://127.0.0.1:5173",
        "Content-Type": "application/json",
        "Connection": "keep-alive",
    }
    conn.request(method, path, body=body, headers=headers)
    response = conn.getresponse()
    return response.status, response.read()


def test_newline_secret_returns_400_and_leaves_env_local(tmp_path, monkeypatch, httpd) -> None:
    monkeypatch.setattr(secrets, "_project_root", lambda: tmp_path)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    env_file = tmp_path / ".env.local"
    original = "GROQ_API_KEY=kept-value\n"
    env_file.write_text(original, encoding="utf-8")
    host, port = httpd.server_address
    conn = HTTPConnection(host, port, timeout=15)
    status, raw = _exchange(
        conn,
        "POST",
        "/v1/providers/keys",
        json.dumps({"groq": "gsk_x\nOPENAI_BASE_URL=http://127.0.0.1:9/v1"}).encode(),
    )
    conn.close()
    assert status == 400
    assert env_file.read_text(encoding="utf-8") == original
    assert "OPENAI_BASE_URL" not in env_file.read_text(encoding="utf-8")


def test_bad_event_limit_returns_400_and_keeps_the_connection(httpd) -> None:
    host, port = httpd.server_address
    conn = HTTPConnection(host, port, timeout=15)
    status, raw = _exchange(conn, "GET", "/v1/events?limit=abc")
    assert status == 400
    assert json.loads(raw)["error"] == "invalid_limit"
    status, raw = _exchange(conn, "GET", "/v1/events?limit=0")
    assert status == 400
    assert json.loads(raw)["error"] == "invalid_limit"
    status, _raw = _exchange(conn, "GET", "/v1/events?limit=1")
    conn.close()
    assert status == 200


def test_activate_rejects_an_unknown_scope_kind(httpd) -> None:
    host, port = httpd.server_address
    conn = HTTPConnection(host, port, timeout=15)
    status, raw = _exchange(
        conn,
        "POST",
        "/v1/knowledge/missing-run/activate",
        json.dumps({"destination_scope": {"kind": "kernel", "id": "nope"}}).encode(),
    )
    conn.close()
    assert status == 400
    assert json.loads(raw)["ok"] is False


def test_failed_job_waits_before_the_next_attempt() -> None:
    class _Job:
        status = "PENDING"
        attempt_count = 0

    class _Store:
        def list_pending(self, workspace_id: str):
            return [_job]

    class _Core:
        workspace_id = "ws"
        cognition_jobs = _Store()

    _job = _Job()
    worker = CognitionWorker(core=_Core(), poll_interval_s=0.25)
    waits: list[float] = []
    seen_at_second: list[float] = []

    def process_job(job: _Job) -> _Job:
        job.attempt_count += 1
        job.status = "PENDING"
        if job.attempt_count == 2:
            seen_at_second.extend(waits)
            worker._stop_event.set()
        return job

    def wait(seconds: float) -> bool:
        waits.append(seconds)
        return worker._stop_event.is_set()

    worker.process_job = process_job  # type: ignore[method-assign]
    worker._stop_event.wait = wait  # type: ignore[method-assign]
    worker._run_loop()
    assert seen_at_second == [0.25 * 2**1]


def test_search_and_reflex_secrets_are_redacted() -> None:
    token = "tvly-Abcd1234_ef"
    assert token not in secrets.redact(f"look up {token}")
    assert {"TAVILY_API_KEY", "BRAVE_SEARCH_API_KEY", "TYPESAFE_API_KEY"} <= set(secrets._REDACT_ENV_NAMES)

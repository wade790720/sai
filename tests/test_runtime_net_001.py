"""RUNTIME-NET-001 — loopback transport: HTTP/1.1 keep-alive + EOF lifecycle.

Evidence (scripts/diag_runtime_net_001.py on this Windows host):
  - HTTP/1.0 / Connection: close servers (Python + Node): ~20–75% WinError 10054
  - HTTP/1.1 keep-alive + Content-Length: 0 resets (new-conn and session)

EOF correction (found by RUNTIME-CHAT-003E): restoring keep-alive after an empty
raw_requestline busy-looped the worker thread. Empty request line / idle timeout
must terminate the connection.
"""

from __future__ import annotations

import http.client
import socket
import threading
import time
from pathlib import Path

import pytest

from sai.runtime import server as server_module
from tests.http_raw import read_one_response
from tests.test_audit_corr_001 import _serve


@pytest.fixture()
def server(tmp_path: Path):
    httpd, core, base = _serve(tmp_path)
    yield httpd, core, httpd.server_address[1], base
    httpd.shutdown()


def test_handler_speaks_http11() -> None:
    assert server_module.SaiRuntimeHandler.protocol_version == "HTTP/1.1"


def test_status_line_is_http11(server) -> None:
    _, _, port, _ = server
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        data = read_one_response(s, timeout=5)
    assert data.startswith(b"HTTP/1.1 200"), data[:80]
    assert b"Connection: keep-alive" in data.split(b"\r\n\r\n", 1)[0]


def test_body_reject_before_read_closes(server) -> None:
    """Declared oversize is refused before any body byte is read — must close.

    Keep-alive with unread body bytes would smuggle the next request.
    """
    _, _, port, _ = server
    head = (
        "POST /v1/session/clear HTTP/1.1\r\n"
        "Host: 127.0.0.1\r\n"
        "Content-Type: application/json\r\n"
        f"Origin: http://localhost:5173\r\n"
        "Content-Length: 10000000000\r\n"
        "\r\n"
    )
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(head.encode("latin-1"))
        data = read_one_response(s, timeout=5)
    assert data.startswith(b"HTTP/1.1 413")
    assert b"body_too_large" in data
    assert b"Connection: close" in data.split(b"\r\n\r\n", 1)[0]
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        data2 = read_one_response(s, timeout=5)
    assert data2.startswith(b"HTTP/1.1 200"), data2[:80]


def test_new_connection_soak_zero_resets(server) -> None:
    """Supported loopback path: one request per new TCP connection, HTTP/1.1."""
    _, _, port, _ = server
    n = 200
    ok = reset = other = 0
    for _ in range(n):
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/v1/events?limit=1")
            resp = conn.getresponse()
            body = resp.read()
            conn.close()
            if resp.status == 200 and body:
                ok += 1
            else:
                other += 1
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            reset += 1
        except OSError as exc:
            win = getattr(exc, "winerror", None)
            if win in (10054, 10053):
                reset += 1
            else:
                other += 1
    assert reset == 0, f"unexpected resets: ok={ok} reset={reset} other={other} n={n}"
    assert ok == n, f"incomplete successes: ok={ok} reset={reset} other={other} n={n}"


def test_keepalive_session_repeated_gets(server) -> None:
    _, _, port, _ = server
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        for _ in range(50):
            conn.request("GET", "/v1/events?limit=1", headers={"Connection": "keep-alive"})
            resp = conn.getresponse()
            body = resp.read()
            assert resp.status == 200 and body
    finally:
        conn.close()


def test_client_connection_close_honored(server) -> None:
    """Explicit Connection: close → response arrives with Connection: close, then ends."""
    _, _, port, _ = server
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(
            b"GET /v1/events?limit=1 HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"Connection: close\r\n\r\n"
        )
        data = read_one_response(s, timeout=5)
        assert data.startswith(b"HTTP/1.1 200"), data[:80]
        assert b"Connection: close" in data.split(b"\r\n\r\n", 1)[0]
        # Peer should finish the connection; a second request must not get a 200.
        try:
            s.sendall(b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            more = read_one_response(s, timeout=2)
        except OSError:
            more = b""
    assert not more.startswith(b"HTTP/1.1 200"), more[:80]


def test_graceful_client_close_after_response(server) -> None:
    """Client reads the response then closes — server must not busy-loop."""
    httpd, _, port, _ = server
    before = threading.active_count()
    for _ in range(30):
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            s.sendall(b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            data = read_one_response(s, timeout=5)
            assert data.startswith(b"HTTP/1.1 200")
            # graceful FIN from client (context exit)
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and threading.active_count() > before + 2:
        time.sleep(0.05)
    assert threading.active_count() <= before + 2, (
        f"worker threads leaked: before={before} after={threading.active_count()} "
        f"httpd={getattr(httpd, '_threads', None)}"
    )


def test_abrupt_client_reset_does_not_busy_loop(server) -> None:
    """RST / abrupt drop after connect must release the worker (no EOF keep-alive loop)."""
    _, _, port, _ = server
    before = threading.active_count()
    for _ in range(20):
        s = socket.create_connection(("127.0.0.1", port), timeout=5)
        s.sendall(b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        # Read nothing (or a little), then RST-ish close via linger 0 when available.
        try:
            import struct

            s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        except OSError:
            pass
        s.close()
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and threading.active_count() > before + 3:
        time.sleep(0.05)
    assert threading.active_count() <= before + 3


def test_half_close_after_request_terminates(server) -> None:
    """Client SHUT_WR after a full request — server answers, then EOF ends the loop."""
    _, _, port, _ = server
    before = threading.active_count()
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        data = read_one_response(s, timeout=5)
        assert data.startswith(b"HTTP/1.1 200")
        s.shutdown(socket.SHUT_WR)
        # Any further read should end (server closes after empty next request line).
        s.settimeout(2.0)
        try:
            while s.recv(4096):
                pass
        except OSError:
            pass
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and threading.active_count() > before + 2:
        time.sleep(0.05)
    assert threading.active_count() <= before + 2


def test_idle_timeout_closes_keep_alive(server, monkeypatch) -> None:
    """Keep-alive idle past handler.timeout must close without spinning CPU."""
    monkeypatch.setattr(server_module.SaiRuntimeHandler, "timeout", 0.4)
    _, _, port, _ = server
    before = threading.active_count()
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        data = read_one_response(s, timeout=5)
        assert data.startswith(b"HTTP/1.1 200")
        time.sleep(0.9)  # exceed idle timeout waiting for next request
        s.settimeout(1.0)
        try:
            leftover = s.recv(64)
        except OSError:
            leftover = b""
        # Connection should be done; a new request on this socket must not work.
        try:
            s.sendall(b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            more = read_one_response(s, timeout=1)
        except OSError:
            more = b""
    assert not more.startswith(b"HTTP/1.1 200"), (leftover[:40], more[:80])
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and threading.active_count() > before + 2:
        time.sleep(0.05)
    assert threading.active_count() <= before + 2


def test_eof_before_any_request_releases_worker(server) -> None:
    """Connect then FIN with no bytes — must not pin a thread forever."""
    _, _, port, _ = server
    before = threading.active_count()
    for _ in range(25):
        s = socket.create_connection(("127.0.0.1", port), timeout=5)
        s.shutdown(socket.SHUT_WR)
        s.close()
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and threading.active_count() > before + 2:
        time.sleep(0.05)
    assert threading.active_count() <= before + 2


def test_in_memory_socket_handler_returns(monkeypatch, tmp_path: Path) -> None:
    """Regression for the 003E hang: in-memory one-shot request must return."""
    import io
    from typing import Any, Optional

    from tests.test_audit_corr_001 import _build_core, _dirs

    class _Sock:
        def __init__(self, raw: bytes) -> None:
            self._in = io.BytesIO(raw)
            self.out = io.BytesIO()

        def makefile(self, mode: str, *args: Any, **kwargs: Any):
            return self._in if "r" in mode else self.out

        def sendall(self, data: bytes) -> None:
            self.out.write(data)

        def gettimeout(self) -> Optional[float]:
            return None

        def settimeout(self, value: Optional[float]) -> None:
            pass

    dirs = _dirs(tmp_path)
    core, _ = _build_core(dirs)
    monkeypatch.setattr(server_module, "_CORE", core)
    raw = b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"
    sock = _Sock(raw)
    done = threading.Event()

    def run() -> None:
        server_module.SaiRuntimeHandler(sock, ("127.0.0.1", 50000), None)
        done.set()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    assert done.wait(2.0), "SaiRuntimeHandler hung on in-memory EOF (keep-alive busy-loop)"
    out = sock.out.getvalue()
    assert out.startswith(b"HTTP/1.1 200"), out[:80]


# -- Request smuggling / desync (keep-alive with unread body) -----------------

MARKER = "NET001_SMUGGLE_MARKER"


def _inner_context_post(marker: str = MARKER) -> bytes:
    import json

    body = json.dumps({"title": marker, "content": "smuggled"}).encode()
    return (
        b"POST /v1/context HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        b"Origin: http://localhost:5173\r\n"
        b"Content-Type: application/json\r\n"
        b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body
    )


def _marker_count(core) -> int:
    return sum(1 for i in core.personal_context.list_active() if getattr(i, "title", None) == MARKER)


def _smuggle(port: int, outer: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(outer)
        return read_one_response(s, timeout=5)


@pytest.mark.parametrize(
    "name,outer_factory",
    [
        (
            "evil_origin_textplain_attachments",
            lambda inner: (
                b"POST /v1/attachments HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Origin: http://evil.example\r\nContent-Type: text/plain\r\n"
                b"Content-Length: " + str(len(inner)).encode() + b"\r\n\r\n" + inner
            ),
        ),
        (
            "declared_too_large_attachments",
            lambda inner: (
                b"POST /v1/attachments HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Origin: http://localhost:5173\r\n"
                b"Content-Type: application/octet-stream\r\n"
                b"X-Sai-Filename: big.bin\r\n"
                b"Content-Length: 999999999\r\n\r\n" + inner
            ),
        ),
        (
            "invalid_content_length_chat",
            lambda inner: (
                b"POST /v1/chat HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Origin: http://localhost:5173\r\n"
                b"Content-Type: application/json\r\n"
                b"Content-Length: abc\r\n\r\n" + inner
            ),
        ),
        (
            "upload_415_wrong_content_type",
            lambda inner: (
                b"POST /v1/attachments HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Origin: http://localhost:5173\r\n"
                b"Content-Type: application/json\r\n"
                b"Content-Length: " + str(len(inner)).encode() + b"\r\n\r\n" + inner
            ),
        ),
        (
            "forbidden_origin_context",
            lambda inner: (
                b"POST /v1/context HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Origin: http://evil.example\r\n"
                b"Content-Type: application/json\r\n"
                b"Content-Length: " + str(len(inner)).encode() + b"\r\n\r\n" + inner
            ),
        ),
        (
            "transfer_encoding_chunked",
            lambda inner: (
                b"POST /v1/chat HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Origin: http://localhost:5173\r\n"
                b"Content-Type: application/json\r\n"
                b"Transfer-Encoding: chunked\r\n\r\n" + inner
            ),
        ),
        (
            "duplicate_content_length",
            lambda inner: (
                b"POST /v1/chat HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Origin: http://localhost:5173\r\n"
                b"Content-Type: application/json\r\n"
                b"Content-Length: " + str(len(inner)).encode() + b"\r\n"
                b"Content-Length: " + str(len(inner)).encode() + b"\r\n\r\n" + inner
            ),
        ),
    ],
)
def test_unread_body_refusal_does_not_smuggle(server, name, outer_factory) -> None:
    """Outer refusal + pipelined inner POST must NEVER mutate personal context."""
    _, core, port, _ = server
    before = _marker_count(core)
    inner = _inner_context_post()
    data = _smuggle(port, outer_factory(inner))
    time.sleep(0.05)
    after = _marker_count(core)
    headers = data.split(b"\r\n\r\n", 1)[0]
    assert after == before, f"{name}: inner request executed (smuggling)"
    assert b"Connection: close" in headers, f"{name}: missing Connection: close; got {headers!r}"


def test_post_unknown_route_reads_body_then_no_second_request(server) -> None:
    """Unknown POST paths call _read_json first — body is consumed, not smuggled.

    The pipelined bytes become the JSON body (invalid → 400). Keep-alive is
    allowed only because those bytes were fully read as this request's body.
    """
    _, core, port, _ = server
    before = _marker_count(core)
    inner = _inner_context_post()
    outer = (
        b"POST /v1/no-such-route HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        b"Origin: http://localhost:5173\r\n"
        b"Content-Type: application/json\r\n"
        b"Content-Length: " + str(len(inner)).encode() + b"\r\n\r\n" + inner
    )
    data = _smuggle(port, outer)
    time.sleep(0.05)
    assert _marker_count(core) == before
    assert data.startswith(b"HTTP/1.1 400")


def test_501_with_body_does_not_smuggle(server) -> None:
    """Unsupported method with a body must close, not run a pipelined POST."""
    _, core, port, _ = server
    before = _marker_count(core)
    inner = _inner_context_post()
    outer = (
        b"PUT /v1/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        b"Origin: http://localhost:5173\r\n"
        b"Content-Type: application/json\r\n"
        b"Content-Length: " + str(len(inner)).encode() + b"\r\n\r\n" + inner
    )
    data = _smuggle(port, outer)
    time.sleep(0.05)
    assert _marker_count(core) == before
    assert b"Connection: close" in data.split(b"\r\n\r\n", 1)[0]


def test_consumed_post_then_second_request_keepalive(server) -> None:
    """Fully consumed valid POST, then a second request on the same socket."""
    import json

    _, core, port, _ = server
    body = json.dumps({"title": "keepalive-ok", "content": "y"}).encode()
    first = (
        b"POST /v1/context HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        b"Origin: http://localhost:5173\r\n"
        b"Content-Type: application/json\r\n"
        b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body
    )
    second = b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(first)
        r1 = read_one_response(s, timeout=5)
        assert r1.startswith(b"HTTP/1.1 200") or r1.startswith(b"HTTP/1.1 201")
        assert b"Connection: keep-alive" in r1.split(b"\r\n\r\n", 1)[0]
        s.sendall(second)
        r2 = read_one_response(s, timeout=5)
    assert r2.startswith(b"HTTP/1.1 200"), r2[:80]
    assert any(getattr(i, "title", None) == "keepalive-ok" for i in core.personal_context.list_active())

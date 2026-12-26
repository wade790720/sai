"""SEC-HTTP-OVERSIZE-DELIVERY-001: bounded lingering close behind
`SaiRuntimeHandler.LINGER_ON_REFUSAL` (env SAI_HTTP_LINGERING_CLOSE=1).

Defect: a 413/501 reply is lost over Windows loopback when request bytes are
still unread at close(). The kernel answers with RST and the client never
reads the response. Remedy (flag on): after the closing response,
read-and-discard from the raw socket until the peer EOFs, `_LINGER_MAX_BYTES`
or `_LINGER_DEADLINE_S`; only then the stdlib's shutdown(SHUT_WR)+close().
The drained bytes are read after rfile is closed: they never reach the
request parser.

Default stays OFF (ADR-052 / SPEC http_input_bounds.connection unchanged).
Server-side observation (`wire`) is reused from the CONNECTION-CLOSE suite
because AdGuard rewrites loopback TCP on this host; `assert_sai_error`
names an AdGuard interception instead of blaming Sai. The TCP cap tests need
no host gate: the drain runs before our FIN, so the peer can still send.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from socketserver import BaseServer
from typing import Any

import pytest

from sai.runtime import http_input
from sai.runtime import server as server_module
from tests import test_sec_http_connection_close_001 as close_fixtures
from tests.http_raw import read_one_response
from tests.test_audit_corr_001 import _build_core, _dirs, _serve
from tests.test_sec_http_connection_close_001 import _dispatches, _inner_post, _marker_count, _Sock
from tests.test_sec_runtime_input_001 import assert_sai_error

wire = close_fixtures.wire
Handler = server_module.SaiRuntimeHandler
LIMIT = http_input.LIMITS.json_body_bytes
ORIGIN = "http://localhost:5173"


def _oversize_head(declared: int) -> bytes:
    return (
        b"POST /v1/research/cancel HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        b"Content-Type: application/json\r\nOrigin: " + ORIGIN.encode() + b"\r\n"
        b"Content-Length: " + str(declared).encode() + b"\r\n\r\n"
    )


def _parse(data: bytes) -> tuple[int, dict]:
    status = int(data.split(b" ", 2)[1]) if data.startswith(b"HTTP/") else 0
    raw = data.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in data else b""
    try:
        return status, json.loads(raw or b"{}")
    except ValueError:
        return status, {"_raw": raw[:200].decode("latin-1")}


class _LingerSock(_Sock):

    def __init__(self, raw: bytes, tail: bytes = b"") -> None:
        super().__init__(raw)
        self._tail = tail
        self.recv_total = 0

    def recv(self, bufsize: int, flags: int = 0, /) -> bytes:
        chunk, self._tail = self._tail[:bufsize], self._tail[bufsize:]
        self.recv_total += len(chunk)
        return chunk


def _in_memory(monkeypatch, tmp_path: Path, raw: bytes, *, tail: bytes = b"") -> tuple[Any, _LingerSock]:
    core, _ = _build_core(_dirs(tmp_path))
    monkeypatch.setattr(server_module, "_CORE", core)
    sock = _LingerSock(raw, tail)
    done = threading.Event()

    def run() -> None:
        try:
            Handler(sock, ("127.0.0.1", 50000), BaseServer(("127.0.0.1", 0), Handler))
        finally:
            done.set()

    threading.Thread(target=run, daemon=True).start()
    assert done.wait(5.0), "handler did not return"
    return core, sock


@pytest.mark.parametrize("env, expected", [(None, "True"), ("0", "False"), ("", "False"), ("1", "True")])
def test_flag_default_on(env, expected) -> None:
    child_env = {k: v for k, v in os.environ.items() if k != "SAI_HTTP_LINGERING_CLOSE"}
    if env is not None:
        child_env["SAI_HTTP_LINGERING_CLOSE"] = env
    out = subprocess.run(
        [sys.executable, "-c", "from sai.runtime.server import SaiRuntimeHandler as H; print(H.LINGER_ON_REFUSAL)"],
        cwd=Path(__file__).resolve().parents[1],
        env=child_env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert out.stdout.strip() == expected, out.stderr[-2000:]


@pytest.mark.parametrize("flag", [False, True])
def test_in_memory_oversize_then_pipelined_post(monkeypatch, tmp_path, wire, flag) -> None:
    monkeypatch.setattr(Handler, "LINGER_ON_REFUSAL", flag)
    raw = _oversize_head(LIMIT * 4) + b"x" * 1000 + _inner_post()
    core, sock = _in_memory(monkeypatch, tmp_path, raw, tail=_inner_post() * 3)
    status, payload = _parse(sock.out.getvalue())
    assert (status, payload["error"]) == (413, "body_too_large")
    assert b"Connection: close" in sock.out.getvalue().split(b"\r\n\r\n", 1)[0]
    assert [e for e in wire[0] if e[0] != "code"] == [("dispatch", "do_POST /v1/research/cancel"), ("closed", None)]
    assert _dispatches(wire) == ["do_POST /v1/research/cancel"] and _marker_count(core) == 0
    assert sock.recv_total == (len(_inner_post()) * 3 if flag else 0)


def test_in_memory_drain_respects_byte_cap(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(Handler, "LINGER_ON_REFUSAL", True)
    monkeypatch.setattr(Handler, "_LINGER_MAX_BYTES", 200_000)
    _, sock = _in_memory(monkeypatch, tmp_path, _oversize_head(LIMIT * 4), tail=b"y" * 1_000_000)
    assert sock.recv_total == 200_000


def test_in_memory_keepalive_and_peer_eof_do_not_linger(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(Handler, "LINGER_ON_REFUSAL", True)
    get = b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"
    _, sock = _in_memory(monkeypatch, tmp_path, get + get, tail=b"z" * 10)
    assert sock.out.getvalue().count(b"Connection: keep-alive") == 2
    assert sock.recv_total == 0


class _IdleSock(_LingerSock):
    _timeout: float | None = None

    def settimeout(self, value: float | None, /) -> None:
        self._timeout = value

    def recv(self, bufsize: int, flags: int = 0, /) -> bytes:
        assert self._timeout is not None
        time.sleep(self._timeout)
        raise TimeoutError("timed out")


def test_in_memory_drain_respects_time_cap(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(Handler, "LINGER_ON_REFUSAL", True)
    monkeypatch.setattr(Handler, "_LINGER_DEADLINE_S", 0.3)
    core, _ = _build_core(_dirs(tmp_path))
    monkeypatch.setattr(server_module, "_CORE", core)
    sock = _IdleSock(_oversize_head(LIMIT * 4))
    started = time.monotonic()
    Handler(sock, ("127.0.0.1", 50000), BaseServer(("127.0.0.1", 0), Handler))
    spent = time.monotonic() - started
    assert 0.25 <= spent < 1.5, spent  # Windows timer granularity undershoots by ~15 ms


@pytest.fixture()
def server(tmp_path: Path):
    httpd, core, _ = _serve(tmp_path)
    yield core, httpd.server_address[1], httpd
    httpd.shutdown()


@pytest.fixture()
def linger_on(monkeypatch):
    monkeypatch.setattr(Handler, "LINGER_ON_REFUSAL", True)


def _drained(monkeypatch, server) -> list[tuple[int, float]]:
    seen: list[tuple[int, float]] = []
    original = Handler._linger_close

    def wrapped(self) -> int:
        started = time.perf_counter()
        n = original(self)
        if self.server is server:
            seen.append((n, time.perf_counter() - started))
        return n

    monkeypatch.setattr(Handler, "_linger_close", wrapped)
    return seen


def test_tcp_oversize_413_delivered_with_partial_body(server, linger_on) -> None:
    _, port, _ = server
    for _ in range(10):
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            s.sendall(_oversize_head(LIMIT * 4) + b"x" * 65536)
            status, payload = _parse(read_one_response(s, timeout=5))
        assert_sai_error(status, payload, code="body_too_large", expect_status=413)
        assert payload["limit"] == LIMIT


def test_tcp_oversize_413_delivered_full_body_blast(server, linger_on) -> None:
    _, port, _ = server
    body = b"{" + b"x" * LIMIT
    for _ in range(10):
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            s.sendall(_oversize_head(len(body)) + body)
            status, payload = _parse(read_one_response(s, timeout=5))
        assert_sai_error(status, payload, code="body_too_large", expect_status=413)


def test_tcp_pipelined_post_after_refusal_never_runs(server, linger_on, wire) -> None:
    core, port, _ = server
    before = _marker_count(core)
    inner = _inner_post()
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(_oversize_head(LIMIT * 4) + inner)
        time.sleep(0.05)
        s.sendall(inner)
        status, payload = _parse(read_one_response(s, timeout=5))
    time.sleep(0.1)
    assert_sai_error(status, payload, code="body_too_large", expect_status=413)
    assert _marker_count(core) == before
    assert _dispatches(wire) == ["do_POST /v1/research/cancel"], wire
    assert all(events[-1] == ("closed", None) for events in wire), wire


def test_tcp_linger_byte_cap(server, linger_on, monkeypatch) -> None:
    cap = 256 * 1024
    monkeypatch.setattr(Handler, "_LINGER_MAX_BYTES", cap)
    _, port, httpd = server
    drained = _drained(monkeypatch, httpd)
    sent = 0
    started = time.monotonic()
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(_oversize_head(LIMIT * 64))
        try:
            while sent < cap * 8:
                s.sendall(b"y" * 65536)
                sent += 65536
        except OSError:
            pass
    elapsed = time.monotonic() - started
    deadline = time.monotonic() + 5
    while not drained and time.monotonic() < deadline:
        time.sleep(0.05)
    assert drained and drained[0][0] <= cap, drained
    assert elapsed < Handler._LINGER_DEADLINE_S + 3, elapsed


def test_tcp_linger_time_cap(server, linger_on, monkeypatch) -> None:
    monkeypatch.setattr(Handler, "_LINGER_DEADLINE_S", 0.5)
    _, port, httpd = server
    drained = _drained(monkeypatch, httpd)
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(_oversize_head(LIMIT * 4) + b"x" * 1000)
        status, payload = _parse(read_one_response(s, timeout=5))
        assert_sai_error(status, payload, code="body_too_large", expect_status=413)
        deadline = time.monotonic() + 5
        while not drained and time.monotonic() < deadline:
            time.sleep(0.05)
    assert len(drained) == 1, drained
    nbytes, spent = drained[0]
    assert nbytes <= 1000
    assert 0.4 <= spent < 0.5 + 1.0, spent


def test_tcp_flag_off_keeps_current_behavior(server, monkeypatch) -> None:
    monkeypatch.setattr(Handler, "LINGER_ON_REFUSAL", False)
    _, port, httpd = server
    drained = _drained(monkeypatch, httpd)
    get = b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(get)
        r1 = read_one_response(s, timeout=5)
        s.sendall(_oversize_head(LIMIT * 4) + b"x" * 100)
        read_one_response(s, timeout=5)
    assert r1.startswith(b"HTTP/1.1 200") and b"Connection: keep-alive" in r1
    time.sleep(0.2)
    assert drained == []

"""SEC-HTTP-OVERSIZE-DELIVERY-001 — acceptance evidence for default ON.

Owner condition (2026-10-19): 40-run TCP delivery per oversize shape,
request-smuggling, slow-client, resource-bound and connection-close
regressions, all with the bounded lingering close switched ON. The flag is
set on the class (monkeypatch), so these tests do not depend on the shell's
SAI_HTTP_LINGERING_CLOSE. Real sockets, ephemeral port, sandbox SAI_ROOT.

Server-side observation (`wire`, `_drained`) is the evidence where the
host's loopback filter (AdGuard) could rewrite client-side bytes.
"""

from __future__ import annotations

import socket
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from sai.runtime import http_input
from sai.runtime import server as server_module
from tests.http_raw import read_one_response
from tests.test_audit_corr_001 import _build_core, _dirs
from tests.test_sec_http_connection_close_001 import _dispatches, _inner_post, _marker_count, wire  # noqa: F401
from tests.test_sec_http_oversize_delivery_001 import _drained, _in_memory, _oversize_head

Handler = server_module.SaiRuntimeHandler
LIMIT = http_input.LIMITS.json_body_bytes
UPLOAD_LIMIT = 20 * 1024 * 1024
ORIGIN = b"http://localhost:5173"
RUNS = 40


@pytest.fixture()
def linger_on(monkeypatch):
    monkeypatch.setattr(Handler, "LINGER_ON_REFUSAL", True)


@pytest.fixture()
def httpd(tmp_path: Path):
    from tests.isolation import assert_isolated

    core, _ = _build_core(_dirs(tmp_path))
    assert_isolated(core, tmp_path)
    server_module._CORE = core
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    srv.core = core
    srv.port = srv.server_address[1]
    yield srv
    srv.shutdown()
    srv.server_close()


# -- shapes ------------------------------------------------------------------


def _json_post(path: bytes, extra: bytes = b"", origin: bytes = ORIGIN) -> bytes:
    return (
        b"POST " + path + b" HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
        b"Origin: " + origin + b"\r\n" + extra
    )


def _chunked(total: int) -> bytes:
    piece = b"x" * 4096
    one = b"1000\r\n" + piece + b"\r\n"
    return one * (total // 4096) + b"0\r\n\r\n"


# name -> (request bytes, expected status, expected token in the body)
SHAPES = {
    # declared over json_body_bytes, 64 KiB of it sent, then the client reads
    "cl_oversize_partial": (_oversize_head(LIMIT * 4) + b"x" * 65536, 413, b"body_too_large"),
    # declared limit+1, the whole body in one sendall, then read (test_2_3 shape)
    "cl_oversize_blast": (_oversize_head(LIMIT + 1) + b"{" + b"x" * LIMIT, 413, b"body_too_large"),
    # raw upload declared over upload_bytes, 512 KiB sent
    "upload_oversize": (
        b"POST /v1/attachments HTTP/1.1\r\nHost: 127.0.0.1\r\nOrigin: " + ORIGIN + b"\r\n"
        b"Content-Type: application/octet-stream\r\nX-Sai-Filename: a.pdf\r\n"
        b"Content-Length: " + str(UPLOAD_LIMIT + 1).encode() + b"\r\n\r\n" + b"%PDF-" + b"x" * (512 * 1024),
        413,
        b"attachment_too_large",
    ),
    # chunked body larger than json_body_bytes (chunked is refused outright)
    "chunked_oversize": (
        _json_post(b"/v1/context", b"Transfer-Encoding: chunked\r\n\r\n") + _chunked(LIMIT + 64 * 1024),
        400,
        b"unsupported_transfer_encoding",
    ),
    # one header line over the stdlib's 65536-byte line limit (stdlib 431)
    "header_line_too_long": (
        b"GET /v1/events HTTP/1.1\r\nHost: 127.0.0.1\r\nX-Pad: " + b"a" * 80000 + b"\r\n\r\n",
        431,
        b"Line too long",
    ),
    # more than the stdlib's 100 headers (stdlib 431)
    "too_many_headers": (
        b"GET /v1/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        + b"".join(b"X-H%d: v\r\n" % i for i in range(150))
        + b"\r\n",
        431,
        b"Too many headers",
    ),
    # request line over 65536 bytes (stdlib 414)
    "request_line_too_long": (b"GET /" + b"a" * 80000 + b" HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n", 414, b"URI Too Long"),
    # unsupported method with an unread body (stdlib 501)
    "stdlib_501_with_body": (
        b"PUT /v1/events HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
        b"Content-Length: 120\r\n\r\n" + b"x" * 120,
        501,
        b"Unsupported method",
    ),
    # forged Origin refused before the 200 KiB body is read
    "origin_403_with_body": (
        _json_post(b"/v1/context", b"Content-Length: 204800\r\n\r\n", origin=b"http://evil.example") + b"x" * 204800,
        403,
        b"forbidden_origin",
    ),
}


def _deliver(port: int, raw: bytes) -> tuple[str, bytes]:
    """'ok' only when the whole response (status line, headers, every
    Content-Length byte) arrived before FIN/RST; otherwise the reason."""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        try:
            s.sendall(raw)
        except OSError as exc:  # server closed while we sent: still read what came
            send_err = type(exc).__name__
        else:
            send_err = ""
        data = read_one_response(s, timeout=5)
    if not data.startswith(b"HTTP/1.1 "):
        return f"no_response{'/' + send_err if send_err else ''}", data[:120]
    head, _, body = data.partition(b"\r\n\r\n")
    lines = [line.lower() for line in head.split(b"\r\n")]
    if not any(line.startswith(b"server: sairuntime/") for line in lines):
        return "host_filter_response", head[:120]  # AdGuard answered; Sai's reply is not on this flow
    length = next((int(line.split(b":", 1)[1]) for line in lines if line.startswith(b"content-length:")), None)
    if length is None and b"transfer-encoding: chunked" in lines:
        # AdGuard re-frames text/html (stdlib send_error) as chunked: complete = terminal chunk seen
        if not body.endswith(b"0\r\n\r\n"):
            return f"truncated chunked {len(body)}", head[:120]
    elif length is None or len(body) != length:
        return f"truncated {len(body)}/{length}", head[:120]
    return f"status {int(head.split(b' ')[1])}", body


def run_shape(port: int, name: str, runs: int = RUNS) -> tuple[int, list]:
    raw, status, token = SHAPES[name]
    fails = []
    for i in range(runs):
        what, body = _deliver(port, raw)
        if what == f"status {status}" and token in body:
            continue
        fails.append((i, what, body[:120]))
    return runs - len(fails), fails


# -- 1. 40-run TCP delivery, flag ON -----------------------------------------


@pytest.mark.parametrize("name", list(SHAPES))
def test_tcp_delivery_40_runs(httpd, linger_on, wire, name) -> None:
    passed, fails = run_shape(httpd.port, name)
    print(f"\nACCEPT {name}: client read {passed}/{RUNS} {fails[:3]}")
    if sys.platform != "win32":
        assert passed == RUNS, fails[:5]
    else:  # the Owner's loopback filter (module docstring) may answer or re-frame, but never cut Sai's own reply
        assert all(w == "host_filter_response" or w.startswith("truncated chunked") for _, w, _ in fails), fails[:5]
    status = SHAPES[name][1]
    deadline = time.monotonic() + 3
    while not (len(wire) == RUNS and all(e and e[-1] == ("closed", None) for e in wire)) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert len(wire) == RUNS and all(e[-1] == ("closed", None) for e in wire), wire[:3]
    assert [[v for k, v in e if k == "code"] for e in wire] == [[status]] * RUNS, wire[:3]


# -- 2. request smuggling ----------------------------------------------------


def _smuggling_shapes() -> dict[str, bytes]:
    inner = _inner_post()
    chunked_inner = b"0\r\n\r\n" + inner
    return {
        "cl_te": _json_post(b"/v1/context", b"Content-Length: %d\r\nTransfer-Encoding: chunked\r\n\r\n"
                            % len(chunked_inner)) + chunked_inner,
        "te_cl": _json_post(b"/v1/context", b"Transfer-Encoding: chunked\r\nContent-Length: 4\r\n\r\n")
        + b"%x\r\n" % len(inner) + inner + b"\r\n0\r\n\r\n",
        "te_obfuscated": _json_post(b"/v1/context", b"Transfer-Encoding: xchunked\r\nContent-Length: 2\r\n\r\n")
        + b"{}" + inner,
        "duplicate_cl": _json_post(b"/v1/context", b"Content-Length: 2\r\nContent-Length: %d\r\n\r\n"
                                   % (len(inner) + 2)) + b"{}" + inner,
        "conflicting_cl_list": _json_post(b"/v1/context", b"Content-Length: 2, %d\r\n\r\n" % (len(inner) + 2))
        + b"{}" + inner,
        "cl_signed": _json_post(b"/v1/context", b"Content-Length: +2\r\n\r\n") + b"{}" + inner,
        "malformed_chunked": _json_post(b"/v1/context", b"Transfer-Encoding: chunked\r\n\r\n") + b"zz\r\n" + inner,
        "oversize_then_pipelined": _oversize_head(LIMIT * 4) + inner,
        "stdlib_501_body_is_request": b"PUT /v1/events HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: %d\r\n\r\n"
        % len(inner) + inner + inner,
        "get_with_unread_body": b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: %d\r\n\r\n"
        % len(inner) + inner + inner,
        "header_line_too_long_then_request": b"GET /v1/events HTTP/1.1\r\nX-Pad: " + b"a" * 70000
        + b"\r\n\r\n" + inner,
        # Round 2 (verifier D4): non-ASCII digits pass str.isdigit()
        "cl_superscript": _json_post(b"/v1/context", "Content-Length: ²\r\n\r\n".encode("latin-1")) + b"{}"
        + inner,
        "cl_arabic_indic": _json_post(b"/v1/context", "Content-Length: ٣\r\n\r\n".encode("utf-8")) + b"{}"
        + inner,
        "get_cl_superscript": b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: \xb2\r\n\r\n"
        + b"{}" + inner,
        # Round 2 (verifier P1): a malformed header line hides every later header
        "header_space_before_colon": b"POST /v1/session/clear HTTP/1.1\r\nHost: 127.0.0.1\r\nOrigin: " + ORIGIN
        + b"\r\nContent-Type: application/json\r\nX-Bad : y\r\nContent-Length: %d\r\n\r\n" % len(inner) + inner,
        "te_space_before_colon": _json_post(b"/v1/context", b"Transfer-Encoding : chunked\r\n\r\n")
        + b"2\r\n{}\r\n0\r\n\r\n" + inner,
        "header_name_invalid_char": b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\nX(Bad): y\r\n"
        b"Content-Length: %d\r\n\r\n" % len(inner) + inner,
        "header_first_line_continuation": b"GET /v1/events?limit=1 HTTP/1.1\r\n Content-Length: 0\r\n"
        b"Content-Length: %d\r\n\r\n" % len(inner) + inner,
        # Round 3 (verifier R2-1, R2-2): empty name; bare CR / NUL in the head
        "header_empty_name": b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n: y\r\n"
        b"Content-Length: %d\r\n\r\n" % len(inner) + inner,
        "header_bare_cr_injects_cl": b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\nX-A: a\rContent-Length: %d"
        b"\r\n\r\n" % len(inner) + inner,
        "header_bare_cr_value": b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\nX-A: a\rb\r\n\r\n" + inner,
        "header_nul_value": b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\nX-A: a\x00b\r\n\r\n" + inner,
        "request_line_nul": b"GET /v1/events?limit=1\x00 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n" + inner,
        "request_line_bare_cr": b"GET /v1/events?limit=1\rX HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n" + inner,
    }


SMUGGLE = _smuggling_shapes()


def _no_inner_ran(conns, core, before: int) -> None:
    deadline = time.monotonic() + 3
    while not all(e and e[-1] == ("closed", None) for e in conns) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert _marker_count(core) == before, "a pipelined /v1/context POST was executed"
    # The outer request may be dispatched (and refused); the inner one would be a 2nd
    # dispatch / 2nd status line. Zero status lines = the host filter (AdGuard) answered
    # a malformed request itself and Sai parsed nothing on that flow.
    for events in conns:
        assert sum(1 for k, _ in events if k == "dispatch") <= 1, events
        assert sum(1 for k, _ in events if k == "code") <= 1, events
        if events and events[-1] != ("closed", None):  # upstream flow still idle-open: nothing parsed
            assert not [k for k, _ in events if k in ("dispatch", "code")], events


@pytest.mark.parametrize("flag", [False, True])
@pytest.mark.parametrize("name", list(SMUGGLE))
def test_smuggling_in_memory(monkeypatch, tmp_path, wire, flag, name) -> None:
    """Deterministic: the tail (what the peer sends during the linger) is
    reachable only through recv(), never through rfile."""
    monkeypatch.setattr(Handler, "LINGER_ON_REFUSAL", flag)
    core, sock = _in_memory(monkeypatch, tmp_path, SMUGGLE[name], tail=_inner_post() * 3)
    _no_inner_ran(wire, core, 0)
    assert b"Connection: close" in sock.out.getvalue().split(b"\r\n\r\n", 1)[0]
    assert sock.recv_total == (len(_inner_post()) * 3 if flag else 0)


@pytest.mark.parametrize("flag", [False, True])
@pytest.mark.parametrize("name", list(SMUGGLE))
def test_smuggling_tcp(httpd, monkeypatch, wire, flag, name) -> None:
    """Real socket: the outer request, then the inner POST again 50 ms later
    (arrives during the linger when the flag is on)."""
    monkeypatch.setattr(Handler, "LINGER_ON_REFUSAL", flag)
    before = _marker_count(httpd.core)
    with socket.create_connection(("127.0.0.1", httpd.port), timeout=5) as s:
        try:
            s.sendall(SMUGGLE[name])
            time.sleep(0.05)
            s.sendall(_inner_post())
        except OSError:
            pass  # host filter / RST: the server-side log is the evidence
        read_one_response(s, timeout=5)
    time.sleep(0.3)
    _no_inner_ran(wire, httpd.core, before)


# Round 2: exact reply for the new refusals, flag OFF and ON (in-memory, no host filter)
# (get_cl_superscript stays in SMUGGLE only: GET never reads a body, it answers 200 + close)
ROUND2_400 = ["cl_superscript", "cl_arabic_indic", "header_space_before_colon",
              "te_space_before_colon", "header_name_invalid_char", "header_first_line_continuation",
              "header_empty_name", "header_bare_cr_injects_cl", "header_bare_cr_value", "header_nul_value",
              "request_line_nul", "request_line_bare_cr"]


@pytest.mark.parametrize("flag", [False, True])
@pytest.mark.parametrize("name", ROUND2_400)
def test_round2_refusal_is_framed_400_and_closes(monkeypatch, tmp_path, wire, flag, name) -> None:
    monkeypatch.setattr(Handler, "LINGER_ON_REFUSAL", flag)
    core, sock = _in_memory(monkeypatch, tmp_path, SMUGGLE[name])
    out = sock.out.getvalue()
    head = out.split(b"\r\n\r\n", 1)[0]
    assert out.startswith(b"HTTP/1.1 400 "), out[:200]
    assert b"Connection: close" in head and b"Content-Length:" in head
    assert out.count(b"HTTP/1.1 ") == 1 and _marker_count(core) == 0
    assert len(_dispatches(wire)) <= 1  # the outer request at most; header-block refusals dispatch nothing


@pytest.mark.parametrize("flag", [False, True])
@pytest.mark.parametrize("raw, status", [
    (b"GARBAGE\r\n\r\n", 400),                        # bad request line: was HTTP/0.9-style, unframed
    (b"GET / HTTP/x.y\r\n\r\n", 400),                 # bad version: same
    (b"GET / HTTP/2.0\r\nHost: x\r\n\r\n", 505),      # same
])
def test_round2_stdlib_errors_are_framed_http11(monkeypatch, tmp_path, flag, raw, status) -> None:
    """Verifier D3: every stdlib error reply has a status line and Content-Length."""
    monkeypatch.setattr(Handler, "LINGER_ON_REFUSAL", flag)
    _, sock = _in_memory(monkeypatch, tmp_path, raw)
    out = sock.out.getvalue()
    head, _, body = out.partition(b"\r\n\r\n")
    assert out.startswith(b"HTTP/1.1 %d " % status), out[:200]
    length = int(next(line.split(b":", 1)[1] for line in head.split(b"\r\n") if line.startswith(b"Content-Length:")))
    assert len(body) == length and b"Connection: close" in head


def test_round2_no_linger_after_header_idle_timeout(httpd, linger_on, monkeypatch) -> None:
    """Verifier D1: request line read, headers never finish, idle timeout:
    no response was sent, so no lingering close."""
    monkeypatch.setattr(Handler, "timeout", 0.5)
    drained = _drained(monkeypatch, httpd)
    with socket.create_connection(("127.0.0.1", httpd.port), timeout=5) as s:
        s.sendall(b"GET /v1/events HTTP/1.1\r\nHost: 127.0.0.1\r\n")  # no blank line
        started = time.perf_counter()
        try:
            data = s.recv(65536)
        except OSError:
            data = b""
        closed_after = time.perf_counter() - started
    time.sleep(0.2)
    print(f"\nMEASURE header_idle_timeout: closed_after={closed_after:.3f} lingers={drained}")
    assert data == b"" and drained == []
    assert closed_after < 0.5 + 0.3, closed_after


# -- 3. slow client / slowloris during the linger -----------------------------


def _wait(seen: list, n: int = 1, timeout: float = 8.0) -> None:
    deadline = time.monotonic() + timeout
    while len(seen) < n and time.monotonic() < deadline:
        time.sleep(0.02)


def test_linger_silent_peer_released_at_idle_cap(httpd, linger_on, monkeypatch) -> None:
    """Peer sends the oversize request, never reads, never closes."""
    drained = _drained(monkeypatch, httpd)
    with socket.create_connection(("127.0.0.1", httpd.port), timeout=5) as s:
        s.sendall(_oversize_head(LIMIT * 4) + b"x" * 1000)
        _wait(drained)
        time.sleep(0.1)
    nbytes, spent = drained[0]
    print(f"\nMEASURE silent: bytes={nbytes} seconds={spent:.3f}")
    assert nbytes == 0
    assert Handler._LINGER_IDLE_S - 0.05 <= spent < Handler._LINGER_IDLE_S + 0.3, spent


def test_linger_trickle_stops_at_total_deadline(httpd, linger_on, monkeypatch) -> None:
    """Slowloris: one byte every 100 ms, forever. The idle cap never fires;
    the total deadline does."""
    drained = _drained(monkeypatch, httpd)
    stop = time.monotonic() + Handler._LINGER_DEADLINE_S + 3
    sent = 0
    with socket.create_connection(("127.0.0.1", httpd.port), timeout=5) as s:
        s.sendall(_oversize_head(LIMIT * 4))
        try:
            while not drained and time.monotonic() < stop:
                s.sendall(b"y")
                sent += 1
                time.sleep(0.1)
        except OSError:
            pass
        _wait(drained)
    nbytes, spent = drained[0]
    print(f"\nMEASURE trickle: bytes={nbytes} seconds={spent:.3f} client_sent={sent}")
    assert nbytes <= sent
    assert Handler._LINGER_DEADLINE_S - 0.05 <= spent < Handler._LINGER_DEADLINE_S + 0.5, spent


def test_linger_flood_stops_at_byte_cap(httpd, linger_on, monkeypatch) -> None:
    """A peer that blasts 8 MiB and never reads: the drain stops at the cap."""
    drained = _drained(monkeypatch, httpd)
    sent = 0
    started = time.perf_counter()
    with socket.create_connection(("127.0.0.1", httpd.port), timeout=5) as s:
        s.sendall(_oversize_head(LIMIT * 64))
        try:
            while sent < 8 * 1024 * 1024:
                s.sendall(b"y" * 65536)
                sent += 65536
        except OSError:
            pass
        _wait(drained)
    elapsed = time.perf_counter() - started
    nbytes, spent = drained[0]
    print(f"\nMEASURE flood: bytes={nbytes} seconds={spent:.3f} client_sent={sent} wall={elapsed:.3f}")
    assert nbytes == Handler._LINGER_MAX_BYTES
    assert spent < Handler._LINGER_DEADLINE_S


# -- 4. resource bounds ------------------------------------------------------


def _track(httpd, monkeypatch) -> dict:
    """Handlers alive, max alive, sockets the server actually closed."""
    st = {"alive": 0, "max_alive": 0, "closed": 0, "open_after_close": 0}
    lock = threading.Lock()
    original_finish = Handler.finish
    original_shutdown = httpd.shutdown_request

    def finish(self) -> None:
        if self.server is not httpd:  # a handler an earlier test's server left lingering
            original_finish(self)
            return
        with lock:
            st["alive"] += 1
            st["max_alive"] = max(st["max_alive"], st["alive"])
        try:
            original_finish(self)
        finally:
            with lock:
                st["alive"] -= 1

    def shutdown_request(request) -> None:
        original_shutdown(request)
        with lock:
            st["closed"] += 1
            st["open_after_close"] += request.fileno() != -1

    monkeypatch.setattr(Handler, "finish", finish)
    monkeypatch.setattr(httpd, "shutdown_request", shutdown_request)
    return st


@pytest.mark.parametrize("peer", ["silent", "flood"])
def test_concurrent_oversize_connections_return_to_baseline(httpd, linger_on, monkeypatch, peer) -> None:
    n = 32 if peer == "silent" else 8
    drained = _drained(monkeypatch, httpd)
    st = _track(httpd, monkeypatch)
    time.sleep(0.2)
    baseline = threading.active_count()
    peak = [baseline]
    socks = [socket.create_connection(("127.0.0.1", httpd.port), timeout=5) for _ in range(n)]
    started = time.perf_counter()

    def client(s: socket.socket) -> None:
        try:
            s.sendall(_oversize_head(LIMIT * 64) + b"x" * 1000)
            if peer == "flood":
                for _ in range(64):  # 4 MiB each, never reads
                    s.sendall(b"y" * 65536)
        except OSError:
            pass

    workers = [threading.Thread(target=client, args=(s,)) for s in socks]
    for w in workers:
        w.start()
    while len(drained) < n and time.perf_counter() - started < 15:
        peak[0] = max(peak[0], threading.active_count())
        time.sleep(0.02)
    all_lingered = time.perf_counter() - started
    for w in workers:
        w.join(10)
    for s in socks:
        s.close()
    deadline = time.monotonic() + 5
    while (threading.active_count() > baseline or st["closed"] < n) and time.monotonic() < deadline:
        time.sleep(0.05)
    settle = time.perf_counter() - started
    worst = max(t for _, t in drained)
    most = max(b for b, _ in drained)
    print(f"\nMEASURE concurrent {peer} n={n}: baseline_threads={baseline} peak_threads={peak[0]} "
          f"after={threading.active_count()} max_alive_handlers={st['max_alive']} closed={st['closed']} "
          f"all_lingered_s={all_lingered:.3f} settled_s={settle:.3f} worst_linger_s={worst:.3f} "
          f"max_linger_bytes={most} total_linger_bytes={sum(b for b, _ in drained)}")
    assert len(drained) == n
    assert most <= Handler._LINGER_MAX_BYTES
    assert worst < Handler._LINGER_DEADLINE_S + 0.3
    assert st["closed"] == n and st["open_after_close"] == 0 and st["alive"] == 0
    assert threading.active_count() <= baseline, (threading.active_count(), baseline)

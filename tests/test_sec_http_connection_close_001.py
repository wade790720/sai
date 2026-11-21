"""SEC-HTTP-CONNECTION-CLOSE-001 — a response that declares `Connection: close`
ends the connection: no later pipelined request is parsed or dispatched.

Root cause (before the fix): the stdlib `send_error` (501 unsupported method,
400/505 bad request line, 414/431 oversize line/headers) sends
`Connection: close` and sets `close_connection = True`. Sai's
`handle_one_request` then re-decided keep-alive from the request's body
boundary alone, and with no body (no Content-Length, or 0) it set
`close_connection = False` again. The next buffered request ran.

Dispatch is counted at the `do_*` entry (route + handler); persistence by a
Personal Context marker an inner pipelined POST would create.
"""

from __future__ import annotations

import io
import json
import re
import socket
import threading
import time
from pathlib import Path
from typing import Any, Optional

import pytest

from sai.runtime import server as server_module
from tests.test_audit_corr_001 import _build_core, _dirs, _serve

MARKER = "CONNCLOSE001_MARKER"
_STATUS = re.compile(rb"HTTP/1\.[01] (\d{3}) ")
_GET = b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"


def _inner_post() -> bytes:
    body = json.dumps({"title": MARKER, "content": "pipelined"}).encode()
    return (
        b"POST /v1/context HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        b"Origin: http://localhost:5173\r\nContent-Type: application/json\r\n"
        b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body
    )


def _marker_count(core) -> int:
    return sum(1 for i in core.personal_context.list_active() if getattr(i, "title", None) == MARKER)


@pytest.fixture()
def wire(monkeypatch) -> list[list[tuple[str, Any]]]:
    """Server-side truth, one event list per accepted connection.

    Events: ("code", status) for every status line written, ("dispatch",
    "do_X path") for every routed request, ("closed", None) when the
    handler's connection loop ends. Observed inside the server because on
    this host a local filtering proxy (AdGuard) rewrites loopback traffic
    from python.exe, so client-side bytes are not evidence.
    """
    conns: list[list[tuple[str, Any]]] = []
    handler = server_module.SaiRuntimeHandler
    original_handle = handler.handle
    original_status = handler.send_response_only

    def handle(self) -> None:
        self._wire = []
        conns.append(self._wire)
        try:
            original_handle(self)
        finally:
            self._wire.append(("closed", None))

    def send_response_only(self, code, message=None) -> None:
        self._wire.append(("code", int(code)))
        original_status(self, code, message)

    monkeypatch.setattr(handler, "handle", handle)
    monkeypatch.setattr(handler, "send_response_only", send_response_only)
    for name in ("do_GET", "do_POST", "do_PATCH", "do_DELETE", "do_OPTIONS"):
        original = getattr(handler, name)

        def wrapped(self, _original=original, _name=name) -> None:
            self._wire.append(("dispatch", f"{_name} {self.path}"))
            _original(self)

        monkeypatch.setattr(handler, name, wrapped)
    return conns


def _dispatches(conns) -> list[str]:
    return [v for events in conns for k, v in events if k == "dispatch"]


@pytest.fixture()
def server(tmp_path: Path):
    httpd, core, _ = _serve(tmp_path)
    yield core, httpd.server_address[1]
    httpd.shutdown()


def _tcp(port: int, raw: bytes, conns, *, hold: float = 1.5) -> list[list[tuple[str, Any]]]:
    """Send raw bytes on one socket; snapshot the server log while it is open.

    `hold` alone is not enough on a busy machine: the server may not have read the bytes yet,
    so the snapshot also waits until every accepted connection has answered or closed.
    """
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(raw)
        s.settimeout(0.1)
        deadline = time.monotonic() + hold
        while time.monotonic() < deadline:
            try:
                if not s.recv(65536):
                    break
            except (TimeoutError, socket.timeout):
                pass
            except OSError:
                break
        give_up = time.monotonic() + 10
        while time.monotonic() < give_up and not (
                conns and all(any(k in ("code", "closed") for k, _ in events) for events in conns)):
            time.sleep(0.02)
        time.sleep(0.1)
        return [list(events) for events in conns]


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


def _in_memory(monkeypatch, tmp_path: Path, raw: bytes):
    core, _ = _build_core(_dirs(tmp_path))
    monkeypatch.setattr(server_module, "_CORE", core)
    sock = _Sock(raw)
    done = threading.Event()

    def run() -> None:
        server_module.SaiRuntimeHandler(sock, ("127.0.0.1", 50000), None)
        done.set()

    threading.Thread(target=run, daemon=True).start()
    assert done.wait(5.0), "handler did not return"
    return core, sock.out.getvalue()


def _codes(data: bytes) -> list[int]:
    return [int(m.group(1)) for m in _STATUS.finditer(data)]


def _closing_conn(conns, code: int) -> list[tuple[str, Any]]:
    hits = [events for events in conns if ("code", code) in events]
    assert len(hits) == 1, f"expected one connection that sent {code}: {conns}"
    return hits[0]


# First requests whose response is a stdlib send_error with Connection: close.
CLOSING_FIRST = {
    "501_content_length_0": b"PUT /v1/events HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 0\r\n\r\n",
    "501_no_content_length": b"PUT /v1/events HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n",
    "501_head": b"HEAD /v1/events HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n",
    "400_bad_version": b"GET /v1/events HTTP/x\r\nHost: 127.0.0.1\r\n\r\n",
    "505_http2": b"GET /v1/events HTTP/2.0\r\nHost: 127.0.0.1\r\n\r\n",
    "431_header_line_too_long": b"GET /v1/events HTTP/1.1\r\nX-Big: " + b"a" * 70000 + b"\r\n\r\n",
}
EXPECTED_CODE = {"501_content_length_0": 501, "501_no_content_length": 501, "501_head": 501,
                 "400_bad_version": 400, "505_http2": 505, "431_header_line_too_long": 431}


@pytest.mark.parametrize("name", sorted(CLOSING_FIRST))
def test_tcp_close_declared_then_pipelined_get_not_dispatched(server, wire, name) -> None:
    _, port = server
    conns = _tcp(port, CLOSING_FIRST[name] + _GET, wire)
    events = _closing_conn(conns, EXPECTED_CODE[name])
    assert events == [("code", EXPECTED_CODE[name]), ("closed", None)], f"{name}: {events}"
    assert _dispatches(conns) == [], f"{name}: dispatched after Connection: close: {conns}"


@pytest.mark.parametrize("name", ["501_content_length_0", "501_no_content_length"])
def test_tcp_close_declared_then_pipelined_post_no_side_effect(server, wire, name) -> None:
    core, port = server
    conns = _tcp(port, CLOSING_FIRST[name] + _inner_post(), wire)
    assert _closing_conn(conns, 501) == [("code", 501), ("closed", None)]
    assert _dispatches(conns) == []
    assert _marker_count(core) == 0, f"{name}: pipelined POST persisted"


@pytest.mark.parametrize("name", sorted(CLOSING_FIRST))
def test_in_memory_close_declared_then_pipelined_requests(monkeypatch, tmp_path, wire, name) -> None:
    core, out = _in_memory(monkeypatch, tmp_path, CLOSING_FIRST[name] + _GET + _inner_post())
    assert wire == [[("code", EXPECTED_CODE[name]), ("closed", None)]], wire
    if EXPECTED_CODE[name] in (501, 431):  # 400/505 on the request line reply HTTP/0.9-style: no status line
        assert _codes(out) == [EXPECTED_CODE[name]]
        assert b"Connection: close" in out.split(b"\r\n\r\n", 1)[0]
    assert _marker_count(core) == 0


_BAD_LINE = b"GET /v1/events HTTP/x\r\n\r\n"


def test_in_memory_stale_headers_do_not_reopen_after_bad_request_line(monkeypatch, tmp_path, wire) -> None:
    """A keep-alive GET, then a malformed line (400; its headers are never
    parsed, so the handler still holds the previous request's), then a GET.
    In-memory only: over TCP on this host the local proxy answers a
    malformed request line itself and never forwards it."""
    _in_memory(monkeypatch, tmp_path, _GET + _BAD_LINE + _GET)
    get = ("dispatch", "do_GET /v1/events?limit=1")
    assert wire == [[get, ("code", 200), ("code", 400), ("closed", None)]], wire


def test_in_memory_uri_too_long_after_keepalive_does_not_desync(monkeypatch, tmp_path, wire) -> None:
    """414 reads only the first 65537 bytes of the line. If the socket stayed
    open, the rest of that line would be parsed as a new request line."""
    long_line = b"GET /" + b"a" * 70000 + b" HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"
    _in_memory(monkeypatch, tmp_path, _GET + long_line + _GET)
    get = ("dispatch", "do_GET /v1/events?limit=1")
    assert wire == [[get, ("code", 200), ("code", 414), ("closed", None)]], wire


def test_tcp_mixed_pipeline_stops_at_close(server, wire) -> None:
    core, port = server
    raw = _GET + _GET + CLOSING_FIRST["501_no_content_length"] + _GET + _inner_post()
    conns = _tcp(port, raw, wire)
    events = _closing_conn(conns, 501)
    assert events[-2:] == [("code", 501), ("closed", None)], events
    assert len(_dispatches(conns)) == 2, conns
    assert _marker_count(core) == 0


def test_in_memory_mixed_pipeline_stops_at_close(monkeypatch, tmp_path, wire) -> None:
    raw = _GET + _GET + CLOSING_FIRST["501_content_length_0"] + _GET + _inner_post()
    core, _ = _in_memory(monkeypatch, tmp_path, raw)
    get = ("dispatch", "do_GET /v1/events?limit=1")
    assert wire == [[get, ("code", 200), get, ("code", 200), ("code", 501), ("closed", None)]], wire
    assert _marker_count(core) == 0


# -- Unchanged behaviour ------------------------------------------------------


def test_tcp_legit_keepalive_pipeline(server, wire) -> None:
    core, port = server
    conns = _tcp(port, _GET + _inner_post() + _GET, wire)
    assert len(_dispatches(conns)) == 3, conns
    assert _marker_count(core) == 1
    assert all(("closed", None) not in events for events in conns), f"keep-alive closed: {conns}"


def test_in_memory_legit_pipeline(monkeypatch, tmp_path, wire) -> None:
    core, out = _in_memory(monkeypatch, tmp_path, _GET + _inner_post() + _GET)
    assert _codes(out) in ([200, 200, 200], [200, 201, 200]), _codes(out)
    assert out.count(b"Connection: keep-alive") == 3
    assert len(_dispatches(wire)) == 3 and _marker_count(core) == 1


def test_in_memory_blank_line_between_requests_still_tolerated(monkeypatch, tmp_path, wire) -> None:
    """A bare CRLF between pipelined requests sends nothing and closes nothing."""
    _, out = _in_memory(monkeypatch, tmp_path, _GET + b"\r\n" + _GET)
    assert _codes(out) == [200, 200]
    assert len(_dispatches(wire)) == 2


def test_in_memory_client_connection_close_honored(monkeypatch, tmp_path, wire) -> None:
    first = b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
    _, out = _in_memory(monkeypatch, tmp_path, first + _GET)
    assert _codes(out) == [200] and len(_dispatches(wire)) == 1


def test_tcp_incomplete_body_then_eof_no_side_effect(server, wire) -> None:
    core, port = server
    head = (b"POST /v1/context HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Origin: http://localhost:5173\r\nContent-Type: application/json\r\n"
            b"Content-Length: 200\r\n\r\n{\"title\": \"" + MARKER.encode())
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(head)
        s.shutdown(socket.SHUT_WR)
        s.settimeout(5)
        try:
            while s.recv(65536):
                pass
        except OSError:
            pass
    time.sleep(0.2)
    assert _marker_count(core) == 0
    assert _dispatches(wire) == ["do_POST /v1/context"], wire


# -- Outgoing Connection header forms (Independent Work review, 2026-10-14) ---
#
# Today every response says exactly "close" or "keep-alive". These tests inject
# other forms of the outgoing header to prove the latch is a token check, not
# an exact-string check.

CLOSE_FORMS = {
    "trailing_space": ["close "],
    "trailing_htab": ["close\t"],
    "keep_alive_then_close_token": ["keep-alive, close"],
    "close_then_keep_alive_token": ["close, keep-alive"],
    "upper_case": ["CLOSE"],
    "padded_mixed_case": [" \tClose \t"],
    "close_header_then_keep_alive_header": ["close", "keep-alive"],
    "keep_alive_header_then_close_header": ["keep-alive", "close"],
}
KEEP_FORMS = {
    "keep_alive": ["keep-alive"],
    "keep_alive_mixed_case": ["Keep-Alive"],
    "substring_xclose": ["xclose"],
    "substring_closed": ["closed"],
    "unrelated_tokens": ["keep-alive, upgrade"],
    "close_inside_token": ["keep-alive, close-later"],
}


def _emit(monkeypatch, values: list[str]) -> None:
    """Every Sai response sends these Connection header values, in order."""
    def send(self) -> None:
        for value in values:
            self.send_header("Connection", value)

    monkeypatch.setattr(server_module.SaiRuntimeHandler, "_send_connection_header", send)


@pytest.mark.parametrize("name", sorted(CLOSE_FORMS))
def test_in_memory_close_token_forms_end_the_connection(monkeypatch, tmp_path, wire, name) -> None:
    _emit(monkeypatch, CLOSE_FORMS[name])
    core, _ = _in_memory(monkeypatch, tmp_path, _GET + _inner_post() + _GET)
    get = ("dispatch", "do_GET /v1/events?limit=1")
    assert wire == [[get, ("code", 200), ("closed", None)]], f"{name}: {wire}"
    assert _marker_count(core) == 0


@pytest.mark.parametrize("name", ["trailing_space", "trailing_htab", "keep_alive_then_close_token",
                                  "close_then_keep_alive_token"])
def test_tcp_close_token_forms_end_the_connection(monkeypatch, server, wire, name) -> None:
    _emit(monkeypatch, CLOSE_FORMS[name])
    core, port = server
    conns = _tcp(port, _GET + _inner_post(), wire)
    events = [e for e in conns if ("code", 200) in e]
    assert len(events) == 1 and events[0][-2:] == [("code", 200), ("closed", None)], f"{name}: {conns}"
    assert _dispatches(conns) == ["do_GET /v1/events?limit=1"], conns
    assert _marker_count(core) == 0


@pytest.mark.parametrize("name", sorted(KEEP_FORMS))
def test_in_memory_non_close_forms_keep_the_connection(monkeypatch, tmp_path, wire, name) -> None:
    _emit(monkeypatch, KEEP_FORMS[name])
    core, _ = _in_memory(monkeypatch, tmp_path, _GET + _inner_post() + _GET)
    assert len(_dispatches(wire)) == 3, f"{name}: {wire}"
    assert _marker_count(core) == 1


@pytest.mark.parametrize("keyword", ["Connection", "connection", "CONNECTION"])
def test_header_name_is_case_insensitive_and_latch_is_sticky(keyword) -> None:
    handler = object.__new__(server_module.SaiRuntimeHandler)
    handler.request_version = "HTTP/1.1"
    handler._force_close = False
    handler.send_header(keyword, "close")
    handler.send_header(keyword, "keep-alive")
    assert handler._force_close is True
    other = object.__new__(server_module.SaiRuntimeHandler)
    other.request_version = "HTTP/1.1"
    other._force_close = False
    other.send_header("X-Connection", "close")
    other.send_header("Keep-Alive", "close")
    assert other._force_close is False


# SAI-487: an unhandled exception in a route answers a JSON 500, logs, and closes; before, the socket just dropped.
_LEAK = "C:/Users/someone/private-note.md"


def _boom() -> None:
    raise RuntimeError(f"cannot read {_LEAK}")


def test_route_exception_tcp_returns_json_500_and_closes(server, wire, monkeypatch, caplog) -> None:
    monkeypatch.setattr(server_module, "get_core", _boom)
    _, port = server
    with caplog.at_level("ERROR", logger="sai.runtime.server"):
        _tcp(port, _GET + _GET, wire)
        deadline = time.monotonic() + 3.0  # the client side may see EOF first (local proxy); wait for the server's close
        while not (wire and wire[-1][-1:] == [("closed", None)]) and time.monotonic() < deadline:
            time.sleep(0.05)
        conns = [list(events) for events in wire]
    assert conns == [[("dispatch", "do_GET /v1/events?limit=1"), ("code", 500), ("closed", None)]], conns
    assert any(r.exc_info and "GET /v1/events" in r.getMessage() for r in caplog.records), caplog.records


def test_route_exception_in_memory_body_has_no_exception_text(monkeypatch, tmp_path, wire) -> None:
    monkeypatch.setattr(server_module, "get_core", _boom)
    _, out = _in_memory(monkeypatch, tmp_path, _GET + _GET)
    head, _, body = out.partition(b"\r\n\r\n")
    assert _codes(out) == [500], out
    assert b"Connection: close" in head and b"application/json" in head
    assert json.loads(body) == {"ok": False, "error": "internal_error"}
    assert _LEAK.encode() not in out and b"RuntimeError" not in out


def test_route_exception_after_send_response_answers_one_500(monkeypatch, tmp_path, wire) -> None:
    # _cors runs after send_response(200) in _json: the status line is buffered, not sent, when it raises.
    def cors_boom(self) -> None:
        raise RuntimeError("cors boom")

    monkeypatch.setattr(server_module.SaiRuntimeHandler, "_cors", cors_boom)
    _, out = _in_memory(monkeypatch, tmp_path, _GET + _GET)
    head, _, body = out.partition(b"\r\n\r\n")
    assert _codes(out) == [500], out
    assert b"Connection: close" in head and b"application/json" in head
    assert json.loads(body) == {"ok": False, "error": "internal_error"}

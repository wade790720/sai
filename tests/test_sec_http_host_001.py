"""SEC-HTTP-HOST-001: the runtime answers only to a loopback Host.

A DNS-rebinding page resolves its own name to 127.0.0.1, so its requests
reach this server with `Host: attacker.example` and, for a plain GET, no
Origin the write guard would see.

Also RFC 9112: one Host, required on HTTP/1.1 (§3.2); no obs-fold (§5.2).
Evidence is server-side (status written, routes dispatched), as in
SEC-HTTP-CONNECTION-CLOSE-001: a local proxy on this host rewrites
loopback client bytes.
"""

from __future__ import annotations

import re

import pytest

from tests import test_sec_http_connection_close_001 as close_fixtures
from tests.test_sec_http_connection_close_001 import (
    _GET,
    _closing_conn,
    _dispatches,
    _in_memory,
    _tcp,
)

server = close_fixtures.server
wire = close_fixtures.wire


def _get(path: str, *headers: str, version: str = "HTTP/1.1") -> bytes:
    lines = [f"GET {path} {version}", *headers, "", ""]
    return "\r\n".join(lines).encode()


def _codes(conns) -> list[int]:
    return [v for events in conns for k, v in events if k == "code"]


@pytest.mark.parametrize(
    "host",
    ["127.0.0.1", "127.0.0.1:{port}", "localhost", "localhost:{port}", "LOCALHOST:{port}",
     "LocalHost", "[::1]", "[::1]:{port}"],
)
def test_loopback_hosts_are_served(server, wire, host) -> None:
    _, port = server
    conns = _tcp(port, _get("/v1/events?limit=1", f"Host: {host.format(port=port)}"), wire, hold=0.5)
    assert _codes(conns) == [200]
    assert _dispatches(conns) == ["do_GET /v1/events?limit=1"]


# The Host check runs before routing, so the path does not change the branch: every host is tried on one path,
# and one host on every other path.
_HOSTS = [
    "attacker.example",
    "attacker.example:{port}",
    "ATTACKER.example:{port}",
    "127.0.0.1.attacker.example:{port}",
    "127.0.0.1:{other}",
    "localhost:{other}",
    "[::1]:{other}",
    "[::2]:{port}",
    "0.0.0.0:{port}",
    "127.0.0.1:0{port}",
    "",
]
_PATHS = ["/v1/self/document", "/v1/events?limit=1", "/v1/conversations"]


@pytest.mark.parametrize(
    "path, host",
    [("/v1/world/domains", h) for h in _HOSTS] + [(p, "attacker.example:{port}") for p in _PATHS],
)
def test_rebinding_host_is_refused_before_dispatch(server, wire, path, host) -> None:
    _, port = server
    raw = _get(path, f"Host: {host.format(port=port, other=port + 1)}") + _GET
    conns = _tcp(port, raw, wire, hold=0.5)
    assert _dispatches(conns) == []
    events = _closing_conn(conns, 421)
    assert events[-1] == ("closed", None)


def test_missing_host_on_http11_is_400(server, wire) -> None:
    _, port = server
    conns = _tcp(port, _get("/v1/world/domains") + _GET, wire, hold=0.5)
    assert _dispatches(conns) == []
    assert _closing_conn(conns, 400)[-1] == ("closed", None)


def test_missing_host_on_http10_is_served(server, wire) -> None:
    _, port = server
    conns = _tcp(port, _get("/v1/events?limit=1", version="HTTP/1.0"), wire, hold=0.5)
    assert _codes(conns) == [200]


def test_bad_host_on_http10_is_still_refused(server, wire) -> None:
    _, port = server
    conns = _tcp(port, _get("/v1/world/domains", "Host: attacker.example", version="HTTP/1.0"), wire, hold=0.5)
    assert _dispatches(conns) == [] and _codes(conns) == [421]


@pytest.mark.parametrize(
    "headers",
    [("Host: 127.0.0.1", "Host: 127.0.0.1"), ("Host: 127.0.0.1", "Host: attacker.example"),
     ("Host: 127.0.0.1", "host: localhost")],
)
def test_duplicate_host_is_400(server, wire, headers) -> None:
    _, port = server
    conns = _tcp(port, _get("/v1/world/domains", *headers) + _GET, wire, hold=0.5)
    assert _dispatches(conns) == []
    assert _closing_conn(conns, 400)[-1] == ("closed", None)


@pytest.mark.parametrize(
    "headers",
    [("Host: 127.0.0.1", " attacker.example"),
     ("Host: 127.0.0.1", "Accept: text/plain", "\tfolded"),
     ("Host: 127.0.0.1", "X-Pad: a", " b")],
)
def test_obs_fold_is_400(monkeypatch, tmp_path, headers) -> None:
    # In memory: the local proxy on this host unfolds continuation lines on loopback.
    _, out = _in_memory(monkeypatch, tmp_path, _get("/v1/events?limit=1", *headers) + _GET)
    assert re.findall(rb"HTTP/1\.[01] (\d{3}) ", out) == [b"400"]
    assert b"Connection: close" in out


def test_bad_host_post_is_refused_before_body_is_read(server, wire) -> None:
    core, port = server
    body = b'{"title": "HOST001", "content": "x"}'
    raw = (b"POST /v1/context HTTP/1.1\r\nHost: attacker.example\r\n"
           b"Origin: http://localhost:5173\r\nContent-Type: application/json\r\n"
           b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
    conns = _tcp(port, raw, wire, hold=0.5)
    assert _dispatches(conns) == [] and _codes(conns) == [421]
    assert not any(
        getattr(i, "title", None) == "HOST001"
        for i in core.personal_context.list_active(workspace_id=core.workspace_id)
    )


@pytest.mark.parametrize(
    "host",
    ["a b/c", "localhost:", "127.0.0.1:{port}:{port}", "::1", "[::1", "localhost:abc",
     "local\x01host", "local\x7fhost", "%zz", "user@127.0.0.1", "127.0.0.1/x"],
)
def test_invalid_host_syntax_is_400(server, wire, host) -> None:
    _, port = server
    conns = _tcp(port, _get("/v1/world/domains", f"Host: {host.format(port=port)}") + _GET, wire, hold=0.5)
    assert _dispatches(conns) == []
    assert _closing_conn(conns, 400)[-1] == ("closed", None)


@pytest.mark.parametrize(
    "target",
    ["http://127.0.0.1:{port}/v1/events?limit=1", "HTTP://LOCALHOST:{port}/v1/events?limit=1",
     "http://[::1]/v1/events?limit=1", "https://localhost/v1/events?limit=1"],
)
def test_absolute_form_loopback_is_served(server, wire, target) -> None:
    _, port = server
    target = target.format(port=port)
    conns = _tcp(port, _get(target, "Host: 127.0.0.1"), wire, hold=0.5)
    assert _codes(conns) == [200]
    assert _dispatches(conns) == [f"do_GET {target}"]


@pytest.mark.parametrize(
    "target",
    [
        "http://attacker.example/v1/world/domains",
        "http://attacker.example:{port}/v1/world/domains",
        "https://attacker.example/v1/self/document",
        "http://127.0.0.1:{other}/v1/world/domains",
    ],
)
def test_absolute_form_foreign_authority_is_421(server, wire, target) -> None:
    _, port = server
    raw = _get(target.format(port=port, other=port + 1), "Host: 127.0.0.1") + _GET
    conns = _tcp(port, raw, wire, hold=0.5)
    assert _dispatches(conns) == []
    assert _closing_conn(conns, 421)[-1] == ("closed", None)


@pytest.mark.parametrize(
    "target",
    [
        "http:///v1/world/domains",
        "http://user@127.0.0.1:{port}/v1/world/domains",
        "ftp://127.0.0.1/v1/world/domains",
        "http://[::1/v1/world/domains",
        "http://localhost:/v1/world/domains",
        "127.0.0.1:{port}/v1/world/domains",
        "v1/world/domains",
    ],
)
def test_absolute_form_malformed_is_400(monkeypatch, tmp_path, wire, target) -> None:
    # In memory: the local proxy on a dev machine resets loopback connections
    # whose request target has no leading slash, before the server sees them.
    _in_memory(monkeypatch, tmp_path, _get(target.format(port=19999), "Host: 127.0.0.1") + _GET)
    conns = wire
    assert _dispatches(conns) == []
    assert _closing_conn(conns, 400)[-1] == ("closed", None)


def test_absolute_form_still_needs_a_loopback_host(server, wire) -> None:
    _, port = server
    raw = _get(f"http://127.0.0.1:{port}/v1/world/domains", "Host: attacker.example")
    conns = _tcp(port, raw, wire, hold=0.5)
    assert _dispatches(conns) == [] and _codes(conns) == [421]


@pytest.mark.parametrize(
    "host_line, expected",
    [("Host: attacker.example", b"421"), ("Host: a b/c", b"400"), ("Host: 127.0.0.1\r\nBad Name: x", b"400")],
)
def test_no_100_continue_before_a_refusal(monkeypatch, tmp_path, host_line, expected) -> None:
    # RC2 review D2: the stdlib sent "100 Continue" before the Host / header-block checks ran.
    raw = (f"POST /v1/context HTTP/1.1\r\n{host_line}\r\nOrigin: http://localhost:5173\r\n"
           "Content-Type: application/json\r\nContent-Length: 2\r\nExpect: 100-continue\r\n\r\n{}").encode()
    _, out = _in_memory(monkeypatch, tmp_path, raw)
    assert re.findall(rb"HTTP/1\.[01] (\d{3}) ", out) == [expected]


def test_100_continue_still_sent_for_an_accepted_request(monkeypatch, tmp_path) -> None:
    raw = (b"POST /v1/context HTTP/1.1\r\nHost: 127.0.0.1\r\nOrigin: http://localhost:5173\r\n"
           b"Content-Type: application/json\r\nContent-Length: 2\r\nExpect: 100-continue\r\nConnection: close\r\n\r\n{}")
    _, out = _in_memory(monkeypatch, tmp_path, raw)
    assert re.findall(rb"HTTP/1\.[01] (\d{3}) ", out)[0] == b"100"

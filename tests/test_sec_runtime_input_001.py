"""SEC-RUNTIME-INPUT-001 — bounded HTTP request input, against a real loopback
server. Raw sockets, because the cases that matter (a lying Content-Length,
a body that never finishes) are exactly what a well-behaved client library
refuses to send."""

from __future__ import annotations

import dataclasses
import json
import socket
import time
from pathlib import Path

import pytest

from sai.runtime import http_input
from tests.http_raw import read_one_response
from tests.test_audit_corr_001 import _serve

ORIGIN = "http://localhost:5173"


@pytest.fixture()
def server(tmp_path: Path):
    httpd, core, base = _serve(tmp_path)
    yield httpd, core, httpd.server_address[1]
    httpd.shutdown()


def send(port: int, head: str, body: bytes = b"", *, half_close: bool = False, pause: float = 0.0,
         timeout: float = 8.0) -> tuple[int, dict, float]:
    started = time.monotonic()
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
        s.sendall(head.encode("latin-1") + b"\r\n" + body)
        if pause:
            time.sleep(pause)
        if half_close:
            s.shutdown(socket.SHUT_WR)
        data = read_one_response(s, timeout=timeout)
    elapsed = time.monotonic() - started
    status = int(data.split(b" ", 2)[1]) if data.startswith(b"HTTP/") else 0
    raw_body = data.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in data else b""
    try:
        payload = json.loads(raw_body or b"{}")
    except ValueError:
        payload = {"_raw": raw_body[:200].decode("latin-1")}
    return status, payload, elapsed


def assert_sai_error(status: int, payload: dict, *, code: str, expect_status: int) -> None:
    """Fail with an explicit diagnosis when AdGuard ate the request (RUNTIME-NET-001)."""
    raw = payload.get("_raw", "") if isinstance(payload, dict) else ""
    if isinstance(raw, str) and ("AdGuard" in raw or "blocking-pages" in raw):
        raise AssertionError(
            "AdGuard intercepted this malformed/incomplete localhost request before Sai; "
            "exclude 127.0.0.1 from AdGuard HTTP filtering to verify Sai's "
            f"{expect_status}/{code} response (RUNTIME-NET-001 environment gate)."
        )
    assert status == expect_status and payload.get("error") == code, (status, payload)


def post(path: str, *, length: object = None, content_type: str = "application/json", origin: str | None = ORIGIN,
         extra: str = "") -> str:
    lines = [f"POST {path} HTTP/1.1", "Host: 127.0.0.1", f"Content-Type: {content_type}"]
    if origin:
        lines.append(f"Origin: {origin}")
    if length is not None:
        lines.append(f"Content-Length: {length}")
    if extra:
        lines.append(extra)
    return "\r\n".join(lines) + "\r\n"


def json_of_size(n: int) -> bytes:
    """A valid JSON object of exactly n bytes."""
    skeleton = b'{"pad": ""}'
    return b'{"pad": "' + b"x" * (n - len(skeleton)) + b'"}'


def healthy(port: int) -> bool:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(b"GET /v1/events?limit=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        data = s.recv(4096)
    return data.startswith(b"HTTP/1.0 200") or data.startswith(b"HTTP/1.1 200")


LIMIT = http_input.LIMITS.json_body_bytes


# 1. a huge declared body is refused before any of it is read or allocated
def test_1_declared_oversize_is_413_without_reading(server) -> None:
    _, _, port = server
    status, payload, elapsed = send(port, post("/v1/session/clear", length=10_000_000_000))
    assert status == 413 and payload["error"] == "body_too_large" and payload["limit"] == LIMIT
    assert elapsed < 2  # answered at once: it did not wait for 10 GB that never came


# 2 + 3. exactly at the limit is fine; one byte over is not
def test_2_3_limit_is_exact(server) -> None:
    _, _, port = server
    at = json_of_size(LIMIT)
    assert send(port, post("/v1/session/clear", length=len(at)), at)[0] == 200
    over = json_of_size(LIMIT + 1)
    assert send(port, post("/v1/session/clear", length=len(over)), over)[0] == 413


# 4 + 5. malformed / negative Content-Length
@pytest.mark.parametrize("value", ["abc", "-5", "12x", "1e3", " "])
def test_4_5_invalid_content_length(server, value: str) -> None:
    _, _, port = server
    status, payload, _ = send(port, post("/v1/session/clear", length=value), b"{}")
    assert_sai_error(status, payload, code="invalid_content_length", expect_status=400)


# 6. a body-requiring endpoint without Content-Length, or with chunked encoding
def test_6_missing_length_and_chunked(server) -> None:
    _, _, port = server
    assert send(port, post("/v1/chat"))[1]["error"] == "length_required"
    status, payload, _ = send(port, post("/v1/chat", extra="Transfer-Encoding: chunked"), b"5\r\nhello\r\n0\r\n\r\n")
    assert status == 400 and payload["error"] == "unsupported_transfer_encoding"
    assert send(port, post("/v1/chat", length=0))[1]["error"] == "body_required"


# 7 + 10. malformed JSON is an error (not a silent {}), and nothing of it comes back
@pytest.mark.parametrize("body", [b'{"input": "sk-SECRETsecretSECRET123', b'["a list"]', b"\xff\xfe\x00"])
def test_7_10_malformed_json_is_400_without_echo(server, body: bytes) -> None:
    _, _, port = server
    status, payload, _ = send(port, post("/v1/chat", length=len(body)), body)
    assert status == 400 and payload["error"] in ("invalid_json", "body_must_be_object")
    assert "SECRET" not in json.dumps(payload) and "list" not in json.dumps(payload)


# 8 + 9. the chat contract counts characters, accepts up to it, refuses (never truncates) beyond
def test_8_9_chat_input_contract(server) -> None:
    _, core, port = server
    limit = http_input.LIMITS.chat_input_chars
    fits = json.dumps({"input": "記" * limit}, ensure_ascii=False).encode("utf-8")  # 3 bytes per char
    assert len(fits) < LIMIT
    status, payload, _ = send(port, post("/v1/chat", length=len(fits)), fits)
    assert status == 200 and payload["ok"] is True
    before = len(core.list_threads(include_empty=True))
    over = json.dumps({"input": "😀" * (limit + 1)}, ensure_ascii=False).encode("utf-8")
    status, payload, _ = send(port, post("/v1/chat", length=len(over)), over)
    assert status == 413 and payload["error"] == "input_too_long" and payload["limit"] == limit
    assert len(core.list_threads(include_empty=True)) == before  # refused: nothing stored


# 11 + 12. origin and simple-content-type protection run first — before any size or body work
def test_11_12_origin_and_simple_types_still_refused_first(server) -> None:
    _, _, port = server
    status, payload, elapsed = send(port, post("/v1/chat", length=10_000_000_000, origin="https://evil.example"))
    assert status == 403 and payload["error"] == "forbidden_origin" and elapsed < 2
    status, payload, _ = send(port, post("/v1/chat", length=2, content_type="text/plain"), b"{}")
    assert status == 403 and payload["error"] == "unsupported_content_type"


# 13. knowledge import metadata has its own, smaller bound; no filesystem access widened
def test_13_import_metadata_is_bounded(server) -> None:
    _, _, port = server
    big = json_of_size(http_input.LIMITS.import_body_bytes + 1)
    status, payload, _ = send(port, post("/v1/knowledge/import", length=len(big)), big)
    assert status == 413 and payload["limit"] == http_input.LIMITS.import_body_bytes


# 14 + 15. a bad request never poisons the next one
def test_14_15_recovery_after_each_failure(server) -> None:
    _, _, port = server
    ok = json.dumps({"input": "hi"}).encode()
    for head, body in [
        (post("/v1/chat", length=10_000_000), b""),
        (post("/v1/chat", length=5), b"{bad}"),
        (post("/v1/chat", length=2), b"{}EXTRA-BYTES-AFTER-THE-DECLARED-LENGTH"),
        (post("/v1/chat", length="nope"), b"{}"),
    ]:
        send(port, head, body)
        status, payload, _ = send(port, post("/v1/chat", length=len(ok)), ok)
        assert status == 200 and payload["ok"] is True
    assert healthy(port)


# 16. a body that stops arriving ends at the deadline (408), or at EOF (400)
def test_16_slow_and_truncated_bodies(server, monkeypatch) -> None:
    _, _, port = server
    monkeypatch.setattr(http_input, "LIMITS", dataclasses.replace(http_input.LIMITS, body_read_timeout_s=0.6))
    status, payload, elapsed = send(port, post("/v1/chat", length=100), b'{"input": "part', timeout=5)
    assert status == 408 and payload["error"] == "body_timeout" and 0.5 < elapsed < 3
    status, payload, _ = send(port, post("/v1/chat", length=100), b'{"input": "part', half_close=True)
    assert_sai_error(status, payload, code="incomplete_body", expect_status=400)
    assert healthy(port)


# 17. the read deadline ends with the read: a slow model call after it is unaffected
def test_17_deadline_does_not_reach_the_model_phase(server, monkeypatch) -> None:
    _, core, port = server
    monkeypatch.setattr(http_input, "LIMITS", dataclasses.replace(http_input.LIMITS, body_read_timeout_s=0.3))
    real = core.router.generate_request

    def slow(*a, **k):
        time.sleep(1.2)  # four times the body deadline
        return real(*a, **k)

    monkeypatch.setattr(core.router, "generate_request", slow)
    ok = json.dumps({"input": "slow model please"}).encode()
    status, payload, elapsed = send(port, post("/v1/chat", length=len(ok)), ok)
    assert status == 200 and payload["ok"] is True and elapsed >= 1.2


def test_reader_never_asks_for_more_than_the_limit() -> None:
    """Unit-level: even with a lying Content-Length, read1 is never asked for
    more than what remains of the (bounded) declared length."""
    asked: list[int] = []

    class R:
        def read1(self, n: int) -> bytes:
            asked.append(n)
            return b"x" * min(n, 10)

    class S:
        def gettimeout(self):
            return None

        def settimeout(self, v):
            pass

    body = http_input.read_body(R(), {"Content-Length": "25"}, S(), max_bytes=100, deadline_s=5)
    assert body == b"x" * 25 and max(asked) <= 25
    with pytest.raises(http_input.BodyError):
        http_input.read_body(R(), {"Content-Length": "101"}, S(), max_bytes=100, deadline_s=5)
    assert max(asked) <= 25  # the oversize call read nothing


@pytest.mark.parametrize("body", [b"[" * 200_000, b'{"a":' * 100_000, b'{"a": NaN}x'], ids=["list", "obj", "tail"])
def test_deep_or_odd_json_is_a_400_not_a_crash(body: bytes) -> None:
    with pytest.raises(http_input.BodyError) as err:
        http_input.parse_json_object(body)
    assert err.value.status == 400 and err.value.code == "invalid_json"

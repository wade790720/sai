"""SAI-628: a chat turn can stream, and a stop keeps the partial answer."""

from __future__ import annotations

import json
import logging
import socket
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
import pytest

from sai.models.base import ModelProvider
from sai.models.providers.openai_compatible import OpenAICompatibleProvider
from sai.models.schema import ModelResponse
from sai.runtime.turn_stream import StageName, TurnStream, TurnStreamOrder, current_turn_stream

pytestmark = pytest.mark.quick


def test_turn_stream_moves_one_phase_at_a_time() -> None:
    seen: list[str] = []
    stream = TurnStream(lambda event: seen.append(event.kind))
    stream.stage(StageName.RETRIEVING)
    stream.stage(StageName.PREPARING)
    stream.chunk("甲")
    stream.chunk("乙")
    stream.answer({"ok": True})
    stream.end()
    assert seen == ["stage", "stage", "chunk", "chunk", "answer", "end"]

    stopped: list[str] = []
    cut = TurnStream(lambda event: stopped.append(event.kind))
    cut.stage(StageName.RETRIEVING)
    cut.stage(StageName.PREPARING)
    cut.abort()
    cut.chunk("x")
    assert stopped == ["stage", "stage"]

    early = TurnStream(lambda event: None)
    with pytest.raises(TurnStreamOrder):
        early.stage(StageName.PREPARING)

    replay = TurnStream(lambda event: seen.append(event.kind))
    replay.answer({"ok": True})
    replay.end()


class _Scripted(ModelProvider):
    name = "local_openai_compatible"

    def __init__(self, *, pieces: list[str], stream: bool, usage: dict[str, Any] | None, pause: float = 0) -> None:
        self.supports_stream = stream
        self.pieces = pieces
        self.usage = usage
        self.pause = pause
        self.stopped = False

    def available(self) -> bool:
        return True

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        on_chunk = kwargs.get("on_chunk")
        should_stop = kwargs.get("should_stop")
        if self.pause:
            time.sleep(self.pause)
        text: list[str] = []
        for piece in self.pieces:
            if should_stop is not None and should_stop():
                self.stopped = True
                break
            text.append(piece)
            if on_chunk is not None:
                on_chunk(piece)
            if should_stop is not None and should_stop():
                self.stopped = True
                break
        meta: dict[str, Any] = {}
        if self.supports_stream:
            meta["streamed"] = True
        if self.stopped:
            meta["stopped"] = True
        return ModelResponse(
            text="".join(text),
            provider=self.name,
            model="scripted",
            mock=False,
            status="ok",
            usage=self.usage,
            metadata=meta,
        )


def _install(core: Any, provider: ModelProvider) -> None:
    core.router.providers[provider.name] = provider


def _read_events(port: int, body: dict[str, Any]) -> tuple[int, str, list[tuple[str, Any]]]:
    import http.client

    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    raw = json.dumps(body).encode()
    conn.request("POST", "/v1/chat", body=raw, headers={"Content-Type": "application/json"})
    resp = conn.getresponse()
    status = resp.status
    ctype = resp.getheader("Content-Type") or ""
    found: list[tuple[str, Any]] = []
    buf = b""
    while True:
        part = resp.read(1)
        if not part:
            break
        buf += part
        while b"\n\n" in buf:
            frame, buf = buf.split(b"\n\n", 1)
            text = frame.decode()
            if text.startswith(":"):
                found.append(("ping", None))
                continue
            name = ""
            data = ""
            for line in text.split("\n"):
                if line.startswith("event:"):
                    name = line.split(":", 1)[1].strip()
                elif line.startswith("data:"):
                    data = line.split(":", 1)[1].strip()
            payload = json.loads(data) if data else {}
            found.append((name, payload))
    conn.close()
    return status, ctype, found


def _assistant(core: Any) -> dict[str, Any]:
    threads = core.list_threads()
    detail = core.get_thread(threads[0]["id"])
    assistants = [m for m in detail["messages"] if m["role"] == "ASSISTANT"]
    return assistants[-1]


def test_stream_matches_the_stored_non_stream_answer(tmp_path) -> None:
    from tests.test_audit_corr_001 import _serve

    httpd, core, _url = _serve(tmp_path)
    try:
        provider = _Scripted(
            pieces=["甲", "乙", "丙"],
            stream=True,
            usage={"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5},
        )
        _install(core, provider)
        port = httpd.server_address[1]
        status, ctype, events = _read_events(
            port, {"input": "串流", "provider": "local_openai_compatible", "stream": True}
        )
        assert status == 200
        assert "text/event-stream" in ctype
        names = [name for name, _ in events if name != "ping"]
        assert names == ["stage", "stage", "chunk", "chunk", "chunk", "answer", "end"]
        assert [payload["stage"] for name, payload in events if name == "stage"] == ["retrieving", "preparing"]
        answer = next(payload for name, payload in events if name == "answer")
        plain = httpx.post(
            f"http://127.0.0.1:{port}/v1/chat",
            json={"input": "一次", "provider": "local_openai_compatible"},
            timeout=15,
        )
        assert plain.status_code == 200
        body = plain.json()
        assert "text/event-stream" not in (plain.headers.get("content-type") or "")
        assert answer["response"]["text"] == "甲乙丙"
        assert body["response"]["text"] == "甲乙丙"
        assert answer["response"]["metadata"]["citations"] == body["response"]["metadata"]["citations"]
        stored = _assistant(core)
        assert stored["content"] == "甲乙丙"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_provider_that_does_not_stream_sends_one_block(tmp_path) -> None:
    from tests.test_audit_corr_001 import _serve

    httpd, core, _url = _serve(tmp_path)
    try:
        _install(core, _Scripted(pieces=["整段"], stream=False, usage=None))
        _status, ctype, events = _read_events(
            httpd.server_address[1],
            {"input": "一次到位", "provider": "local_openai_compatible", "stream": True},
        )
        assert "text/event-stream" in ctype
        chunks = [payload["text"] for name, payload in events if name == "chunk"]
        assert chunks == ["整段"]
        answer = next(payload for name, payload in events if name == "answer")
        assert answer["response"]["text"] == "整段"
        assert [payload["stage"] for name, payload in events if name == "stage"] == ["retrieving", "preparing"]
    finally:
        httpd.shutdown()
        httpd.server_close()


class _Holds(ModelProvider):
    """Sends one piece, then waits until it is told to stop."""

    name = "local_openai_compatible"
    supports_stream = True

    def __init__(self) -> None:
        self.stopped = False
        self.usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}

    def available(self) -> bool:
        return True

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        on_chunk = kwargs.get("on_chunk")
        should_stop = kwargs.get("should_stop")
        if on_chunk is not None:
            on_chunk("one")
        for _ in range(150):
            if should_stop is not None and should_stop():
                self.stopped = True
                return ModelResponse(
                    text="one",
                    provider=self.name,
                    model="scripted",
                    mock=False,
                    status="ok",
                    usage=self.usage,
                    metadata={"streamed": True, "stopped": True},
                )
            time.sleep(0.02)
        return ModelResponse(text="onetwo", provider=self.name, model="scripted", mock=False, status="ok")


def test_a_stop_request_keeps_the_partial_answer_when_the_closed_socket_is_not_heard(tmp_path) -> None:
    import http.client

    from tests.test_audit_corr_001 import _serve

    httpd, core, url = _serve(tmp_path)
    try:
        provider = _Holds()
        _install(core, provider)
        key = "stop-turn-0001"
        body = {"input": "停", "provider": "local_openai_compatible", "stream": True, "client_turn_id": key}
        conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=15)
        conn.request("POST", "/v1/chat", body=json.dumps(body), headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        while b'"one"' not in resp.readline():
            pass
        # The socket stays open: a local filter can lose the close of a client that has gone.
        assert httpx.post(f"{url}/v1/turns/other-turn-0001/stop", timeout=15).json() == {"ok": True, "stopping": False}
        assert httpx.post(f"{url}/v1/turns/{key}/stop", timeout=15).json() == {"ok": True, "stopping": True}
        assert b"event: end" in resp.read()
        conn.close()
        assistant = _assistant(core)
        assert assistant["content"] == "one"
        assert assistant["metadata"]["stopped"] is True
        assert assistant["metadata"]["post_turn"] == "skipped_stopped"
        assert core.cognition_jobs.list_recent() == []
        assert provider.stopped is True
        summary = core.router.usage.summary()
        assert summary and summary[0]["output_tokens"] == 1
        assert core.router.usage._rows[-1]["usage_reported"] is True
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_every_stream_is_watched_for_a_client_that_has_gone(tmp_path, monkeypatch) -> None:
    """A closed tab sends no stop request, so the watcher is its only stop."""
    from sai.runtime.routes import chat as chat_route
    from tests.test_audit_corr_001 import _serve

    def gone(conn: Any, stream: TurnStream, stop: threading.Event) -> None:
        while not stream.chunk_count and not stop.is_set():
            time.sleep(0.01)
        stream.abort()

    monkeypatch.setattr(chat_route, "_watch_client", gone)
    httpd, core, _ = _serve(tmp_path)
    try:
        _install(core, _Holds())
        _read_events(httpd.server_address[1], {"input": "x", "provider": "local_openai_compatible", "stream": True})
        assert _assistant(core)["content"] == "one"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_client_that_has_gone_aborts_the_turn(monkeypatch) -> None:
    from types import SimpleNamespace

    from sai.runtime.routes import chat as chat_route

    monkeypatch.setattr(chat_route, "select", SimpleNamespace(select=lambda *_: ([1], [], [])))
    stream = TurnStream(lambda event: None)
    stop = threading.Event()

    def recv(*_: Any) -> bytes:
        stop.set()  # one look is enough, so a watcher that ignores it cannot loop for ever
        return b""

    chat_route._watch_client(SimpleNamespace(recv=recv), stream, stop)
    assert stream.aborted


def test_the_turn_stream_sends_the_jobs_ping(tmp_path, monkeypatch) -> None:
    from sai.runtime.routes import chat as chat_route
    from tests.test_audit_corr_001 import _serve

    monkeypatch.setattr(chat_route, "JOB_STREAM_PING_S", 0.05)
    httpd, core, _url = _serve(tmp_path)
    try:
        _install(core, _Scripted(pieces=["整段"], stream=False, usage=None, pause=0.3))
        _status, _ctype, events = _read_events(
            httpd.server_address[1],
            {"input": "心跳", "provider": "local_openai_compatible", "stream": True},
        )
        assert "ping" in [name for name, _ in events]
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_stream_errors_use_the_same_codes(tmp_path) -> None:
    from tests.test_audit_corr_001 import _serve

    httpd, core, _url = _serve(tmp_path)
    try:
        port = httpd.server_address[1]
        bad = httpx.post(
            f"http://127.0.0.1:{port}/v1/chat",
            json={"input": "x", "stream": True, "client_turn_id": "bad id"},
            timeout=15,
        )
        assert bad.status_code == 400
        assert "text/event-stream" not in (bad.headers.get("content-type") or "")
        assert bad.json()["error"] == "invalid_client_turn_id"

        _status, ctype, events = _read_events(port, {"input": "x", "stream": True, "thread_id": "thread_missing"})
        assert "text/event-stream" in ctype
        kinds = [name for name, _ in events if name != "ping"]
        assert kinds[0] == "error"
        assert events[0][1]["error"] == "thread_not_found" or any(
            payload.get("error") == "thread_not_found" for name, payload in events if name == "error"
        )
        assert "end" in kinds
        assert core.list_threads() == []
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_finished_stream_leaves_the_connection_for_the_next_request(tmp_path) -> None:
    import http.client

    from tests.test_audit_corr_001 import _serve

    httpd, core, _url = _serve(tmp_path)
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=15)
    try:
        _install(core, _Scripted(pieces=["A"], stream=True, usage=None))
        body = json.dumps({"input": "x", "provider": "local_openai_compatible", "stream": True})
        sockets = []
        for _ in range(2):
            conn.request("POST", "/v1/chat", body=body, headers={"Content-Type": "application/json"})
            sockets.append(conn.sock)
            assert b"event: end" in conn.getresponse().read()
        assert conn.sock is not None and sockets == [conn.sock] * 2, "the server ended the connection first"
    finally:
        conn.close()
        httpd.shutdown()
        httpd.server_close()


def test_a_late_ping_never_lands_in_the_next_response(tmp_path, monkeypatch) -> None:
    import http.client
    from types import SimpleNamespace

    from sai.runtime.routes import chat as chat_route
    from tests.test_audit_corr_001 import _serve

    pinged = threading.Event()

    class PassedItsWait(threading.Event):
        """The ping came due just before the stream ended, so it is written just after."""

        def wait(self, timeout: float | None = None) -> bool:
            if super().wait() and not pinged.is_set():
                time.sleep(0.05)
                threading.Timer(0.05, pinged.set).start()
                return False
            return True

    shim = SimpleNamespace(Event=PassedItsWait, Lock=threading.Lock, Thread=threading.Thread)
    monkeypatch.setattr(chat_route, "threading", shim)
    httpd, _core, _url = _serve(tmp_path)
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=15)
    try:
        body = json.dumps({"input": "x", "stream": True, "thread_id": "thread_missing"})
        conn.request("POST", "/v1/chat", body=body, headers={"Content-Type": "application/json"})
        assert b"event: end" in conn.getresponse().read()
        assert pinged.wait(5)
        conn.request("GET", "/v1/events?limit=1")
        assert json.loads(conn.getresponse().read())["ok"]
    finally:
        conn.close()
        httpd.shutdown()
        httpd.server_close()


def _fails_after_one_chunk(exc: Exception) -> Any:
    def chat(*_args: Any, **_kwargs: Any) -> Any:
        stream = current_turn_stream.get()
        assert stream is not None
        stream.stage(StageName.RETRIEVING)
        stream.stage(StageName.PREPARING)
        stream.chunk("half")
        raise exc

    return chat


@pytest.mark.parametrize("exc", [OSError("disk"), RuntimeError("bug")])
def test_a_turn_that_fails_mid_answer_ends_the_body_without_an_end_event(tmp_path, monkeypatch, caplog, exc) -> None:
    import http.client

    from tests.test_audit_corr_001 import _serve

    httpd, core, _url = _serve(tmp_path)
    monkeypatch.setattr(core, "chat", _fails_after_one_chunk(exc))
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=5)
    try:
        body = json.dumps({"input": "x", "stream": True})
        conn.request("POST", "/v1/chat", body=body, headers={"Content-Type": "application/json"})
        sock = conn.sock
        events = conn.getresponse().read()
        assert b"half" in events
        assert not any(name in events for name in (b"event: end", b"event: answer", b"event: error"))
        conn.request("GET", "/v1/events?limit=1")
        assert json.loads(conn.getresponse().read())["ok"]
        assert conn.sock is sock, "the reply promised to keep the connection"
        assert any(r.exc_info and r.exc_info[1] is exc for r in caplog.records)
    finally:
        conn.close()
        httpd.shutdown()
        httpd.server_close()


def test_a_failed_write_closes_the_connection(tmp_path, monkeypatch) -> None:
    import http.client

    from tests.test_audit_corr_001 import _serve

    httpd, core, _url = _serve(tmp_path)
    monkeypatch.setattr(core, "chat", _fails_after_one_chunk(OSError("disk")))
    # Seen from the server: on Windows a client can miss the end of a connection that the server ends first.
    closed = threading.Event()
    end = httpd.shutdown_request

    def shutdown_request(request: Any) -> None:
        end(request)
        closed.set()

    monkeypatch.setattr(httpd, "shutdown_request", shutdown_request)
    writer = vars(socketserver)["_SocketWriter"]
    real = writer.write

    def write(self: Any, raw: bytes) -> int:
        if b"half" in raw:
            raise TimeoutError("timed out")
        return real(self, raw)

    monkeypatch.setattr(writer, "write", write)
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=5)
    try:
        body = json.dumps({"input": "x", "stream": True})
        conn.request("POST", "/v1/chat", body=body, headers={"Content-Type": "application/json"})
        assert closed.wait(5), "the client would wait for the rest of the answer"
    finally:
        conn.close()
        httpd.shutdown()
        httpd.server_close()


def test_an_http_1_0_client_gets_the_stream_without_chunks(tmp_path) -> None:
    from tests.test_audit_corr_001 import _serve

    httpd, _core, _url = _serve(tmp_path)
    try:
        body = json.dumps({"input": "x", "stream": True, "thread_id": "thread_missing"}).encode()
        with socket.create_connection(httpd.server_address, timeout=15) as sock:
            sock.sendall(
                b"POST /v1/chat HTTP/1.0\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n%b"
                % (len(body), body)
            )
            data = b""
            while b"event: end\n" not in data:
                part = sock.recv(65536)
                assert part, data
                data += part
        head, events = data.split(b"\r\n\r\n", 1)
        assert b"Transfer-Encoding" not in head and b"Connection: close" in head
        assert events.startswith((b"event: ", b": ping"))
    finally:
        httpd.shutdown()
        httpd.server_close()


_COMPLETION_MODE = {"value": "sse"}


class _FakeCompletions(BaseHTTPRequestHandler):
    # Close-per-request resets loopback connections on Windows (ADR-052).
    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:
        n = int(self.headers.get("Content-Length") or 0)
        json.loads(self.rfile.read(n) or b"{}")
        mode = _COMPLETION_MODE["value"]
        if mode == "json":
            raw = json.dumps(
                {
                    "choices": [{"message": {"content": "整段"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 2},
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        frames = [
            f"data: {json.dumps(event)}\n\n".encode()
            for event in (
                {"choices": [{"delta": {"content": "A"}}]},
                {"choices": [{"delta": {"content": "B"}}]},
                {"choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3}},
            )
        ] + [b"data: [DONE]\n\n"]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(sum(map(len, frames))))
        self.end_headers()
        try:
            for i, frame in enumerate(frames):
                if mode == "slow" and i == 1:
                    time.sleep(0.4)
                self.wfile.write(frame)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):  # the client stopped reading
            self.close_connection = True

    def log_message(self, fmt: str, *args: Any) -> None:
        return


def _provider(port: int) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider("local", f"http://127.0.0.1:{port}/v1", "m", api_key="k", timeout=5)


def test_openai_compatible_streams_stops_and_accepts_one_json_body() -> None:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FakeCompletions)
    _COMPLETION_MODE["value"] = "sse"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    port = httpd.server_address[1]
    try:
        chunks: list[str] = []
        streamed = _provider(port).generate("hi", on_chunk=chunks.append)
        assert chunks == ["A", "B"]
        assert streamed.text == "AB"
        streamed_usage = streamed.usage or {}
        streamed_meta = streamed.metadata or {}
        assert streamed_usage["completion_tokens"] == 2
        assert streamed_meta["streamed"] is True

        _COMPLETION_MODE["value"] = "slow"
        flag = {"stop": False}

        def on_chunk(text: str) -> None:
            flag["stop"] = True

        cut = _provider(port).generate("hi", on_chunk=on_chunk, should_stop=lambda: flag["stop"])
        assert cut.text == "A"
        cut_meta = cut.metadata or {}
        assert cut_meta["stopped"] is True

        _COMPLETION_MODE["value"] = "json"
        whole: list[str] = []
        once = _provider(port).generate("hi", on_chunk=whole.append)
        assert whole == []
        assert once.text == "整段"
        once_meta = once.metadata or {}
        assert once_meta.get("streamed") is not True
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.parametrize("failure", [RuntimeError("turn broke"), OSError("disk went away")])
def test_an_unexpected_failure_is_logged_and_reaches_both_transports(tmp_path, caplog, failure) -> None:
    from tests.test_audit_corr_001 import _serve

    httpd, core, _url = _serve(tmp_path)
    try:

        def broken(*_args: Any, **_kwargs: Any) -> Any:
            raise failure

        core.chat = broken
        port = httpd.server_address[1]
        with caplog.at_level(logging.ERROR):
            _status, _ctype, events = _read_events(port, {"input": "x", "stream": True})
            plain = httpx.post(f"http://127.0.0.1:{port}/v1/chat", json={"input": "x"}, timeout=15)
        kinds = [name for name, _ in events if name != "ping"]
        assert kinds == ["error", "end"]
        assert [body for name, body in events if name == "error"] == [{"ok": False, "error": "internal_error"}]
        assert plain.status_code == 500
        assert plain.json() == {"ok": False, "error": "internal_error"}
        assert sum("chat turn failed" in record.getMessage() for record in caplog.records) == 2
    finally:
        httpd.shutdown()
        httpd.server_close()

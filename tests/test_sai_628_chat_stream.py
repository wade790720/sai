"""SAI-628: a chat turn can stream, and a stop keeps the partial answer."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
import pytest

from sai.models.base import ModelProvider
from sai.models.providers.openai_compatible import OpenAICompatibleProvider
from sai.models.schema import ModelResponse
from sai.runtime.turn_stream import StageName, TurnStream, TurnStreamOrder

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


def _read_events(
    port: int, body: dict[str, Any], *, stop_on: str | None = None
) -> tuple[int, str, list[tuple[str, Any]]]:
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
            if stop_on and name == "chunk" and payload.get("text") == stop_on:
                conn.close()
                return status, ctype, found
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
    """Sends one piece, then waits until the client has gone."""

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


def test_stopping_mid_stream_keeps_the_partial_answer_and_its_usage(tmp_path) -> None:
    from tests.test_audit_corr_001 import _serve

    httpd, core, _url = _serve(tmp_path)
    try:
        provider = _Holds()
        _install(core, provider)
        _read_events(
            httpd.server_address[1],
            {"input": "停", "provider": "local_openai_compatible", "stream": True},
            stop_on="one",
        )
        assistant = None
        for _ in range(50):
            threads = core.list_threads()
            if threads:
                detail = core.get_thread(threads[0]["id"])
                found = [m for m in detail["messages"] if m["role"] == "ASSISTANT"]
                if found:
                    assistant = found[-1]
                    break
            time.sleep(0.05)
        assert assistant is not None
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


_COMPLETION_MODE = {"value": "sse"}


class _FakeCompletions(BaseHTTPRequestHandler):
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
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for piece in ("A", "B"):
            if mode == "slow" and piece == "B":
                time.sleep(0.4)
            line = json.dumps({"choices": [{"delta": {"content": piece}}]})
            try:
                self.wfile.write(f"data: {line}\n\n".encode())
                self.wfile.flush()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                return
        usage = json.dumps({"choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3}})
        try:
            self.wfile.write(f"data: {usage}\n\ndata: [DONE]\n\n".encode())
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            return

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

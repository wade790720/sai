"""SAI-625: the read-only MCP client refuses when the switch is off, and never starts the runtime."""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

import pytest

from sai.interfaces.mcp.server import run_tool
from sai.models.provider_settings import ProviderSettingsStore
from sai.paths import get_data_dir

pytestmark = pytest.mark.quick

ROOT = Path(__file__).resolve().parents[1]
SECRET = "sk-TESTKEY12345678"


class _Stub(BaseHTTPRequestHandler):
    # Close-per-request resets loopback connections on Windows (ADR-052).
    protocol_version = "HTTP/1.1"

    def _reply(self, payload: object) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        server = self.server
        assert isinstance(server, _StubServer)
        server.hits.append((parsed.path, parse_qs(parsed.query)))
        if parsed.path == "/v1/settings/mcp-read":
            self._reply({"ok": True, "v": 1, "allowed": server.allowed})
        elif parsed.path == "/v1/knowledge/search":
            self._reply(server.search)
        elif parsed.path.startswith("/v1/library/sources/"):
            self._reply(
                {
                    "ok": True,
                    "source": {"id": parsed.path.rsplit("/", 1)[-1], "title": "note", "original": {"uri": None}},
                }
            )
        elif parsed.path == "/v1/claims":
            self._reply(
                {
                    "ok": True,
                    "count": 1,
                    "claims": [
                        {"id": "c1", "status": "confirmed", "text": "a claim", "evidence": [{"source_id": "src-1"}]}
                    ],
                }
            )
        else:
            self._reply({"ok": False, "error": "not_found"})

    def log_message(self, fmt: str, *args: object) -> None:
        return


class _StubServer(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Stub)
        self.allowed = False
        self.hits: list[tuple[str, dict]] = []
        self.search = {
            "ok": True,
            "count": 2,
            "items": [
                {
                    "source_id": "src-1",
                    "type": "SOURCE",
                    "title": r"C:\Users\Wade\notes\note.md",
                    "excerpt": f"see {SECRET}",
                    "uri": r"C:\Users\Wade\notes\note.md",
                    "evidence_grade": "quote",
                    "confirmed": False,
                },
                {"source_id": "src-1", "type": "CONCEPT", "title": "推論", "excerpt": "a guess", "confirmed": False},
            ],
        }


@pytest.fixture
def stub(monkeypatch: pytest.MonkeyPatch):
    server = _StubServer()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("SAI_RUNTIME_URL", f"http://127.0.0.1:{server.server_address[1]}")
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def _map(value: object) -> dict[str, object]:
    assert isinstance(value, dict)
    return {str(key): item for key, item in value.items()}


def _seq(value: object) -> list[object]:
    assert isinstance(value, list)
    return list(value)


def _audit_text() -> str:
    path = get_data_dir() / "mcp" / "calls.jsonl"
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def test_schema_rejects_before_any_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SAI_RUNTIME_URL", "http://127.0.0.1:9")
    outcome = run_tool("search_knowledge", {"q": "  "})
    assert outcome.status == "schema"
    assert outcome.message.startswith("schema.")
    row = json.loads(_audit_text().strip().splitlines()[-1])
    assert row["status"] == "schema" and row["tool"] == "search_knowledge"


def test_switch_off_refuses_and_does_not_search(stub: _StubServer) -> None:
    outcome = run_tool("search_knowledge", {"q": SECRET})
    assert outcome.status == "refused"
    assert outcome.message.startswith("consent_off.")
    assert [path for path, _query in stub.hits] == ["/v1/settings/mcp-read"]
    assert SECRET not in _audit_text()
    assert "consent" in _audit_text() or "refused" in _audit_text()


def test_search_keeps_source_and_inference_apart_and_drops_secrets(stub: _StubServer) -> None:
    stub.allowed = True
    outcome = run_tool("search_knowledge", {"q": "筆記"})
    assert outcome.status == "ok"
    items = _seq(outcome.body["items"])
    first, second = _map(items[0]), _map(items[1])
    assert first["type"] == "SOURCE"
    assert first["source_id"] == "src-1"
    assert first["title"] == "note.md"
    assert first["uri"] is None
    assert first["evidence_grade"] == "quote"
    assert first["confirmed"] is False
    excerpt = first["excerpt"]
    assert SECRET not in json.dumps(outcome.body)
    assert isinstance(excerpt, str) and "[REDACTED]" in excerpt
    assert second["type"] == "CONCEPT"
    assert second["title"] == "推論"
    assert SECRET not in _audit_text()

    source = run_tool("get_source", {"source_id": "src-1"})
    assert source.status == "ok" and _map(source.body["source"])["id"] == "src-1"
    claims = run_tool("list_claims", {"scope": "library"})
    assert claims.status == "ok"
    claim = _map(_seq(claims.body["claims"])[0])
    assert claim["status"] == "confirmed"
    assert _map(_seq(claim["evidence"])[0])["source_id"] == "src-1"
    bad = run_tool("get_source", {"source_id": "../etc/passwd"})
    assert bad.status == "schema"
    assert "/v1/library/sources/" not in "".join(path for path, _query in stub.hits[-1:])


def test_runtime_down_stays_down(monkeypatch: pytest.MonkeyPatch) -> None:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    monkeypatch.setenv("SAI_RUNTIME_URL", f"http://127.0.0.1:{port}")
    outcome = run_tool("list_claims", {"scope": "library"})
    assert outcome.status == "runtime_down"
    assert "不會啟動" in outcome.message
    probe = socket.socket()
    try:
        assert probe.connect_ex(("127.0.0.1", port)) != 0
    finally:
        probe.close()
    row = json.loads(_audit_text().strip().splitlines()[-1])
    assert row["v"] == 1 and row["tool"] == "list_claims" and row["status"] == "runtime_down"
    assert "text" not in row and "claims" not in row


def test_old_settings_file_loads_off_and_is_not_rewritten(tmp_path: Path) -> None:
    path = tmp_path / "providers.json"
    original = '{"workspace_id": "local", "providers": {}}\n'
    path.write_text(original, encoding="utf-8")
    store = ProviderSettingsStore(path)
    assert store.mcp_read() == {"v": 1, "allowed": False}
    assert path.read_text(encoding="utf-8") == original
    future = tmp_path / "future.json"
    future.write_text(json.dumps({"mcp_read": {"v": 2, "allowed": True}}), encoding="utf-8")
    assert ProviderSettingsStore(future).mcp_read()["allowed"] is False
    with pytest.raises(TypeError):
        store.update_mcp_read(allowed="true")
    assert store.update_mcp_read(allowed=True)["allowed"] is True
    assert json.loads(path.read_text(encoding="utf-8"))["mcp_read"] == {"v": 1, "allowed": True}


def _http(method: str, url: str, body: dict | None = None) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_settings_route_and_stdio_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """tools/list and tools/call against an isolated runtime, over the real stdio transport."""
    import asyncio

    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    from tests.test_audit_corr_001 import _serve

    httpd, _core, base = _serve(tmp_path)
    monkeypatch.setenv("SAI_RUNTIME_URL", base)

    async def session() -> tuple[list[str], list[dict]]:
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "sai.interfaces.mcp"],
            cwd=str(ROOT),
            env={
                **os.environ,
                "SAI_ROOT": os.environ["SAI_ROOT"],
                "SAI_RUNTIME_URL": base,
                "PYTHONPATH": str(ROOT),
            },
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
            await client.initialize()
            listed = await client.list_tools()
            names = [tool.name for tool in listed.tools]
            calls = []
            for name, arguments in (
                ("search_knowledge", {"q": "隔離筆記"}),
                ("get_source", {"source_id": "missing-source"}),
                ("list_claims", {"scope": "library"}),
            ):
                result = await client.call_tool(name, arguments)
                text = "".join(getattr(block, "text", "") for block in result.content)
                calls.append({"name": name, "isError": result.isError, "text": text})
            return names, calls

    try:
        status, view = _http("GET", base + "/v1/settings/mcp-read")
        assert status == 200 and view["allowed"] is False
        names, refused = asyncio.run(session())
        assert names == ["search_knowledge", "get_source", "list_claims"]
        assert all(call["isError"] and "consent_off." in call["text"] for call in refused)
        status, view = _http("POST", base + "/v1/settings/mcp-read", {"allowed": True})
        assert status == 200 and view["allowed"] is True
        status, rejected = _http("POST", base + "/v1/settings/mcp-read", {"allowed": "true"})
        assert status == 400 and "true or false" in rejected["error"]
        status, view = _http("GET", base + "/v1/settings/mcp-read")
        assert status == 200 and view["allowed"] is True
        _names, allowed = asyncio.run(session())
        assert allowed[0]["isError"] is False
        search = json.loads(allowed[0]["text"])
        assert search["ok"] is True and "items" in search
        assert allowed[1]["isError"] is False
        assert json.loads(allowed[1]["text"])["ok"] is False
        assert allowed[2]["isError"] is False
        claims = json.loads(allowed[2]["text"])
        assert claims["ok"] is True and "claims" in claims
    finally:
        httpd.shutdown()
        httpd.server_close()

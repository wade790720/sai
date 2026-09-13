"""Minimal local HTTP seam for Sai Core UI (RUNTIME-002).

Browser → local Sai backend → SaiCore → ModelRouter

Never exposes API keys. Stdlib only (no FastAPI dependency).

  python -m sai.runtime.server
  python -m sai.runtime.server --port 8787 --mock
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional
from urllib.parse import urlparse

from sai.models.secrets import scrub_secrets
from sai.runtime.core import SaiCore
from sai.runtime.schema import SaiRequest, SelectedContext

_CORE: Optional[SaiCore] = None


def get_core() -> SaiCore:
    global _CORE
    if _CORE is None:
        _CORE = SaiCore(prefer_mock=True, development_mode=True)
    return _CORE


class SaiRuntimeHandler(BaseHTTPRequestHandler):
    server_version = "SaiRuntime/0.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        # Keep quiet — avoid dumping request lines with user text in CI noise
        return

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _json(self, code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(scrub_secrets(payload), ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self._cors()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        core = get_core()
        if path in ("/v1/status", "/status", "/health"):
            self._json(200, {"ok": True, **core.safe_status()})
            return
        self._json(404, {"ok": False, "error": "not_found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        core = get_core()
        data = self._read_json()

        if path in ("/v1/chat", "/chat"):
            selected = None
            sc = data.get("selected_context")
            if isinstance(sc, dict) and sc.get("type") and sc.get("id") and sc.get("label"):
                selected = SelectedContext(
                    type=str(sc["type"]),
                    id=str(sc["id"]),
                    label=str(sc["label"]),
                    summary=sc.get("summary"),
                    metadata=dict(sc.get("metadata") or {}),
                )
            req = SaiRequest(
                input=str(data.get("input") or data.get("message") or ""),
                capability=data.get("capability"),
                selected_context=selected,
                metadata=dict(data.get("metadata") or {}),
                locale=data.get("locale"),
            )
            resp = core.handle(req)
            self._json(200, {"ok": resp.status != "error", "response": resp.to_safe_dict()})
            return

        if path in ("/v1/session/clear", "/session/clear"):
            core.clear_session()
            self._json(200, {"ok": True, "conversation_turns": 0})
            return

        self._json(404, {"ok": False, "error": "not_found"})


def serve(host: str = "127.0.0.1", port: int = 8787, *, prefer_mock: bool = True) -> None:
    global _CORE
    _CORE = SaiCore(prefer_mock=prefer_mock, development_mode=True)
    httpd = ThreadingHTTPServer((host, port), SaiRuntimeHandler)
    print(f"Sai Core runtime listening on http://{host}:{port}")
    print("Endpoints: GET /v1/status  POST /v1/chat  POST /v1/session/clear")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        httpd.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sai Core local runtime HTTP seam")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--mock", action="store_true", default=True, help="Prefer MockProvider (default)")
    parser.add_argument("--live-prefer", action="store_true", help="Prefer cloud providers first")
    args = parser.parse_args(argv)
    prefer_mock = not args.live_prefer
    serve(args.host, args.port, prefer_mock=prefer_mock)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

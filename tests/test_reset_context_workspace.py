"""SAI-RESET-001 gate: POST /v1/context must not write into a client-chosen Workspace.

Found in the clean-slate preparation: the real data held `workspace.mvp-e2e`
test records because the route trusted a `workspace_id` in the request body.
The trusted Workspace is the runtime's own (`core.workspace_id`) — the same
contract the WORLD-001E.1 reset routes already enforce. Tests that need another
Workspace build their own core with it (the existing TEST-ISOLATION seam).
"""

from __future__ import annotations

import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from sai.runtime.core import SaiCore
from sai.runtime.memory import MemoryStore
from sai.runtime.personal_context import PersonalContextStore
from tests.test_runtime_settings_002 import _post


def _serve(monkeypatch, core):
    from sai.runtime import server as srv

    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def _core(tmp_path: Path, ws: str = "workspace.local-default") -> SaiCore:
    return SaiCore(prefer_mock=True, development_mode=True, workspace_id=ws,
                   personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path / "context"),
                   memory=MemoryStore(persist=True, persist_dir=tmp_path / "memory"))


def _rows(tmp_path: Path) -> list[dict]:
    p = tmp_path / "context" / "items.jsonl"
    return [json.loads(x) for x in p.read_text("utf-8").splitlines() if x.strip()] if p.exists() else []


def test_client_cannot_write_into_another_workspace(monkeypatch, tmp_path: Path) -> None:
    httpd, base = _serve(monkeypatch, _core(tmp_path))
    try:
        status, body = _post(f"{base}/v1/context", {"category": "GOAL", "title": "x", "content": "x",
                                                     "workspace_id": "workspace.mvp-e2e"})
    finally:
        httpd.shutdown()
    assert status == 400 and body["ok"] is False
    assert _rows(tmp_path) == []  # fail closed: nothing written, in any Workspace


def test_legitimate_context_writes_still_work(monkeypatch, tmp_path: Path) -> None:
    core = _core(tmp_path)
    httpd, base = _serve(monkeypatch, core)
    try:
        s1, _ = _post(f"{base}/v1/context", {"category": "GOAL", "title": "g", "content": "Ship it."})
        s2, _ = _post(f"{base}/v1/context", {"category": "GOAL", "title": "h", "content": "Ship more.",
                                             "workspace_id": core.workspace_id})  # explicit and matching
    finally:
        httpd.shutdown()
    assert s1 in (200, 201) and s2 in (200, 201)
    assert {r["workspace_id"] for r in _rows(tmp_path)} == {"workspace.local-default"}


def test_isolated_test_workspace_seam_still_works(monkeypatch, tmp_path: Path) -> None:
    """TEST-ISOLATION: a test that needs another Workspace builds its own core with it."""
    httpd, base = _serve(monkeypatch, _core(tmp_path, ws="workspace.test-isolated"))
    try:
        status, body = _post(f"{base}/v1/context", {"category": "PREFERENCE", "title": "p", "content": "tea"})
    finally:
        httpd.shutdown()
    assert status in (200, 201) and body["item"]["workspace_id"] == "workspace.test-isolated"

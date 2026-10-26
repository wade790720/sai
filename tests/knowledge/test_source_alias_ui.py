"""SOURCE-ALIAS-UI-001: a human alias is findable, and it is not a citation."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import yaml

from sai.knowledge.models import KnowledgeBundle, KnowledgeScope, KnowledgeScopeKind, Source, SourceKind
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.core import SaiCore

WS = "workspace.local-default"
ALIAS = "蒼鷺調查"


def _workspace(root: Path) -> WorkspaceKnowledgeStore:
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)
    text = "Heron colonies were surveyed on the north ridge."
    bundle = KnowledgeBundle(
        id="bundle.heron",
        scope=scope,
        created_at="2026-10-26T00:00:00+00:00",
        sources=[Source(id="source.heron", source_kind=SourceKind.ARTICLE, title="Heron Survey Field Notes")],
    )
    folder = root / WS
    folder.mkdir(parents=True)
    (folder / "bundle.heron.yaml").write_text(
        yaml.safe_dump(bundle.model_dump(mode="json"), allow_unicode=True), encoding="utf-8",
    )
    (folder / "bundle.heron.segments.jsonl").write_text(
        json.dumps({
            "id": "segment.0001", "ordinal": 1, "text": text, "heading": None,
            "char_start": 0, "char_end": len(text), "source_ref": "source.heron",
        }, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return WorkspaceKnowledgeStore(persist_dir=root)


def _call(url: str, body: dict | None = None) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        url, data=data, method="GET" if body is None else "POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def test_adding_an_alias_makes_a_chinese_query_hit_without_citing_it(monkeypatch, tmp_path: Path):
    core = SaiCore(
        prefer_mock=True, development_mode=True, workspace_id=WS,
        persist_knowledge=True, knowledge=_workspace(tmp_path),
    )
    from sai.runtime import server as srv

    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        status, added = _call(f"{base}/v1/library/sources/source.heron/aliases", {"alias": ALIAS})
        assert status == 200, added
        assert added["alias"]["alias"] == ALIAS
        status, found = _call(f"{base}/v1/knowledge/search?q={urllib.parse.quote(ALIAS + '的重點是什麼')}")
        assert status == 200, found
        sources = [item for item in found["items"] if item["source_id"] == "source.heron"]
        assert sources
        for item in found["items"]:
            assert ALIAS not in (item.get("title") or "")
            assert ALIAS not in (item.get("excerpt") or "")
    finally:
        httpd.shutdown()

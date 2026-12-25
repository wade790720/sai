"""Quick search asks for concepts only, so the sources that match the same words take none of their places."""

from __future__ import annotations

import json
import threading
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from sai.knowledge.models import Concept, KnowledgeBundle, KnowledgeScope, KnowledgeScopeKind, Source, SourceKind
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.core import SaiCore

WS = "workspace.local-default"
SCOPE = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)
CONCEPTS = [f"定價概念{n}" for n in "甲乙丙丁戊己庚"]


def _save(folder: Path, bundle: KnowledgeBundle, text: str = "") -> None:
    dumped = yaml.safe_dump(bundle.model_dump(mode="json"), allow_unicode=True)
    (folder / f"{bundle.id}.yaml").write_text(dumped, encoding="utf-8")
    if text:
        segment = {
            "id": "segment.0001",
            "ordinal": 1,
            "text": text,
            "heading": "定價概念的整理",
            "char_start": 0,
            "char_end": len(text),
            "source_ref": bundle.sources[0].id,
        }
        (folder / f"{bundle.id}.segments.jsonl").write_text(json.dumps(segment) + "\n", encoding="utf-8")


def _workspace(root: Path, sources: int) -> WorkspaceKnowledgeStore:
    folder = root / WS
    folder.mkdir(parents=True)
    # Each concept comes from a source of its own, more of them than one prompt may cite.
    concepts = [
        Concept(id=f"concept.{i}", canonical_name=name, description="說明。" * 100, source_refs=[f"source.of{i}"])
        for i, name in enumerate(CONCEPTS)
    ]
    own = [Source(id=f"source.of{i}", source_kind=SourceKind.ARTICLE, title="讀書心得") for i in range(len(CONCEPTS))]
    created = "2026-10-26T00:00:00+00:00"
    _save(folder, KnowledgeBundle(id="bundle.a", scope=SCOPE, created_at=created, sources=own, concepts=concepts))
    for i in range(sources):
        source = Source(id=f"source.{i:02}", source_kind=SourceKind.ARTICLE, title=f"定價概念第 {i} 份")
        created = "2026-10-27T00:00:00+00:00"
        bundle = KnowledgeBundle(id=f"bundle.s{i:02}", scope=SCOPE, created_at=created, sources=[source])
        _save(folder, bundle, f"第 {i} 份來源談定價概念，也談價值定價與成本。")
    return WorkspaceKnowledgeStore(persist_dir=root)


def _search(monkeypatch: pytest.MonkeyPatch, root: Path, sources: int, query: str) -> list[dict]:
    from sai.runtime import server as srv

    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        workspace_id=WS,
        persist_knowledge=True,
        knowledge=_workspace(root, sources),
    )
    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{httpd.server_address[1]}/v1/knowledge/search?{query}"
        with urllib.request.urlopen(url, timeout=30) as resp:
            return json.loads(resp.read())["items"]
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.parametrize(("words", "expected"), [("定價 成本", CONCEPTS), ("我的知識庫裡有什麼", [])])
def test_fifty_related_sources_do_not_change_the_concepts_listed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, words: str, expected: list[str]
) -> None:
    query = urllib.parse.urlencode({"q": words, "type": "CONCEPT"})
    before = _search(monkeypatch, tmp_path / "before", 0, query)
    after = _search(monkeypatch, tmp_path / "after", 50, query)
    print("before", [i["title"] for i in before], "after", [i["title"] for i in after])
    assert [i["title"] for i in before] == expected
    assert after == before


def test_a_search_without_a_type_still_finds_sources(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    items = _search(monkeypatch, tmp_path, 3, urllib.parse.urlencode({"q": "成本定價概念"}))
    assert "SOURCE" in {i["type"] for i in items}

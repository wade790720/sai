"""SEC-SOURCE-PATH-001: no local filesystem path leaves the runtime as a URL.

Internal provenance keeps the exact path (Source.uri, stored messages); what
goes out over HTTP carries a safe name, an opaque ref, the authority, real
PDF pages, and `url` only for a genuine http(s) link.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge.ingestion import IngestionRequest, run_ingestion
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.knowledge.workspace_store import promote_bundle
from sai.runtime.citations import build_citation_catalog
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID
from sai.runtime.safe_source import outward, safe_title, safe_url
from sai.runtime.schema import SaiRequest
from sai.runtime.turn_stream import AnswerEvent, ErrorEvent, encode_event
from tests.test_runtime_chat_003b import PAGES, make_pdf, up

LOCAL = [
    r"C:\Users\Wade_TPE\Desktop\Notion\動畫體悟紀錄 e398.md",
    "C:/Users/Wade_TPE/Desktop/notes.md",
    "c:\\users\\x\\n.md",
    "/home/wade/notes/secret.md",
    "/Users/wade/Documents/a.pdf",
    r"\\fileserver\share\team\plan.docx",
    "//fileserver/share/plan.docx",
    "file:///C:/Users/Wade_TPE/notes.md",
    "file://localhost/etc/passwd",
    "C%3A%5CUsers%5CWade_TPE%5Cnotes.md",
    "%2Fhome%2Fwade%2Fnotes.md",
    "~/notes.md",
    "notes/relative.md",
]
UNSAFE = ["javascript:alert(1)", "data:text/html,<b>x</b>", "vbscript:msgbox", "smb://server/share",
          "ftp://host/file", "https:///C:/Users/x", r"https://C:\Users\x", "https://ex ample.com/a",
          "http://", "", "   ", None, 42]
SAFE = ["https://zh.wikipedia.org/wiki/%E5%8B%95%E7%95%AB", "http://example.com/a?b=1#c",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "HTTPS://Example.COM/x", "  https://example.com/pad  "]


@pytest.mark.parametrize("value", [*LOCAL, *UNSAFE])
def test_local_and_unsafe_never_become_urls(value) -> None:
    assert safe_url(value) is None


@pytest.mark.parametrize("value", SAFE)
def test_real_web_links_stay(value) -> None:
    assert safe_url(value) == value.strip()


def test_path_like_titles_become_file_names_and_titles_stay() -> None:
    assert safe_title(r"C:\Users\Wade_TPE\Desktop\Notion\動畫體悟紀錄.md") == "動畫體悟紀錄.md"
    assert safe_title("/home/wade/plan.pdf") == "plan.pdf"
    assert safe_title("file:///C:/Users/x/%E7%AD%86%E8%A8%98.md") == "筆記.md"
    assert safe_title("動畫體悟紀錄") == "動畫體悟紀錄"
    assert safe_title("A/B testing: what works") == "A/B testing: what works"


def test_catalog_keeps_provenance_but_not_the_path() -> None:
    item = {"source_id": "source.ingest.x", "type": "SOURCE", "title": "動畫體悟紀錄", "excerpt": "慎密的計算"}
    [entry] = build_citation_catalog([item], uri_by_source={"source.ingest.x": LOCAL[0]})
    assert entry["url"] is None and entry["source_ref"] == "source.ingest.x"
    assert entry["title"] == "動畫體悟紀錄" and entry["snippet"] == "慎密的計算"
    [web] = build_citation_catalog([item], uri_by_source={"source.ingest.x": SAFE[0]})
    assert web["url"] == SAFE[0]


def test_outward_redacts_url_keys_anywhere_and_touches_nothing_else() -> None:
    stored: dict[str, Any] = {
        "messages": [
            {
                "content": "see C:\\Users\\me\\a.md in my note",
                "metadata": {
                    "citations": [{"url": LOCAL[0], "title": "a", "snippet": "C:\\x"}, {"url": SAFE[0]}],
                    "read_sources": [{"url": SAFE[2], "final_url": "file:///etc/x"}],
                },
            }
        ],
        "sources": [{"uri": LOCAL[3], "title": "secret"}],
    }
    out = outward(stored)
    cites = out["messages"][0]["metadata"]["citations"]
    assert cites[0]["url"] is None and cites[1]["url"] == SAFE[0] and cites[0]["snippet"] == "C:\\x"
    assert out["messages"][0]["content"] == stored["messages"][0]["content"]
    assert out["messages"][0]["metadata"]["read_sources"][0] == {"url": SAFE[2], "final_url": None}
    assert out["sources"][0]["uri"] is None
    assert stored["sources"][0]["uri"] == LOCAL[3]


def _get(base: str, path: str):
    req = urllib.request.Request(base + path, headers={"Origin": "http://localhost:5173"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def _ingest(core, tmp_path: Path) -> Path:
    doc = tmp_path / "Private Notes" / "動畫體悟紀錄.md"
    doc.parent.mkdir(parents=True)
    doc.write_text("# 動畫體悟\n\n慎密的計算和理論完成，數學與動畫完美結合。角色動作的節奏來自曲線。\n", encoding="utf-8")
    run = run_ingestion(IngestionRequest(source_path=str(doc), run_id="sec-path-run",
                                         requested_destination_scope=KnowledgeScope(
                                             kind=KnowledgeScopeKind.WORKSPACE, id=DEFAULT_WORKSPACE_ID)),
                        staging_root=tmp_path / "staging")
    assert run.status.value == "STAGED"
    bundle = promote_bundle(
        "sec-path-run",
        destination_scope=KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=DEFAULT_WORKSPACE_ID),
        staging_root=tmp_path / "staging",
        workspace_root=core.knowledge.root,
    )
    core.knowledge.reload()
    core.library.on_promoted(bundle)
    return doc


def _serve_isolated(tmp_path: Path):
    import threading
    from http.server import ThreadingHTTPServer

    from sai.attachments import AttachmentService
    from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
    from sai.runtime import server as server_module
    from sai.runtime.core import SaiCore

    core = SaiCore(prefer_mock=True, development_mode=True,
                   knowledge=WorkspaceKnowledgeStore(persist_dir=tmp_path / "workspace"),
                   attachments=AttachmentService(root=tmp_path / "att"))
    server_module._CORE = core
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, core, f"http://127.0.0.1:{httpd.server_address[1]}"


def test_http_old_knowledge_new_pdf_and_history_carry_no_paths(tmp_path: Path, monkeypatch) -> None:
    httpd, core, base = _serve_isolated(tmp_path)
    try:
        assert str(core.knowledge.root).startswith(str(tmp_path))
        doc = _ingest(core, tmp_path)
        assert str(doc) in [s.uri for s in core.knowledge.list_sources(scope_id=core.workspace_id)]
        rec = up(core.attachments, make_pdf(PAGES), "plan.pdf")
        real = core.router.generate_request

        def answer(request, **kw):
            resp = real(request, **kw)
            resp.text = "動畫的節奏來自曲線 [S4]。啟動代號是 ZEBRA-42 [S3]。"
            return resp

        monkeypatch.setattr(core.router, "generate_request", answer)
        resp, thread = core.chat(SaiRequest(input="動畫的節奏 和 launch code name",
                                            metadata={"attachments": [rec.summary()]}))
        kinds = {e.get("source_kind") or e.get("provider"): e for e in core.last_run.citation_catalog}
        assert all(e["url"] is None for e in core.last_run.citation_catalog)
        cited = {c["title"]: c for c in resp.metadata["citations"]}
        assert cited["plan.pdf · 第 3 頁"]["page"] == 3
        [knowledge] = [c for c in resp.metadata["citations"] if c.get("scope_id")]
        assert knowledge["url"] is None and knowledge["title"] == "動畫體悟" and knowledge["source_ref"]
        core.conversations.append_message(thread_id=thread["id"], role="ASSISTANT", content="old answer [1]",
                                          workspace_id=core.workspace_id,
                                          metadata={"citations": [{"url": str(doc), "title": "動畫體悟紀錄"}]})
        outward_json = ""
        for path in (
            "/v1/status",
            "/v1/library/sources",
            f"/v1/conversations/{thread['id']}/messages",
            f"/v1/runs/{resp.run_id}",
            "/v1/events?limit=200",
            "/v1/conversations",
        ):
            status, body = _get(base, path)
            outward_json += json.dumps(body, ensure_ascii=False)
        for leak in (str(doc), str(doc).replace("\\", "\\\\"), str(tmp_path), "Private Notes"):
            assert leak not in outward_json, leak
        status, body = _get(base, "/v1/library/sources")
        [src] = body["sources"]
        assert "uri" not in src and src["title"] and src["id"]
        status, body = _get(base, f"/v1/library/sources/{src['id']}")
        original = body["source"]["original"]
        assert status == 200 and original["uri"] is None and original["location"] == "LOCAL_FILE"
        assert kinds
    finally:
        httpd.shutdown()


WINDOWS_PATH = "C:\\Users\\me\\private.pdf"


@pytest.mark.parametrize("event_type", [AnswerEvent, ErrorEvent])
def test_streamed_answer_and_error_events_carry_no_paths(event_type) -> None:
    body = {"response": {"metadata": {"citations": [{"url": WINDOWS_PATH}, {"url": "https://example.com/a"}]}}}
    sent = encode_event(event_type(event_type.__name__[:-5].lower(), body)).decode()
    assert "private.pdf" not in sent
    assert "https://example.com/a" in sent

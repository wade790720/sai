"""The Owner deletes a source from the Library: its whole document is withdrawn, nothing else is removed."""

from __future__ import annotations

import hashlib
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from sai.knowledge.claims import ClaimStore, EvidenceRef
from sai.knowledge.library import Library
from sai.knowledge.models import Source, SourceKind
from sai.knowledge.source_alias import SourceAliasStore
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime import refine as refine_mod
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from tests.knowledge.test_archive_export import _files, _open, _put, _source
from tests.knowledge.test_source_revisions import PAGES, _drop, _setup, _sid
from tests.test_living_004r1 import WS, build_workspace
from tests.test_runtime_chat_003b import make_pdf

OTHER = "workspace.other"


def _shelves(library: Library) -> list[dict]:
    return [json.loads(line) for line in library.file.read_text(encoding="utf-8").splitlines()]


def _refined(library: Library, source_id: str, refined_id: str) -> None:
    path = refine_mod.store_file(library)
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"type": "result", "source_id": source_id,
           "result": {"id": refined_id, "source_id": source_id, "body": {"paragraphs": [{"text": "x"}]}}}
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")


def _claim(library: Library, source_id: str, text: str) -> None:
    ClaimStore.for_library(library).propose(
        text, [EvidenceRef(source_id=source_id, quote="現金流優先於利潤。", independence_key=source_id,
                           source_rev="rev-1", origin="essence")], [{"label": "SUPPORTED"}])


def _knowledge_library(tmp_path: Path) -> tuple[Library, KnowledgeRetriever]:
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws"))
    library = Library(WS, root=tmp_path / "k", knowledge=store, staging_root=tmp_path / "s")
    for source in store.list_sources(scope_id=WS):
        library.add(source)
    retriever = KnowledgeRetriever(store, aliases=SourceAliasStore(persist=False))
    retriever.withdrawn = library.withdrawn_ids
    return library, retriever


def _keys(retriever: KnowledgeRetriever, query: str) -> set[str]:
    return {i.object_id if i.type == "CONCEPT" else i.source_id
            for i in retriever.retrieve(request_text=query, workspace_id=WS)}


def test_preview_counts_what_is_affected_and_writes_nothing(tmp_path: Path):
    library, _retriever = _knowledge_library(tmp_path)
    _refined(library, "source.cash", "refined.cash")
    _claim(library, "source.cash", "現金流比利潤重要。")
    _claim(library, "source.lunch", "午餐在三樓。")
    before = library.file.read_bytes()
    impact = library.delete_impact("source.cash")
    assert library.file.read_bytes() == before
    assert (impact["refined"], impact["claims"], impact["concepts"]) == (1, 1, 1)
    assert impact["ids"] == ["source.cash"] and impact["already_deleted"] is False
    assert library.delete_impact("source.nope") is None


def test_delete_appends_one_withdrawn_row_and_hides_the_source(tmp_path: Path):
    library, _retriever = _knowledge_library(tmp_path)
    rows = len(_shelves(library))
    result = library.delete("source.cash")
    assert result["deleted"] == ["source.cash"]
    new = _shelves(library)[rows:]
    assert [(r["source_id"], r["by"], r["reason"], r.get("withdrawn")) for r in new] == [
        ("source.cash", "owner", "deleted", True)]
    assert library.page("source.cash") is None
    assert all(s["id"] != "source.cash" for g in library.tree()["groups"] for s in g["sources"])
    assert library.list_sources(q="現金流") == []
    assert "source.cash" not in library.region_index().primary


def test_delete_twice_is_a_no_op_and_another_workspace_is_refused(tmp_path: Path):
    library, _retriever = _knowledge_library(tmp_path)
    library.delete("source.cash")
    size = library.file.stat().st_size
    again = library.delete("source.cash")
    assert again == {"source_id": "source.cash", "already_deleted": True}
    assert library.file.stat().st_size == size
    other = Library(OTHER, root=tmp_path / "k", knowledge=library.knowledge, staging_root=tmp_path / "s")
    assert other.delete("source.lunch") is None
    assert library.page("source.lunch") is not None


def test_chat_retrieval_leaves_out_the_source_and_what_came_only_from_it(tmp_path: Path):
    library, retriever = _knowledge_library(tmp_path)
    assert _keys(retriever, "現金流是什麼") == {"source.cash", "concept.cash_flow"}
    library.delete("source.cash")
    assert _keys(retriever, "現金流是什麼") == set()
    assert _keys(retriever, "Kubernetes") == {"source.k8s"}  # other sources are untouched
    assert _keys(retriever, "蒼鷺田野調查應該從哪裡開始？") == {"concept.heron_field_research"}


def test_the_whole_document_goes_and_no_revision_or_copy_resurfaces(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1_bytes = make_pdf(PAGES)
    v1 = _drop(service, {"d/報告.pdf": v1_bytes})["d/報告.pdf"]
    dup = _drop(service, {"e/報告.pdf": v1_bytes})["e/報告.pdf"]
    v2 = _drop(service, {"d/報告.pdf": make_pdf(PAGES[:2] + ["The launch budget is 9100 dollars."])})["d/報告.pdf"]
    ids = {_sid(v1), _sid(dup), _sid(v2)}
    assert dup["same_bytes_as"] == _sid(v1) and v2["lineage"] == _sid(v1)
    impact = library.delete_impact(_sid(v2))
    assert set(impact["ids"]) == ids
    library.delete(_sid(v2))
    assert all(library.page(sid) is None for sid in ids)
    assert library.tree()["groups"][-1]["sources"] == []
    assert library.list_sources() == [] and library.list_sources(q="報告") == []
    # Importing the same bytes again later is a new act of the Owner: it shows.
    again = _drop(service, {"f/報告.pdf": v1_bytes})["f/報告.pdf"]
    assert [s["id"] for s in library.list_sources()] == [_sid(again)]


def test_evidence_on_a_deleted_source_needs_review_and_the_claim_stays(tmp_path: Path):
    library, service = _setup(tmp_path)
    item = _drop(service, {"d/r.pdf": make_pdf(PAGES)})["d/r.pdf"]
    sid = _sid(item)
    store = ClaimStore.for_library(library)
    store.propose("預算寫的是 7300 美元。",
                  [EvidenceRef(source_id=sid, quote="The launch budget is 7300 dollars.", independence_key=sid,
                               source_rev=library.page(sid)["content_hash"], origin="essence")],
                  [{"label": "SUPPORTED"}])
    assert store.list(scope="library")[0].support[0].source_check.state == "current"
    library.delete(sid)
    claims = store.list(scope="library")
    assert len(claims) == 1
    check = claims[0].support[0].source_check
    assert (check.state, check.reason) == ("needs_review", "source_missing")


def test_next_sync_removes_the_unmodified_export_and_keeps_a_modified_one(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    blobs["s-b"] = ("b.txt", b"bbb")
    _put(library, _source("s-a", "甲"), "Sai")
    _put(library, _source("s-b", "乙"), "Sai")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    (root / "01_Sai" / "a.txt").write_bytes(b"user")
    library.delete("s-a")
    library.delete("s-b")
    export.sync()
    assert _files(root) == {"01_Sai/a.txt": b"user"}


def _serve(monkeypatch, core):
    from sai.runtime import server as srv

    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def _call(url: str, body: dict | None = None) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"},
                                     method="GET" if body is None else "POST")
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_http_preview_confirm_and_refined_page(monkeypatch, tmp_path: Path):
    from sai.runtime.core import SaiCore

    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True)
    original = tmp_path / "a.txt"
    original.write_bytes(b"original bytes")
    digest = hashlib.sha256(original.read_bytes()).hexdigest()
    core.library.add(Source(id="source.ingest.r1", source_kind=SourceKind.ARTICLE, title="甲", uri=str(original)))
    _refined(core.library, "source.ingest.r1", "refined.r1")
    httpd, base = _serve(monkeypatch, core)
    try:
        url = f"{base}/v1/library/sources/source.ingest.r1/delete"
        rows = core.library.file.read_bytes()
        status, body = _call(url)
        assert status == 200 and (body["refined"], body["claims"], body["concepts"]) == (1, 0, 0)
        assert _call(f"{base}/v1/library/refined/refined.r1")[0] == 200
        assert _call(url, {})[0] == 400 and core.library.file.read_bytes() == rows
        status, body = _call(url, {"confirm": True})
        assert status == 200 and body["deleted"] == ["source.ingest.r1"]
        assert _call(url, {"confirm": True}) == (200, {"ok": True, "source_id": "source.ingest.r1",
                                                       "already_deleted": True})
        assert _call(f"{base}/v1/library/sources/source.ingest.r1")[0] == 404
        assert _call(f"{base}/v1/library/refined/refined.r1")[0] == 404
        assert _call(f"{base}/v1/library/sources/source.nope/delete", {"confirm": True})[0] == 404
        assert core.assembler.knowledge_retriever.withdrawn("workspace.local-default") == {"source.ingest.r1"}
    finally:
        httpd.shutdown()
    assert hashlib.sha256(original.read_bytes()).hexdigest() == digest

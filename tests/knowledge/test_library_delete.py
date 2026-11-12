"""The Owner deletes a source from the Library: its whole document is withdrawn, nothing else is removed."""

from __future__ import annotations

import hashlib
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from sai.knowledge.claims import ClaimStore, EvidenceRef
from sai.knowledge.library import Library
from sai.knowledge.models import Source, SourceKind
from sai.knowledge.source_alias import SourceAliasStore
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime import refine as refine_mod
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from tests.knowledge.test_archive_export import _files, _open, _put, _source
from tests.knowledge.test_library_reorg import FILES, FakeRouter, _ok, _placing, _reply
from tests.knowledge.test_library_reorg import _region as _reorg_region
from tests.knowledge.organise_path import organise
from tests.knowledge.test_source_revisions import PAGES, _drop, _region, _setup, _sid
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
    retriever.withdrawn = library.withdrawn_refs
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
    # Importing the same bytes again later is a new act of the Owner: a new document, not linked to the deleted one.
    again = _drop(service, {"f/報告.pdf": v1_bytes})["f/報告.pdf"]
    assert [s["id"] for s in library.list_sources()] == [_sid(again)]
    assert "same_bytes_as" not in again and again["independence_key"] == _sid(again)
    page = library.page(_sid(again))
    assert page["same_bytes_as"] is None and page["revisions"] == [] and page["same_content"] == []
    assert library.delete_impact(_sid(again))["ids"] == [_sid(again)]


def test_new_bytes_at_a_deleted_path_start_a_new_document(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/報告.pdf": make_pdf(PAGES)})["d/報告.pdf"]
    library.delete(_sid(v1))
    new = _drop(service, {"d/報告.pdf": make_pdf(PAGES[:2] + ["The launch budget is 9100 dollars."])})["d/報告.pdf"]
    assert not {"revision_of", "revision", "lineage", "same_bytes_as"} & set(new)
    assert new["independence_key"] == _sid(new)
    assert library.page(_sid(new))["revisions"] == []


def test_an_activated_source_without_a_shelf_row_is_really_deleted(tmp_path: Path):
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws"))
    library = Library(WS, root=tmp_path / "k", knowledge=store, staging_root=tmp_path / "s")  # no library.add
    retriever = KnowledgeRetriever(store, aliases=SourceAliasStore(persist=False))
    retriever.withdrawn = library.withdrawn_refs
    assert library.delete_impact("source.cash")["ids"] == ["source.cash"]
    result = library.delete("source.cash")
    assert result["deleted"] == ["source.cash"]
    assert [(r["source_id"], r.get("withdrawn")) for r in _shelves(library)] == [("source.cash", True)]
    assert library.page("source.cash") is None
    assert _keys(retriever, "現金流是什麼") == set()


CASH_LINKS = {"source.lunch": {"same_bytes_as": "source.cash"}, "source.k8s": {"lineage": "source.cash", "revision": 2}}


def _linked_library(tmp_path: Path, links: dict = CASH_LINKS,
                    shelved: tuple = ("source.cash",)) -> tuple[Library, KnowledgeRetriever]:
    """Sources linked by `links` metadata; only `shelved` get a shelf row.

    Default: source.lunch is a same-bytes copy of source.cash and source.k8s its next version."""
    import yaml

    root = build_workspace(tmp_path / "ws")
    path = root / WS / "bundle.eval.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    for source in data["sources"]:
        if source["id"] in links:
            source["metadata"] = {**(source.get("metadata") or {}), **links[source["id"]]}
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    store = WorkspaceKnowledgeStore(persist_dir=root)
    library = Library(WS, root=tmp_path / "k", knowledge=store, staging_root=tmp_path / "s")
    for sid in shelved:
        library.add(sid)
    retriever = KnowledgeRetriever(store, aliases=SourceAliasStore(persist=False))
    retriever.withdrawn = library.withdrawn_refs
    return library, retriever


@pytest.mark.parametrize("target", ["source.cash", "source.lunch", "source.k8s"])
def test_a_copy_or_version_without_a_shelf_row_goes_with_its_document(tmp_path: Path, target: str):
    library, retriever = _linked_library(tmp_path)
    linked = {"source.cash", "source.lunch", "source.k8s"}
    assert set(library.delete_impact(target)["ids"]) == linked
    assert set(library.delete(target)["deleted"]) == linked
    assert all(library.page(sid) is None for sid in linked)
    assert library.withdrawn_refs(WS) >= linked
    assert _keys(retriever, "Kubernetes") == set()


CHAIN = {"source.k8s": {"lineage": "source.react", "revision": 2}, "source.pg": {"lineage": "source.react", "revision": 3}}


@pytest.mark.parametrize("withdrawn", ["source.react", "source.k8s"])  # v1, whose id names the chain, and v2
def test_a_copy_of_a_withdrawn_version_is_its_own_document(tmp_path: Path, withdrawn: str):
    library, _retriever = _linked_library(tmp_path, {**CHAIN, "source.lunch": {"same_bytes_as": withdrawn}},
                                          ("source.react", "source.k8s", "source.pg"))
    library.withdraw(withdrawn, reason="reclassified_personal")
    rest = {"source.react", "source.k8s", "source.pg"} - {withdrawn}
    assert library.delete_impact("source.lunch")["ids"] == ["source.lunch"]
    assert all(set(library.delete_impact(sid)["ids"]) == rest for sid in rest)
    library.delete(min(rest))
    assert library.page("source.lunch") is not None


def test_a_copy_of_a_withdrawn_first_import_is_not_deleted_with_its_next_version(tmp_path: Path):
    library, service = _setup(tmp_path)
    data = make_pdf(PAGES)
    v1 = _drop(service, {"d/報告.pdf": data})["d/報告.pdf"]
    dup = _drop(service, {"e/報告.pdf": data})["e/報告.pdf"]
    v2 = _drop(service, {"d/報告.pdf": make_pdf(PAGES[:2] + ["The launch budget is 9100 dollars."])})["d/報告.pdf"]
    library.withdraw(_sid(v1), reason="reclassified_personal")
    assert {s["id"] for s in library.list_sources()} == {_sid(dup), _sid(v2)}
    assert library.document_root(_sid(dup)) == _sid(v1)  # the stored independence key stays a bare id
    assert library.delete(_sid(dup))["deleted"] == [_sid(dup)]
    assert library.page(_sid(v2)) is not None


@pytest.mark.parametrize("target", ["source.lunch", "source.k8s"])
def test_a_shelved_copy_of_an_unshelved_version_goes_with_it(tmp_path: Path, target: str):
    library, _retriever = _linked_library(tmp_path, {"source.k8s": CHAIN["source.k8s"],
                                                     "source.lunch": {"same_bytes_as": "source.k8s"}},
                                          ("source.react", "source.lunch"))
    linked = {"source.react", "source.k8s", "source.lunch"}
    assert set(library.delete_impact(target)["ids"]) == linked
    library.delete(target)
    assert all(library.page(sid) is None for sid in linked)


def test_a_withdrawn_first_copy_is_not_linked_from_its_copy(tmp_path: Path):
    library, service = _setup(tmp_path)
    data = make_pdf(PAGES)
    v1 = _drop(service, {"d/報告.pdf": data})["d/報告.pdf"]
    dup = _drop(service, {"e/報告.pdf": data})["e/報告.pdf"]
    assert library.page(_sid(dup))["same_bytes_as"] == _sid(v1)
    library.withdraw(_sid(v1), reason="reclassified_personal")
    assert library.page(_sid(dup))["same_bytes_as"] is None


def test_a_withdrawn_version_or_first_copy_leaves_the_document_index(tmp_path: Path):
    library, service = _setup(tmp_path)
    data = make_pdf(PAGES)
    v1 = _drop(service, {"d/報告.pdf": data})["d/報告.pdf"]
    dup = _drop(service, {"e/報告.pdf": data})["e/報告.pdf"]
    v2 = _drop(service, {"d/報告.pdf": make_pdf(PAGES[:2] + ["The launch budget is 9100 dollars."])})["d/報告.pdf"]
    library.withdraw(_sid(v1), reason="reclassified_personal")
    # The copy is no longer hidden behind its withdrawn first copy, and v2 lists no withdrawn version.
    assert {s["id"] for s in library.list_sources()} == {_sid(dup), _sid(v2)}
    assert library.page(_sid(v2))["revisions"] == []


def test_withdrawn_refs_reads_no_source_when_nothing_is_withdrawn(monkeypatch, tmp_path: Path):
    library, _retriever = _knowledge_library(tmp_path)
    calls: list[str] = []
    find = library._find_source
    monkeypatch.setattr(library, "_find_source", lambda sid: calls.append(sid) or find(sid))
    assert library.withdrawn_refs(WS) == set()
    assert calls == []
    library.delete("source.cash")
    calls.clear()
    assert "source.cash" in library.withdrawn_refs(WS)
    assert calls


def test_concurrent_deletes_append_once(tmp_path: Path):
    library, _retriever = _knowledge_library(tmp_path)
    rows = len(_shelves(library))
    start = threading.Barrier(4)

    def go():
        start.wait()
        library.delete("source.cash")

    threads = [threading.Thread(target=go) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert [r["source_id"] for r in _shelves(library)[rows:]] == ["source.cash"]


def _rekey(root: Path, keys: dict[str, str], refs: dict[str, list[str]]) -> Path:
    """Give sources a stored independence key, and concepts source_refs that are keys, not ids."""
    import yaml

    path = root / WS / "bundle.eval.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    for source in data["sources"]:
        if source["id"] in keys:
            source["metadata"] = {**(source.get("metadata") or {}), "independence_key": keys[source["id"]]}
    for concept in data["concepts"]:
        if concept["id"] in refs:
            concept["source_refs"] = refs[concept["id"]]
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return root


def _keyed_library(monkeypatch, tmp_path: Path, keys: dict[str, str], refs: dict[str, list[str]]):
    from sai.knowledge import loader, workspace_store

    # The loader refuses a ref that is not a source id of the bundle; objects stored before that check, or
    # read some other way, may still carry a document key. Load without the check to reach the retriever.
    monkeypatch.setattr(workspace_store, "load_knowledge_bundle",
                        lambda path, validate=True: loader.load_knowledge_bundle(path, validate=False))
    store = WorkspaceKnowledgeStore(persist_dir=_rekey(build_workspace(tmp_path / "ws"), keys, refs))
    library = Library(WS, root=tmp_path / "k", knowledge=store, staging_root=tmp_path / "s")
    retriever = KnowledgeRetriever(store, aliases=SourceAliasStore(persist=False))
    retriever.withdrawn = library.withdrawn_refs
    return library, retriever


def test_retrieval_resolves_an_independence_key_ref_of_a_deleted_source(monkeypatch, tmp_path: Path):
    library, retriever = _keyed_library(monkeypatch, tmp_path, {"source.cash": "doc.cash"}, {"concept.cash_flow": ["doc.cash"]})
    assert "concept.cash_flow" in _keys(retriever, "現金流是什麼")
    library.delete("source.cash")
    assert _keys(retriever, "現金流是什麼") == set()


def test_retrieval_keeps_a_folder_key_ref_while_a_visible_source_still_carries_it(monkeypatch, tmp_path: Path):
    folder = "collection:c1:notes"
    library, retriever = _keyed_library(monkeypatch, tmp_path, {"source.cash": folder, "source.lunch": folder},
                                        {"concept.cash_flow": [folder]})
    library.delete("source.cash")
    assert _keys(retriever, "現金流是什麼") == {"concept.cash_flow"}
    library.delete("source.lunch")
    assert _keys(retriever, "現金流是什麼") == set()


def test_a_claim_whose_every_evidence_source_is_deleted_has_no_region(tmp_path: Path):
    library, service = _setup(tmp_path)
    item = _drop(service, {"d/r.pdf": make_pdf(PAGES)})["d/r.pdf"]
    sid = _sid(item)
    region = _region(library, "財務")
    library.move_to_region(sid, region)
    store = ClaimStore.for_library(library)
    store.propose("預算寫的是 7300 美元。",
                  [EvidenceRef(source_id=sid, quote="The launch budget is 7300 dollars.", independence_key=sid,
                               source_rev=library.page(sid)["content_hash"], origin="essence")],
                  [{"label": "SUPPORTED"}])
    assert store.list(scope="library")[0].region_ids == [region]
    library.delete(sid)
    assert store.list(scope="library")[0].region_ids == []


def test_a_deleted_source_gets_no_organize_suggestion(tmp_path: Path):
    core, ids = _placing(FILES)
    a = ids["note.html"]
    region = _reorg_region(core, "財務").id
    reorg = core.library_reorg
    reorg.router = FakeRouter(_reply({"source_id": a, "region_id": region, "new_region": None, "reason": "r"}))
    assert [p["source_id"] for p in organise(reorg, _ok(reorg))["proposals"]] == [a]
    rows = reorg.catalogue([a])  # a job batch's rows taken before the delete
    core.library.delete(a)
    assert reorg.pending() == []
    size = reorg.file.stat().st_size
    result = reorg._write([{"source_id": a, "region_id": region}], rows, model="m", job_id="job_1")
    assert result["proposals"] == [] and result["counts"]["deleted"] == 1
    assert reorg.file.stat().st_size == size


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


def test_http_an_activated_source_leaves_every_reader(monkeypatch, tmp_path: Path):
    from sai.runtime.core import SaiCore

    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws"))
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, knowledge=store)
    httpd, base = _serve(monkeypatch, core)
    try:
        assert "source.cash" in {s["id"] for s in _call(f"{base}/v1/knowledge")[1]["sources"]}
        status, body = _call(f"{base}/v1/library/sources/source.cash/delete", {"confirm": True})
        assert status == 200 and body["deleted"] == ["source.cash"]
        assert "source.cash" not in {s["id"] for s in _call(f"{base}/v1/knowledge")[1]["sources"]}
        assert _call(f"{base}/v1/library/sources/source.cash/aliases", {"alias": "錢"})[0] == 404
        assert _call(f"{base}/v1/library/sources/source.lunch/aliases", {"alias": "午餐"})[0] == 200
        found = _call(f"{base}/v1/knowledge/search?q=" + urllib.parse.quote("現金流是什麼"))[1]
        assert "source.cash" not in json.dumps(found)
    finally:
        httpd.shutdown()


def test_http_a_delete_that_writes_nothing_is_an_error(monkeypatch, tmp_path: Path):
    from sai.runtime.core import SaiCore

    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True)
    core.library.add(Source(id="source.ingest.r2", source_kind=SourceKind.ARTICLE, title="乙"))
    monkeypatch.setattr(core.library, "delete", lambda sid: {"source_id": sid, "already_deleted": False,
                                                             "ids": [], "deleted": []})
    httpd, base = _serve(monkeypatch, core)
    try:
        status, body = _call(f"{base}/v1/library/sources/source.ingest.r2/delete", {"confirm": True})
        assert status == 500 and body["error"] == "nothing_deleted"
    finally:
        httpd.shutdown()


def test_a_growth_grant_on_a_deleted_staged_run_writes_nothing(tmp_path: Path):
    core, ids = _placing(FILES)
    a = ids["note.html"]
    run_id = a[len("source.ingest."):]
    jobs = core.library_jobs
    grant = {"id": "grant_x", "purpose": "library_activate_growth", "workspace_id": WS,
             "sources": [{"id": run_id, "content_hash": "h"}], "provider": "p", "egress_host": "",
             "max_calls": 1, "max_tokens": 1000, "expires_at": "2999-01-01T00:00:00+00:00", "revoked_at": None,
             "used_calls": 0, "used_runs": []}
    jobs._append(jobs.grants_file, grant)
    core.library.delete(a)
    size = jobs.grants_file.stat().st_size
    assert jobs.activate_growth_grant("grant_x", run_id, charge=True) == (None, "source_deleted")
    assert jobs.grants_file.stat().st_size == size

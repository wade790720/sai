"""Round-3 independent tester for LIB-IDEAL-002. Mock router only; tmp_path only."""

from __future__ import annotations

import hashlib
import io
import json
import threading
from pathlib import Path
from types import SimpleNamespace

from pypdf import PdfReader, PdfWriter

from sai.knowledge.ingestion import IngestionRequest, run_ingestion
from sai.knowledge.ingestion.collection import CollectionService
from sai.knowledge.library import Library
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.runtime import essence
from sai.runtime.epistemics import profile_for_source
from tests.knowledge.test_source_revisions import PAGES, WS, Router, _drop, _setup, _sid
from tests.test_runtime_chat_003b import make_pdf, scanned_pdf

A = make_pdf(PAGES)
B = make_pdf(PAGES[:2] + ["The launch budget is 9100 dollars."])
C = make_pdf(["Third content, rewritten again for testing."])
D = make_pdf(["Fourth, unrelated content for a copy path."])


def _ids(library, **kw):
    return [i["id"] for i in library.list_sources(**kw)]


def _shelf(library, sid):
    p = library.page(sid)
    return p["domain"], p["topic"]


# -- restore rules -----------------------------------------------------------------------------

def test_restore_of_a_restore_then_duplicate(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    v2 = _drop(service, {"d/r.pdf": B})["d/r.pdf"]
    v3 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    v4 = _drop(service, {"d/r.pdf": B})["d/r.pdf"]
    v5 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    dup = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    assert (v3["revision"], v3["restored_from"]) == (3, _sid(v1))
    assert (v4["revision"], v4["restored_from"], v4["revision_of"]) == (4, _sid(v2), _sid(v3))
    assert v5["revision"] == 5 and v5["restored_from"] in (_sid(v1), _sid(v3))
    assert "revision_of" not in dup and dup.get("same_bytes_as")
    keys = {x["independence_key"] for x in (v1, v2, v3, v4, v5, dup)}
    assert len(keys) == 1
    page = library.page(_sid(v5))
    assert [r["revision"] for r in page["revisions"]] == [1, 2, 3, 4, 5]
    assert page["revisions"][-1]["current"] and page["restored_from"] == v5["restored_from"]
    assert _ids(library, topic=_shelf(library, _sid(v5))[1]) == [_sid(v5)]


def test_revision_after_restore_has_no_restored_from(tmp_path: Path):
    _library, service = _setup(tmp_path)
    _drop(service, {"d/r.pdf": A})
    _drop(service, {"d/r.pdf": B})
    v3 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    v4 = _drop(service, {"d/r.pdf": C})["d/r.pdf"]
    assert (v4["revision"], v4["revision_of"]) == (4, _sid(v3)) and "restored_from" not in v4


def test_copy_of_restored_version_shares_root_and_key(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    v2 = _drop(service, {"d/r.pdf": B})["d/r.pdf"]
    v3 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    copy = _drop(service, {"e/x.pdf": A})["e/x.pdf"]
    assert copy["same_bytes_as"] == _sid(v1)
    assert copy["independence_key"] == v1["independence_key"]
    roots = {library.document_root(_sid(x)) for x in (v1, v2, v3, copy)}
    assert roots == {_sid(v1)}
    assert len(library.one_per_document([_sid(v2), _sid(copy), _sid(v3)])) == 1


def test_r3_edge_copy_of_restored_content_ranks_as_v1(tmp_path: Path):
    """Edge: [v2, copy-of-A] keeps v2 (stale B) although A is the latest content (v3)."""
    library, service = _setup(tmp_path)
    _drop(service, {"d/r.pdf": A})
    v2 = _drop(service, {"d/r.pdf": B})["d/r.pdf"]
    _drop(service, {"d/r.pdf": A})
    copy = _drop(service, {"e/x.pdf": A})["e/x.pdf"]
    assert library.one_per_document([_sid(v2), _sid(copy)]) == [_sid(v2)]  # documents the spec rule as written


# -- moves, re-import, shelves, counts ---------------------------------------------------------

def test_moves_then_reimport(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    home = _shelf(library, _sid(v1))
    library.reshelve(_sid(v1), domain="Zdom", topic="Ztop")
    v2 = _drop(service, {"d/r.pdf": B})["d/r.pdf"]
    assert v2["revision_of"] == _sid(v1)
    assert _ids(library) == [_sid(v2)]
    library.reshelve(_sid(v2), domain="Ydom", topic="Ytop")
    v3 = _drop(service, {"d/r.pdf": C})["d/r.pdf"]
    assert _ids(library) == [_sid(v3)]
    tree = library.tree()["domains"]
    total = sum(d["count"] for d in tree)
    assert total == 1, tree
    assert _shelf(library, _sid(v3)) == home  # documented: no shelf inheritance


def test_copy_counts_once_per_domain(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"x/a.pdf": A})["x/a.pdf"]
    dom, _top = _shelf(library, _sid(v1))
    c1 = _drop(service, {"y/b.pdf": A})["y/b.pdf"]
    c2 = _drop(service, {"z/c.pdf": A})["z/c.pdf"]
    library.reshelve(_sid(c1), domain=dom, topic="other topic")
    library.reshelve(_sid(c2), domain="Second", topic="T")
    counts = {d["domain"]: d["count"] for d in library.tree()["domains"]}
    assert counts[dom] == 1 and counts["Second"] == 1
    topics = {t["topic"]: t["count"] for d in library.tree()["domains"] if d["domain"] == dom for t in d["topics"]}
    assert topics["other topic"] == 1


def test_r3_edge_same_shelf_copy_of_superseded_first_vanishes(tmp_path: Path):
    """Edge: a copy kept on the shelf of a superseded first copy has no entry there once the latest moved."""
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    shelf = _shelf(library, _sid(v1))
    copy = _drop(service, {"d/r2.pdf": A})["d/r2.pdf"]
    assert _shelf(library, _sid(copy)) == shelf
    v2 = _drop(service, {"d/r.pdf": B})["d/r.pdf"]
    library.reshelve(_sid(v2), domain="Moved", topic="Away")
    on_shelf = _ids(library, domain=shelf[0], topic=shelf[1])
    found = _ids(library, q="r2.pdf")
    print("SHELF", on_shelf, "SEARCH", found)
    assert _sid(copy) in found  # still reachable by search
    assert on_shelf == []  # documents current behaviour


# -- search / same content --------------------------------------------------------------------

def test_hidden_copy_search_by_path_not_text(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"x/a.pdf": A})["x/a.pdf"]
    copy = _drop(service, {"x/qq-unique-name.pdf": A})["x/qq-unique-name.pdf"]
    assert _sid(copy) not in _ids(library)
    assert _sid(copy) in _ids(library, q="QQ-UNIQUE")
    assert _ids(library, q="7300") == [_sid(v1)]
    same = library.page(_sid(v1))["same_content"]
    assert [s["id"] for s in same] == [_sid(copy)] and "qq-unique-name.pdf" in same[0]["path"]


def test_identity_lower_not_casefold_and_three_variants(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    got = _drop(service, {"d/R.pdf": B, "d/r.pdf": C, "D/r.pdf": D})
    revs = sorted(x["revision"] for x in got.values())
    assert revs == [2, 3, 4], got
    chain = [r["revision"] for r in library.page(_sid(v1))["revisions"]]
    assert chain == [1, 2, 3, 4]
    # Path order: "D/r.pdf" < "d/R.pdf" < "d/r.pdf"
    assert [got[p]["revision"] for p in ("D/r.pdf", "d/R.pdf", "d/r.pdf")] == [2, 3, 4]
    s1 = _drop(service, {"k/ǅ.pdf": A})  # Dz digraph: lower() maps titlecase
    s2 = _drop(service, {"k/ß.pdf": B})["k/ß.pdf"]
    s3 = _drop(service, {"k/ss.pdf": C})["k/ss.pdf"]
    assert "revision_of" not in s2 and "revision_of" not in s3


def test_two_workspaces_chains_are_separate(tmp_path: Path):
    library, service = _setup(tmp_path)
    lib2 = Library("workspace.two", root=tmp_path / "k", staging_root=tmp_path / "s")
    service.library = None

    def drop(ws, data):
        cid = service.create(ws, "c")["id"]
        service.add_file(cid, ws, "d/r.pdf", lambda sink: (sink(data), len(data))[1])
        return service.inventory(cid, ws)["items"][0]

    a1 = drop(WS, A)
    b1 = drop("workspace.two", B)
    b2 = drop("workspace.two", A)
    a2 = drop(WS, B)
    assert "revision_of" not in b1 and b2["revision_of"] == _sid(b1) and "restored_from" not in b2
    assert a2["revision_of"] == _sid(a1) and "restored_from" not in a2
    assert b2["independence_key"] != a1["independence_key"]


# -- PDF pages ---------------------------------------------------------------------------------

def _ingest(tmp_path, data, rid):
    src = tmp_path / f"{rid}.pdf"
    src.write_bytes(data)
    dest = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)
    run = run_ingestion(IngestionRequest(source_path=str(src), requested_destination_scope=dest, run_id=rid),
                        staging_root=tmp_path / "s")
    rows = [json.loads(x) for x in Path(run.artifact_dir, "segments.jsonl").read_text(encoding="utf-8").splitlines()]
    return run, rows


def test_pdf_first_last_blank_and_twelve_pages(tmp_path: Path):
    pages = [""] + [f"Body page number {n} unique{n}." for n in range(2, 12)] + [""]
    run, rows = _ingest(tmp_path, make_pdf(pages), "p12")
    got = {r["text"].split("unique")[1].rstrip("."): r["page"] for r in rows}
    assert got == {str(n): n for n in range(2, 12)}, (got, run.warnings)


def test_pdf_image_page_in_middle(tmp_path: Path):
    w = PdfWriter()
    for blob in (make_pdf(["Text page one about apples."]), scanned_pdf(), make_pdf(["Text page three about pears."])):
        w.add_page(PdfReader(io.BytesIO(blob)).pages[0])
    buf = io.BytesIO()
    w.write(buf)
    run, rows = _ingest(tmp_path, buf.getvalue(), "img")
    assert {r["text"].split()[-1]: r["page"] for r in rows} == {"apples.": 1, "pears.": 3}, run.warnings


def test_scanned_pdf_reason(tmp_path: Path):
    _library, service = _setup(tmp_path)
    item = _drop(service, {"d/scan.pdf": scanned_pdf()})["d/scan.pdf"]
    assert item["status"] != "staged" and item["reason"] == "pdf_no_text_layer"


def test_quote_locator_after_restore(tmp_path: Path):
    library, service = _setup(tmp_path)
    data = make_pdf(["Alpha first page.", "", "Gamma third page quote here."])
    v1 = _drop(service, {"d/r.pdf": data})["d/r.pdf"]
    _drop(service, {"d/r.pdf": B})
    v3 = _drop(service, {"d/r.pdf": data})["d/r.pdf"]
    assert v3["restored_from"] == _sid(v1)
    quote = "Gamma third page quote here"
    reply = {"logic": [{"text": "Gamma.", "source_ids": [_sid(v3)], "kind": "stated",
                        "support": [{"source_id": _sid(v3), "quote": quote}]}], "stances": []}
    core = SimpleNamespace(library=library, router=Router(reply), workspace_id=WS, knowledge=None)
    check = essence.respond(core, {"source_ids": [_sid(v1), _sid(v3)]})["evidence"][0]["checks"][0]
    assert check["ok"] and (check["source_id"], check["segment_id"], check["page"]) == (_sid(v3), "segment.0002", 3)
    assert library.locate(_sid(v1), quote) == {"segment_id": "segment.0002", "page": 3}


# -- append-only, concurrency, witnesses -------------------------------------------------------

def _digest(folder: Path) -> dict[str, str]:
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def test_append_only_history(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    run_dir = tmp_path / "s" / v1["run_id"]
    before_run = _digest(run_dir)
    states = {p.name: p.read_bytes() for p in (tmp_path / "c" / "state").glob("*.json")}
    shelves_before = library.file.read_bytes()
    for data in (B, A, C, C):
        _drop(service, {"d/r.pdf": data})
    library.reshelve(_sid(v1), domain="X", topic="Y")
    assert _digest(run_dir) == before_run
    for name, raw in states.items():
        assert (tmp_path / "c" / "state" / name).read_bytes() == raw
    assert library.file.read_bytes().startswith(shelves_before)  # shelves log only grows


def test_concurrent_imports_one_service(tmp_path: Path):
    library, service = _setup(tmp_path)
    _drop(service, {"d/r.pdf": A})
    cids = []
    for data in (B, C, D):
        cid = service.create(WS, "c")["id"]
        service.add_file(cid, WS, "d/r.pdf", lambda sink, data=data: (sink(data), len(data))[1])
        cids.append(cid)
    out: list = []
    threads = [threading.Thread(target=lambda c=c: out.append(service.inventory(c, WS)["items"][0])) for c in cids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(x["revision"] for x in out) == [2, 3, 4]


def test_r3_edge_two_services_race(tmp_path: Path):
    """Two CollectionService objects on one root (two processes) inventorying at once."""
    library, service = _setup(tmp_path)
    other = CollectionService(root=tmp_path / "c", staging_root=tmp_path / "s")
    other.library = library
    _drop(service, {"d/r.pdf": A})
    c1 = service.create(WS, "c")["id"]
    service.add_file(c1, WS, "d/r.pdf", lambda sink: (sink(B), len(B))[1])
    c2 = other.create(WS, "c")["id"]
    other.add_file(c2, WS, "d/r.pdf", lambda sink: (sink(C), len(C))[1])
    barrier = threading.Barrier(2)
    orig = CollectionService._prior_copies

    def slow(self, *a):
        res = orig(self, *a)
        barrier.wait(timeout=5)
        return res

    CollectionService._prior_copies = slow
    out = []
    try:
        ts = [threading.Thread(target=lambda s=s, c=c: out.append(s.inventory(c, WS)["items"][0]))
              for s, c in ((service, c1), (other, c2))]
        [t.start() for t in ts]
        [t.join() for t in ts]
    finally:
        CollectionService._prior_copies = orig
    print("RACE revisions", sorted(x["revision"] for x in out))
    chain = library.page(_sid(out[0]))["revisions"]
    print("RACE chain", [(r["revision"], r["current"]) for r in chain], "listed", _ids(library))
    assert len(_ids(library)) == 1  # still one entry


def test_witness_keys_in_essence_and_chat_catalog(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    v2 = _drop(service, {"d/r.pdf": B})["d/r.pdf"]
    m1 = library._find_source(_sid(v1)).metadata
    m2 = library._find_source(_sid(v2)).metadata
    assert m1["independence_key"] == m2["independence_key"]  # feeds domain formation (server.py source_ref)
    p1 = profile_for_source(metadata=m1, source_kind="DOCUMENT", source_id=_sid(v1))
    p2 = profile_for_source(metadata=m2, source_kind="DOCUMENT", source_id=_sid(v2))
    print("CHAT independence keys", p1.independence_key, p2.independence_key)


def test_r3_edge_new_bytes_at_a_copy_path(tmp_path: Path):
    """Edge: a path whose first import was a same-bytes copy gets no identity; new bytes there start a new chain."""
    library, service = _setup(tmp_path)
    _drop(service, {"d/r.pdf": A})
    copy = _drop(service, {"e/x.pdf": A})["e/x.pdf"]
    later = _drop(service, {"e/x.pdf": C})["e/x.pdf"]
    print("COPY PATH REIMPORT", {k: later.get(k) for k in ("revision_of", "revision", "lineage", "independence_key")},
          "copy key", copy["independence_key"])
    assert "revision_of" not in later


def test_r3_defect_first_copy_after_restore_is_order_dependent(tmp_path: Path, monkeypatch):
    """Repro of the flaky retest: v1 and its restore v3 tie on inventoried_at (seconds); the
    first copy then depends on the random collection id order of state files."""
    from sai.knowledge.ingestion import collection as col
    monkeypatch.setattr(col, "_now", lambda: "2026-10-29T12:00:00+08:00")
    hits = set()
    for n in range(12):
        library, service = _setup(tmp_path / str(n))
        v1 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
        _drop(service, {"d/r.pdf": B})
        v3 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
        other = _drop(service, {"e/copy.pdf": A})["e/copy.pdf"]
        hits.add("v1" if other["same_bytes_as"] == _sid(v1) else "v3" if other["same_bytes_as"] == _sid(v3) else "?")
        assert library.document_root(_sid(other)) == _sid(v1)  # root stays right either way
    assert hits == {"v1"}, hits

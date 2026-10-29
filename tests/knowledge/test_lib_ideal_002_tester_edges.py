"""Independent tester edge cases for LIB-IDEAL-002."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

from sai.knowledge.ingestion import IngestionRequest, run_ingestion
from sai.knowledge.library import Library
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.runtime import essence
from tests.knowledge.test_source_revisions import PAGES, WS, Router, _drop, _setup, _sid
from tests.test_runtime_chat_003b import make_pdf

WS2 = "workspace.other"
A = make_pdf(PAGES)
B = make_pdf(PAGES[:2] + ["The launch budget is 9100 dollars."])
C = make_pdf(["Third content, rewritten again for testing."])


def test_older_version_bytes_are_a_restore(tmp_path: Path):
    # Changed by the coordinator's decision (round 2): the bytes of an older version at the
    # same path are a restore, the next version, not a duplicate.
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    v2 = _drop(service, {"d/r.pdf": B})["d/r.pdf"]
    back = _drop(service, {"d/r.pdf": A})["d/r.pdf"]  # new bytes equal version 1
    assert "same_bytes_as" not in back
    assert (back["revision_of"], back["revision"], back["restored_from"]) == (_sid(v2), 3, _sid(v1))
    assert back["independence_key"] == v1["independence_key"]
    v4 = _drop(service, {"d/r.pdf": C})["d/r.pdf"]
    assert (v4["revision_of"], v4["revision"]) == (_sid(back), 4)
    chain = [r["id"] for r in library.page(_sid(v1))["revisions"]]
    assert chain == [_sid(v1), _sid(v2), _sid(back), _sid(v4)]
    # Bytes equal to the current latest version stay an exact duplicate.
    dup = _drop(service, {"d/r.pdf": C})["d/r.pdf"]
    assert dup["same_bytes_as"] == _sid(v4) and "revision_of" not in dup


def test_two_workspaces_do_not_link(tmp_path: Path):
    library, service = _setup(tmp_path)
    lib2 = Library(WS2, root=tmp_path / "k", staging_root=tmp_path / "s")
    v1 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    cid = service.create(WS2, "c")["id"]
    service.add_file(cid, WS2, "d/r.pdf", lambda sink: (sink(B), len(B))[1])
    other = {i["original_path"]: i for i in service.inventory(cid, WS2)["items"]}["d/r.pdf"]
    assert "revision_of" not in other and other["independence_key"] != v1["independence_key"]
    cid = service.create(WS2, "c2")["id"]
    service.add_file(cid, WS2, "d/r.pdf", lambda sink: (sink(A), len(A))[1])
    same = {i["original_path"]: i for i in service.inventory(cid, WS2)["items"]}["d/r.pdf"]
    assert "same_bytes_as" not in same or same["same_bytes_as"] != _sid(v1)
    assert library.page(_sid(v1))["revisions"] == []
    assert library.page(_sid(other)) is None  # WS2 source not visible in WS
    assert lib2.page(_sid(v1)) is None


def test_backslash_path_is_same_identity(tmp_path: Path):
    _library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    v2 = _drop(service, {"d\\r.pdf": B})["d/r.pdf"]
    assert v2["revision_of"] == _sid(v1)


def test_case_difference_is_the_same_source(tmp_path: Path):
    # Changed after the tester's FAIL: identity paths compare case-insensitively (the Owner is on Windows).
    _library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/Report.pdf": A})["d/Report.pdf"]
    v2 = _drop(service, {"d/report.pdf": B})["d/report.pdf"]
    assert v2["revision_of"] == _sid(v1)
    assert v2["independence_key"] == v1["independence_key"]
    assert v2["original_path"] == "d/report.pdf"  # the spelling shown stays as uploaded


def test_blank_middle_page_keeps_page_numbers(tmp_path: Path):
    src = tmp_path / "blank.pdf"
    src.write_bytes(make_pdf(["First page has text about apples.", "", "Third page has text about pears."]))
    dest = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)
    run = run_ingestion(IngestionRequest(source_path=str(src), requested_destination_scope=dest, run_id="b1"),
                        staging_root=tmp_path / "s")
    rows = [json.loads(x) for x in Path(run.artifact_dir, "segments.jsonl").read_text(encoding="utf-8").splitlines()]
    print("WARNINGS", run.warnings, "PAGES", [(r["text"][:20], r["page"]) for r in rows])
    assert [r["page"] for r in rows if "pears" in r["text"]] == [3]


def test_quote_spanning_two_pages_has_no_false_locator(tmp_path: Path):
    library, service = _setup(tmp_path)
    item = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    sid = _sid(item)
    quote = "Revenue grew in every region.\n\nPage two covers staffing"
    assert library.locate(sid, quote) is None
    reply = {"logic": [{"text": "Revenue and staffing.", "source_ids": [sid], "kind": "stated",
                        "support": [{"source_id": sid, "quote": quote}]}], "stances": []}
    core = SimpleNamespace(library=library, router=Router(reply), workspace_id=WS, knowledge=None)
    result = essence.respond(core, {"source_ids": [sid]})
    check = result["evidence"][0]["checks"][0]
    print("SPAN CHECK", check)
    assert "page" not in check or check["page"] is None


def test_missing_middle_version_is_skipped(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    v2 = _drop(service, {"d/r.pdf": B})["d/r.pdf"]
    v3 = _drop(service, {"d/r.pdf": C})["d/r.pdf"]
    shutil.rmtree(tmp_path / "s" / v2["run_id"])
    library._cache.clear()
    chain = [r["revision"] for r in library.page(_sid(v3))["revisions"]]
    assert chain == [1, 3]
    assert library.locate(_sid(v1), "The launch budget is 7300 dollars")["page"] == 3

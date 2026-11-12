"""LIB-IDEAL-002: source revision chain and PDF page locators. Mock router only."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from sai.knowledge.ingestion import IngestionRequest, run_ingestion
from sai.knowledge.ingestion.collection import CollectionService
from sai.knowledge.library import Library
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.runtime import essence
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.domain_placement import DomainPlacementStore
from tests.test_runtime_chat_003b import make_pdf, scanned_pdf

WS = "workspace.local-default"
PAGES = ["Quarterly report. Revenue grew in every region.",
         "Page two covers staffing and hiring plans.",
         "The launch budget is 7300 dollars."]


class Router:
    def __init__(self, payload) -> None:
        self.text = json.dumps(payload, ensure_ascii=False)

    def generate_request(self, request, **_kw):
        return SimpleNamespace(status="ok", text=self.text)


def _setup(tmp_path):
    library = Library(WS, root=tmp_path / "k", staging_root=tmp_path / "s",
                      domains=DomainCandidateStore(persist=False), placements=DomainPlacementStore(persist=False))
    service = CollectionService(root=tmp_path / "c", staging_root=tmp_path / "s")
    service.library = library
    return library, service


def _drop(service, files):
    cid = service.create(WS, "c")["id"]
    for path, data in files.items():
        service.add_file(cid, WS, path, lambda sink, data=data: (sink(data), len(data))[1])
    # Keyed by the uploaded path: a shared top folder is stripped from item["path"].
    return {i["original_path"]: i for i in service.inventory(cid, WS)["items"]}


def _sid(item):
    return f"source.ingest.{item['run_id']}"


def _region(library, label):
    """A region the Owner can move a source to."""
    observation = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref=f"obs-{label}",
                                    explicit_user_named=True)
    return library.domains.form_or_reinforce(workspace_id=WS, label=label, observation=observation).id


def _count(library, region_id=None):
    """The document count of one region group (None: the 未歸屬 group)."""
    return next(g["count"] for g in library.tree()["groups"] if g["region_id"] == region_id)


def test_pdf_segments_carry_their_page(tmp_path: Path):
    src = tmp_path / "report.pdf"
    src.write_bytes(make_pdf(PAGES))
    dest = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)
    run = run_ingestion(IngestionRequest(source_path=str(src), requested_destination_scope=dest, run_id="p1"),
                        staging_root=tmp_path / "s")
    rows = [json.loads(line) for line in Path(run.artifact_dir, "segments.jsonl").read_text(encoding="utf-8").splitlines()]
    pages = {row["page"] for row in rows if "staffing" in row["text"]}
    assert pages == {2}
    assert all(isinstance(row["page"], int) for row in rows)
    # Non-PDF sources have no page.
    txt = tmp_path / "a.txt"
    txt.write_text("one\n\ntwo\n", encoding="utf-8")
    run = run_ingestion(IngestionRequest(source_path=str(txt), requested_destination_scope=dest, run_id="t1"),
                        staging_root=tmp_path / "s")
    rows = [json.loads(line) for line in Path(run.artifact_dir, "segments.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [row["page"] for row in rows] == [None, None]


def test_revision_versus_exact_duplicate(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1_bytes = make_pdf(PAGES)
    v1 = _drop(service, {"課程/報告.pdf": v1_bytes})["課程/報告.pdf"]
    v1_text = Path(tmp_path / "s" / v1["run_id"] / "normalized.txt").read_text(encoding="utf-8")

    # Same bytes again: an exact duplicate, one witness, not a revision.
    dup = _drop(service, {"課程/報告.pdf": v1_bytes})["課程/報告.pdf"]
    assert dup["same_bytes_as"] == _sid(v1) and "revision_of" not in dup
    assert dup["independence_key"] == v1["independence_key"]

    # Same path, new bytes: revision 2 of the same source.
    v2 = _drop(service, {"課程/報告.pdf": make_pdf(PAGES[:2] + ["The launch budget is 9100 dollars."])})["課程/報告.pdf"]
    assert v2["status"] == "STAGED" and "same_bytes_as" not in v2
    assert (v2["revision_of"], v2["revision"], v2["lineage"]) == (_sid(v1), 2, _sid(v1))
    assert v2["independence_key"] == v1["independence_key"]  # a revision is not a second witness

    v3 = _drop(service, {"課程/報告.pdf": make_pdf(["Rewritten from scratch, completely new."])})["課程/報告.pdf"]
    assert (v3["revision_of"], v3["revision"], v3["lineage"]) == (_sid(v2), 3, _sid(v1))

    # A different path is a different source.
    other = _drop(service, {"其他/報告.pdf": make_pdf(["Another report entirely, unrelated."])})["其他/報告.pdf"]
    assert "revision_of" not in other

    # History is append-only: v1 keeps its own id, text and page.
    assert Path(tmp_path / "s" / v1["run_id"] / "normalized.txt").read_text(encoding="utf-8") == v1_text
    page1, page2 = library.page(_sid(v1)), library.page(_sid(v2))
    assert page1 is not None and "7300" in page1["summary"] and "9100" in page2["summary"]
    chain = [(row["id"], row["revision"]) for row in page1["revisions"]]
    assert chain == [(_sid(v1), 1), (_sid(v2), 2), (_sid(v3), 3)]
    assert [row["current"] for row in page2["revisions"]] == [False, True, False]
    assert library.page(_sid(other))["revisions"] == []
    # An old quote still resolves to the version and page it came from.
    assert library.locate(_sid(v1), "The launch budget is 7300 dollars") == {"segment_id": "segment.0003", "page": 3}
    assert library.locate(_sid(v2), "The launch budget is 7300 dollars") is None


def test_essence_quote_keeps_segment_and_page(tmp_path: Path):
    library, service = _setup(tmp_path)
    item = _drop(service, {"d/r.pdf": make_pdf(PAGES)})["d/r.pdf"]
    sid = _sid(item)
    reply = {"logic": [{"text": "Staffing and hiring plans are covered.", "source_ids": [sid], "kind": "stated",
                        "support": [{"source_id": sid, "quote": "Page two covers staffing and hiring plans"}]}],
             "stances": []}
    core = SimpleNamespace(library=library, router=Router(reply), workspace_id=WS, knowledge=None)
    result = essence.respond(core, {"source_ids": [sid]})
    check = result["evidence"][0]["checks"][0]
    assert check["ok"] and (check["segment_id"], check["page"]) == ("segment.0002", 2)
    # The saved row keeps the locator.
    saved = essence.saved(core, {"source_ids": [sid]})
    assert saved["evidence"][0]["checks"][0]["page"] == 2


def test_one_document_is_one_entry_and_one_input(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"課程/報告.pdf": make_pdf(PAGES), "課程/別的.pdf": make_pdf(["Another file here, unrelated."])})
    first, other = v1["課程/報告.pdf"], v1["課程/別的.pdf"]
    v2 = _drop(service, {"課程/報告.pdf": make_pdf(PAGES[:2] + ["The launch budget is 9100 dollars."])})["課程/報告.pdf"]
    copy = _drop(service, {"課程/別的.pdf": make_pdf(["Another file here, unrelated."])})["課程/別的.pdf"]
    assert copy["same_bytes_as"] == _sid(other)
    region = _region(library, "課程")
    for item in (v2, other):
        library.move_to_region(_sid(item), region)
    listed = essence.region_members(library, region)
    # The latest version and the first copy only: two documents, two entries.
    assert sorted(listed) == sorted([_sid(v2), _sid(other)])
    assert _count(library, region) == 2
    # Older versions and copies stay reachable by id.
    assert library.page(_sid(first)) is not None and library.page(_sid(copy)) is not None
    # A region essence reads each document once; explicit ids collapse the same way.
    seen = []

    class Spy(Router):
        def generate_request(self, request, **kw):
            seen.append(request.prompt)
            return super().generate_request(request, **kw)

    core = SimpleNamespace(library=library, router=Spy({"logic": [], "stances": []}), workspace_id=WS, knowledge=None)
    essence.respond(core, {"region_id": region})
    assert "9100" in seen[0] and "7300" not in seen[0]
    assert library.one_per_document([_sid(first), _sid(v2), _sid(other), _sid(copy)]) == [_sid(v2), _sid(other)]
    assert library.one_per_document([_sid(first)]) == [_sid(first)]  # an old version alone still opens


def test_a_hidden_copy_is_found_and_listed_on_the_first_page(tmp_path: Path):
    library, service = _setup(tmp_path)
    same = make_pdf(["One and the same document text."])
    first = _drop(service, {"x/a.pdf": same})["x/a.pdf"]
    copy = _drop(service, {"x/zebra-final.pdf": same})["x/zebra-final.pdf"]
    assert [i["id"] for i in library.list_sources()] == [_sid(first)]  # one entry
    assert [i["id"] for i in library.list_sources(q="zebra-final")] == [_sid(copy)]  # by its own name
    assert [i["id"] for i in library.list_sources(q="same document")] == [_sid(first)]  # text: once
    assert [row["id"] for row in library.page(_sid(first))["same_content"]] == [_sid(copy)]
    assert library.page(_sid(first))["same_content"][0]["path"] == "zebra-final.pdf"


def test_case_variants_in_one_drop_take_the_next_numbers(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/report.pdf": make_pdf(PAGES)})["d/report.pdf"]
    both = _drop(service, {"d/report.pdf": make_pdf(["Lower text."]), "d/Report.pdf": make_pdf(["Upper text."])})
    # Path order: "d/Report.pdf" sorts before "d/report.pdf".
    assert (both["d/Report.pdf"]["revision"], both["d/report.pdf"]["revision"]) == (2, 3)
    assert both["d/report.pdf"]["revision_of"] == _sid(both["d/Report.pdf"])
    assert [r["revision"] for r in library.page(_sid(v1))["revisions"]] == [1, 2, 3]


def test_lineage_index_is_cached_and_refreshed_by_a_new_import(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/r.pdf": make_pdf(PAGES)})["d/r.pdf"]
    library.page(_sid(v1))
    built = library._lineage_index()
    library.page(_sid(v1))
    assert library._lineage_index() is built  # no rebuild between page views
    v2 = _drop(service, {"d/r.pdf": make_pdf(["New content for version two."])})["d/r.pdf"]
    assert library._lineage_index() is not built
    assert [row["id"] for row in library.page(_sid(v1))["revisions"]] == [_sid(v1), _sid(v2)]


def test_scanned_pdf_is_reported_not_staged(tmp_path: Path):
    _library, service = _setup(tmp_path)
    item = _drop(service, {"d/scan.pdf": scanned_pdf()})["d/scan.pdf"]
    assert (item["status"], item["reason"]) == ("UNREADABLE", "pdf_no_text_layer")
    assert "run_id" not in item


def test_an_owner_move_applies_to_the_document_across_revisions(tmp_path: Path):
    library, service = _setup(tmp_path)
    first, second = _region(library, "First"), _region(library, "Second")
    v1 = _sid(_drop(service, {"d/報告.pdf": make_pdf(PAGES)})["d/報告.pdf"])
    library.move_to_region(v1, first)

    # A new revision keeps the Owner placement of the document.
    v2 = _sid(_drop(service, {"d/報告.pdf": make_pdf(PAGES[:2] + ["The launch budget is 9100 dollars."])})["d/報告.pdf"])
    assert library.page(v2)["primary_region"]["id"] == first
    assert (_count(library, first), _count(library, None)) == (1, 0)

    # A move on the old revision id writes on the latest revision and replaces the old Owner placement.
    moved = library.move_to_region(v1, second)
    assert moved["source_id"] == v2 and moved["detached"] is not None
    assert library.page(v2)["primary_region"]["id"] == second
    assert (_count(library, first), _count(library, second)) == (0, 1)

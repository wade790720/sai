"""Independent re-test of LIB-IDEAL-002 (round 2). Mock router only."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from sai.knowledge.ingestion import IngestionRequest, run_ingestion
from sai.knowledge.ingestion import intake
from sai.knowledge.ingestion.intake import LoadedSource
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.runtime import essence
from tests.knowledge.test_source_revisions import PAGES, WS, Router, _drop, _setup, _sid
from tests.test_runtime_chat_003b import make_pdf

DEST = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)


def _ingest(tmp_path: Path, data: bytes, run_id: str):
    src = tmp_path / f"{run_id}.pdf"
    src.write_bytes(data)
    run = run_ingestion(IngestionRequest(source_path=str(src), requested_destination_scope=DEST, run_id=run_id),
                        staging_root=tmp_path / "s")
    rows = [json.loads(x) for x in Path(run.artifact_dir, "segments.jsonl").read_text(encoding="utf-8").splitlines()]
    text = Path(run.artifact_dir, "normalized.txt").read_text(encoding="utf-8")
    return run, rows, text


def _old_load_pdf(path):
    """cce4d63's _load_pdf: the reader's text as is, no page map."""
    from sai.attachments.extract import extract_pdf
    import hashlib

    snap = extract_pdf(path, hashlib.sha256(Path(path).read_bytes()).hexdigest())
    return LoadedSource(snap.text, warnings=[])


# -- (a) blank pages --------------------------------------------------------------------------

@pytest.mark.parametrize("pages,expect", [
    (["First page has text about apples.", "", "Third page has text about pears."], {"apples": 1, "pears": 3}),
    (["", "Second page has text about apples.", "Third page has text about pears."], {"apples": 2, "pears": 3}),
    (["First page has text about apples.", "", "", "Fourth page has text about pears."], {"apples": 1, "pears": 4}),
    (["First page has text about apples.", "   ", "Third page has text about pears.", ""], {"apples": 1, "pears": 3}),
    (["Apples one.\n\nApples two para.", "", "Pears one.\n\nPears two para."],
     {"Apples one": 1, "Apples two": 1, "Pears one": 3, "Pears two": 3}),
])
def test_a_blank_pages_keep_page_numbers(tmp_path: Path, pages, expect):
    run, rows, _text = _ingest(tmp_path, make_pdf(pages), "a1")
    got = {word: [r["page"] for r in rows if word in r["text"]] for word in expect}
    assert got == {word: [n] for word, n in expect.items()}, (got, run.warnings)
    assert "PDF page numbers are not available for this source" not in run.warnings


# -- criterion 3: re-chunking does not move ids or offsets vs cce4d63 ------------------------

@pytest.mark.parametrize("pages", [
    PAGES,
    ["Apples one.\n\nApples two para.", "", "Pears one.\n\nPears two para."],
    ["", "Lead blank page.", "", "", "Tail text here.", ""],
])
def test_segments_match_cce4d63(tmp_path: Path, monkeypatch, pages):
    data = make_pdf(pages)
    _run, new_rows, new_text = _ingest(tmp_path, data, "new")
    monkeypatch.setattr(intake, "_load_pdf", _old_load_pdf)
    _run, old_rows, old_text = _ingest(tmp_path, data, "old")
    assert new_text == old_text
    strip = lambda rows: [(r["id"], r["char_start"], r["char_end"], r["content_hash"], r["text"]) for r in rows]
    assert strip(new_rows) == strip(old_rows)


def test_reimport_keeps_locator(tmp_path: Path):
    library, service = _setup(tmp_path)
    data = make_pdf(["Apples one.", "", "Pears one is here."])
    v1 = _drop(service, {"d/r.pdf": data})["d/r.pdf"]
    before = library.locate(_sid(v1), "Pears one is here")
    _drop(service, {"d/r.pdf": data})  # exact duplicate
    _drop(service, {"d/r.pdf": make_pdf(["Changed.", "Pears one is here."])})  # revision
    assert before == {"segment_id": "segment.0002", "page": 3}
    assert library.locate(_sid(v1), "Pears one is here") == before


# -- (b) one document, one entry, one witness -------------------------------------------------

def test_b_copies_share_the_independence_key_across_shelves(tmp_path: Path):
    library, service = _setup(tmp_path)
    same = make_pdf(["One and the same document text."])
    first = _drop(service, {"x/a.pdf": same, "x/b.pdf": make_pdf(["Keeps the topic here."])})["x/a.pdf"]
    library.reshelve(_sid(first), domain=library.page(_sid(first))["domain"], topic="moved")
    copy1 = _drop(service, {"x/a.pdf": same})["x/a.pdf"]
    assert copy1["independence_key"] == first["independence_key"]
    meta = library._find_source(_sid(copy1)).metadata
    assert meta["independence_key"] == first["independence_key"]


def test_b_explicit_two_copies_without_first_are_one_input(tmp_path: Path):
    library, service = _setup(tmp_path)
    same = make_pdf(["One and the same document text."])
    first = _drop(service, {"x/a.pdf": same})["x/a.pdf"]
    c1 = _drop(service, {"x/a.pdf": same})["x/a.pdf"]
    c2 = _drop(service, {"x/a.pdf": same})["x/a.pdf"]
    assert c1["same_bytes_as"] == c2["same_bytes_as"] == _sid(first)
    assert library.one_per_document([_sid(c1), _sid(c2)]) == [_sid(c1)]


def test_b_copy_of_old_version_with_latest_is_one_input(tmp_path: Path):
    library, service = _setup(tmp_path)
    a = make_pdf(PAGES)
    v1 = _drop(service, {"d/r.pdf": a})["d/r.pdf"]
    v2 = _drop(service, {"d/r.pdf": make_pdf(PAGES[:2] + ["The launch budget is 9100 dollars."])})["d/r.pdf"]
    back = _drop(service, {"d/r.pdf": a})["d/r.pdf"]
    # Coordinator decision (round 2): the same path with older bytes is a restore (version 3).
    assert back["restored_from"] == _sid(v1) and back["revision"] == 3
    assert library.one_per_document([_sid(v2), _sid(back)]) == [_sid(back)]
    # A copy of version 1 at another path still collapses into the same document.
    other = _drop(service, {"e/copy.pdf": a})["e/copy.pdf"]
    assert other["same_bytes_as"] == _sid(v1)
    assert library.one_per_document([_sid(v2), _sid(other)]) == [_sid(v2)]


def test_b_hidden_same_shelf_copy_is_reachable(tmp_path: Path):
    """A same-bytes copy under another file name, hidden on the shelf: can the Owner find it by its name?"""
    library, service = _setup(tmp_path)
    same = make_pdf(["One and the same document text."])
    first = _drop(service, {"x/a.pdf": same})["x/a.pdf"]
    copy = _drop(service, {"x/zebra-final.pdf": same})["x/zebra-final.pdf"]
    assert copy["same_bytes_as"] == _sid(first)
    assert library.page(_sid(copy))["topic"] == library.page(_sid(first))["topic"]
    found = [i["id"] for i in library.list_sources(q="zebra-final")]
    print("SEARCH zebra-final ->", found, "first page same_bytes_as:", library.page(_sid(first)).get("same_bytes_as"))
    assert _sid(copy) in found or _sid(first) in found


def test_b_domain_count_counts_a_document_once(tmp_path: Path):
    library, service = _setup(tmp_path)
    same = make_pdf(["One and the same document text."])
    first = _drop(service, {"x/a.pdf": same})["x/a.pdf"]
    domain = library.page(_sid(first))["domain"]
    library.reshelve(_sid(first), domain=domain, topic="moved")
    copy = _drop(service, {"x/a.pdf": same})["x/a.pdf"]
    assert library.page(_sid(copy))["domain"] == domain
    count = next(d["count"] for d in library.tree()["domains"] if d["domain"] == domain)
    print("DOMAIN COUNT", count, library.tree())
    assert count == 1


# -- (c) casefold -----------------------------------------------------------------------------

def test_c_casefold_same_file(tmp_path: Path):
    _library, service = _setup(tmp_path)
    v1 = _drop(service, {"D/Report.PDF": make_pdf(PAGES)})["D/Report.PDF"]
    v2 = _drop(service, {"d/report.pdf": make_pdf(["New text."])})["d/report.pdf"]
    assert v2["revision_of"] == _sid(v1) and v2["original_path"] == "d/report.pdf"


def test_c_casefold_does_not_merge_two_windows_files(tmp_path: Path):
    """NTFS keeps Strasse.pdf and Straße.pdf as two files in one folder; casefold() makes them equal."""
    _library, service = _setup(tmp_path)
    one = _drop(service, {"d/Strasse.pdf": make_pdf(["A street plan for Berlin."])})["d/Strasse.pdf"]
    two = _drop(service, {"d/Straße.pdf": make_pdf(["An unrelated tax form."])})["d/Straße.pdf"]
    print("STRASSE", one["independence_key"], two.get("revision_of"), two["independence_key"])
    assert "revision_of" not in two


def test_c_two_case_variants_in_one_collection(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/report.pdf": make_pdf(PAGES)})["d/report.pdf"]
    both = _drop(service, {"d/Report.pdf": make_pdf(["Upper text."]), "d/report.pdf": make_pdf(["Lower text."])})
    revs = sorted((i["original_path"], i.get("revision")) for i in both.values())
    print("TWO VARIANTS", revs, [r["revision"] for r in library.page(_sid(v1))["revisions"]])
    numbers = [r["revision"] for r in library.page(_sid(v1))["revisions"]]
    assert len(numbers) == len(set(numbers))


# -- (d) cache --------------------------------------------------------------------------------

def test_d_cache_rebuilds_on_import_and_on_move(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/r.pdf": make_pdf(PAGES)})["d/r.pdf"]
    built = library._lineage_index()
    assert library._lineage_index() is built
    library.reshelve(_sid(v1), domain="Z", topic="T")
    assert library._lineage_index() is not built
    built = library._lineage_index()
    v2 = _drop(service, {"d/r.pdf": make_pdf(["v2 text here."])})["d/r.pdf"]
    assert _sid(v1) in library._lineage_index()["hidden"]
    ids = [i["id"] for d in [None] for i in library.list_sources()]
    assert _sid(v2) in ids and _sid(v1) not in ids


# -- essence locator, conflict sides ----------------------------------------------------------

def test_essence_topic_one_lineage_no_self_conflict(tmp_path: Path):
    library, service = _setup(tmp_path)
    _drop(service, {"d/r.pdf": make_pdf(PAGES)})
    v2 = _drop(service, {"d/r.pdf": make_pdf(PAGES[:2] + ["The launch budget is 9100 dollars."])})["d/r.pdf"]
    seen = []

    class Spy(Router):
        def generate_request(self, request, **kw):
            seen.append(request.prompt)
            return super().generate_request(request, **kw)

    core = SimpleNamespace(library=library, router=Spy({"logic": [], "stances": []}), workspace_id=WS, knowledge=None)
    essence.respond(core, {"topic": library.page(_sid(v2))["topic"]})
    assert "9100" in seen[0] and "7300" not in seen[0]

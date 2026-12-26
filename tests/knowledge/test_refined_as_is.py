from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from sai.runtime import refine, refine_body, refine_store
from sai.runtime import refine_structure as structure
from tests.knowledge.test_library_delete import _call, _serve
from tests.knowledge.test_refined_documents import SHORT, NoCallRouter, Router, _consent, _fixture, _source
from tests.knowledge.test_source_revisions import _noting, _present


def _blocks(result: dict, kind: str) -> list[dict]:
    return [b for s in result["body"]["sections"] for b in s["blocks"] if b["kind"] == kind]


def test_as_is_draft_has_the_refine2_shape_and_calls_no_model(tmp_path: Path):
    library, sid = _fixture(tmp_path, "finished_guide.md")
    got = refine.mark_as_is(library, sid)
    assert got["ok"] and got["mode"] == refine.AS_IS and got["calls"] == []
    assert got["v"] == 2 and got["pipeline"] == refine.AS_IS_PIPELINE and got["stale"] is False
    headings = [s["heading"] for s in got["body"]["sections"]]
    assert {"需要的器材", "基本比例", "步驟"} <= set(headings)
    items = [i["text"] for b in _blocks(got, "list") for i in b["items"]]
    assert "手沖壺：細口，容量 600 毫升以上。" in items
    table = _blocks(got, "table")[0]
    assert table["header_rows"] == 1 and table["rows"][1]["cells"] == ["咖啡粉", "15 公克"]
    assert got["structure"]["draft"]["lists"] >= got["structure"]["source"]["lists"] >= 1
    assert got["structure"]["draft"]["tables"] >= got["structure"]["source"]["tables"] >= 1
    assert all(u["label"] == "ok" for b in _blocks(got, "paragraph") for u in [b])
    assert all(r["ok"] for r in got["references"])
    assert _present(refine.saved(library, sid))["id"] == got["id"]
    assert _present(refine.source_flags(library, [sid])[sid])["as_is"] is True


def test_marking_an_as_is_source_again_returns_its_draft(tmp_path: Path):
    library, sid = _fixture(tmp_path, "finished_guide.md")
    first = refine.mark_as_is(library, sid)
    rows = refine.store_file(library).read_bytes()
    assert refine.mark_as_is(library, sid)["id"] == first["id"]
    assert refine.store_file(library).read_bytes() == rows


def test_a_source_with_a_valid_draft_is_not_marked(tmp_path: Path):
    library, _service, sid = _source(tmp_path, SHORT)
    router = Router()
    made = refine.respond(library, router, ("mock", "mock-a"), sid, _consent(library, router, sid))
    got = refine.mark_as_is(library, sid)
    assert got == {"ok": False, "error": "has_refined", "source_id": sid, "refined_id": made["id"]}


def test_as_is_draft_goes_stale_when_the_source_changes(tmp_path: Path, monkeypatch):
    library, sid = _fixture(tmp_path, "finished_guide.md")
    monkeypatch.setattr(refine, "_now", lambda: "2026-11-14T08:00:00+00:00")
    got = refine.mark_as_is(library, sid)
    monkeypatch.setattr(refine, "_now", lambda: "2026-11-14T09:00:00+00:00")
    real = library.content_hash
    library.content_hash = lambda s: None if real(s) is None else "deadbeef" * 8
    stale = _present(refine.saved(library, sid))
    assert stale["id"] == got["id"] and stale["stale"] and stale["stale_reason"] == "source_changed"
    again = refine.mark_as_is(library, sid)
    assert again["ok"] and again["id"] != got["id"]


def test_delete_appends_a_tombstone_and_leaves_old_rows_byte_identical(tmp_path: Path):
    library, _service, sid = _source(tmp_path, SHORT)
    router = Router()
    made = refine.respond(library, router, ("mock", "mock-a"), sid, _consent(library, router, sid))
    path = refine.store_file(library)
    before = path.read_bytes()
    got = refine.delete(library, made["id"])
    assert got["ok"] and got["refined"] is None
    after = path.read_bytes()
    assert after.startswith(before)
    added = [json.loads(line) for line in after[len(before):].decode("utf-8").splitlines() if line.strip()]
    assert len(added) == 1 and added[0]["type"] == "tombstone" and added[0]["refined_id"] == made["id"]
    assert added[0]["v"] == 1
    assert refine.saved(library, sid) is None and refine.by_id(library, made["id"]) is None
    assert refine.source_flags(library, [sid])[sid] is None
    assert refine.delete(library, made["id"])["error"] == "not_found"


def test_a_refine1_row_can_be_deleted(tmp_path: Path):
    library, _service, sid = _source(tmp_path, SHORT)
    content_hash = library.content_hash(sid)
    old = {"v": 1, "id": "ref_old", "sources": [{"id": sid, "content_hash": content_hash}], "source_id": sid,
           "content_hash": content_hash, "pipeline": "refine/1", "provider": "mock", "status": "SUCCEEDED",
           "body": {"paragraphs": [{"text": "Alpha runs. [1]", "citations": [1], "label": "ok", "reason": None}]}}
    refine._append(library, {"type": "result", "source_id": sid, "content_hash": content_hash,
                             "pipeline": "refine/1", "provider": "mock", "result": old})
    assert _present(refine.saved(library, sid))["stale_reason"] == "pipeline_changed"
    assert refine.delete(library, "ref_old")["ok"]
    assert refine.saved(library, sid) is None


def _source_changes(library) -> None:
    real = library.content_hash
    library.content_hash = lambda s: None if real(s) is None else "deadbeef" * 8


def test_undo_of_as_is_does_not_bring_the_earlier_stale_draft_back(tmp_path: Path):
    library, _service, sid = _source(tmp_path, SHORT)
    router = Router()
    refine.respond(library, router, ("mock", "mock-a"), sid, _consent(library, router, sid))
    _source_changes(library)
    marked = refine.mark_as_is(library, sid)
    assert marked["ok"] and _present(refine.saved(library, sid))["id"] == marked["id"]
    undone = refine.delete(library, marked["id"])
    assert undone["ok"] and undone["refined"] is None
    assert refine.saved(library, sid) is None and refine.source_flags(library, [sid])[sid] is None


def test_deleting_a_stale_refine2_draft_does_not_bring_the_refine1_draft_back(tmp_path: Path):
    library, _service, sid = _source(tmp_path, SHORT)
    content_hash = library.content_hash(sid)
    old = {"v": 1, "id": "ref_old", "sources": [{"id": sid, "content_hash": content_hash}], "source_id": sid,
           "content_hash": content_hash, "pipeline": "refine/1", "provider": "mock", "status": "SUCCEEDED",
           "body": {"paragraphs": [{"text": "Alpha runs. [1]", "citations": [1], "label": "ok", "reason": None}]}}
    refine._append(library, {"type": "result", "source_id": sid, "content_hash": content_hash,
                             "pipeline": "refine/1", "provider": "mock", "result": old})
    router = Router()
    made = refine.respond(library, router, ("mock", "mock-a"), sid, _consent(library, router, sid))
    _source_changes(library)
    assert _present(refine.saved(library, sid))["id"] == made["id"] and _present(refine.saved(library, sid))["stale"]
    assert refine.delete(library, made["id"])["refined"] is None
    assert refine.saved(library, sid) is None and refine.by_id(library, "ref_old") is None
    group = {"sources": [{"id": sid}]}
    refine.add_region_counts(library, [group])
    assert group["refined"] == {"done": 0, "total": 1}


def test_deleting_an_older_draft_keeps_the_newer_draft(tmp_path: Path):
    library, _service, sid = _source(tmp_path, SHORT)
    content_hash = library.content_hash(sid)
    old = {"v": 1, "id": "ref_old", "sources": [{"id": sid, "content_hash": content_hash}], "source_id": sid,
           "content_hash": content_hash, "pipeline": "refine/1", "provider": "mock", "status": "SUCCEEDED",
           "body": {"paragraphs": [{"text": "Alpha runs. [1]", "citations": [1], "label": "ok", "reason": None}]}}
    refine._append(library, {"type": "result", "source_id": sid, "content_hash": content_hash,
                             "pipeline": "refine/1", "provider": "mock", "result": old})
    router = Router()
    made = refine.respond(library, router, ("mock", "mock-a"), sid, _consent(library, router, sid))
    assert refine.delete(library, "ref_old")["ok"]
    kept = _present(refine.saved(library, sid))
    assert kept["id"] == made["id"] and not kept["stale"] and refine.by_id(library, "ref_old") is None


def test_undo_of_refine_again_on_a_finished_source_does_not_bring_the_stale_model_draft_back(tmp_path: Path):
    from tests.knowledge.test_refined_documents import _override

    library, sid = _fixture(tmp_path, "finished_guide.md")
    router = Router()
    model = refine.respond(library, router, ("mock", "mock-a"), sid, _override(library, router, sid))
    assert model["ok"] and model["mode"] == "rebuild"
    _source_changes(library)
    again = refine.respond(library, NoCallRouter(), ("mock", "mock-a"), sid, _consent(library, NoCallRouter(), sid))
    kept = _present(refine.saved(library, sid))
    assert again["mode"] == "skipped" and kept["mode"] == refine.AS_IS and kept["id"] == again["refined_id"]
    assert refine.delete(library, kept["id"])["refined"] is None
    assert refine.saved(library, sid) is None and refine.by_id(library, model["id"]) is None


def test_a_delete_leaves_other_sources_alone(tmp_path: Path):
    library, sids = _drop_fixtures(tmp_path, ["finished_guide.md", "finished_memo.md"])
    first, second = (refine.mark_as_is(library, s) for s in sids)
    assert refine.delete(library, first["id"])["ok"]
    assert refine.saved(library, sids[0]) is None and _present(refine.saved(library, sids[1]))["id"] == second["id"]


def test_as_is_keeps_a_code_block_as_one_block():
    text = "intro\n```\n- not an item\n| a | b |\n|---|---|\n\n1. not numbered\n```\nend"
    blocks = refine_body.as_is_blocks({"id": "segment.0001", "text": text, "heading": None, "page": None})
    assert [b["kind"] for b in blocks] == ["paragraph", "paragraph", "paragraph"]
    assert blocks[1]["text"] == "```\n- not an item\n| a | b |\n|---|---|\n\n1. not numbered\n```"
    assert _block_text(blocks) == "".join(text.split()).replace("|", "")
    open_end = refine_body.as_is_blocks(
        {"id": "s", "text": "x\n~~~\n- a\n~~~\n- b\n```\ncode\n- c", "heading": None, "page": None}
    )
    assert [b["kind"] for b in open_end] == ["paragraph", "paragraph", "list", "paragraph"]
    assert open_end[3]["text"] == "```\ncode\n- c"


def test_as_is_keeps_numbered_and_bulleted_lists_apart():
    text = "- a\n- b\n\n1. one\n\n2. two\n\n- c"
    blocks = refine_body.as_is_blocks({"id": "segment.0001", "text": text, "heading": None, "page": None})
    assert [(b["kind"], b["ordered"], [i["text"] for i in b["items"]]) for b in blocks] == [
        ("list", False, ["a", "b"]), ("list", True, ["one", "two"]), ("list", False, ["c"])]


def test_as_is_keeps_a_nested_bullet_inside_its_numbered_item():
    blocks = refine_body.as_is_blocks({"id": "s", "text": "1. a\n   - x\n2. b\n- c", "heading": None, "page": None})
    assert [(b["ordered"], [i["text"] for i in b["items"]]) for b in blocks] == [
        (True, ["a\n   - x", "b"]), (False, ["c"])]


def test_a_code_fence_closes_only_on_a_fence_as_long():
    text = "````\na\n```\nb\n````\n- c"
    assert structure.run_spans(text) == [("code", 0, 5), ("list", 5, 6)]
    blocks = refine_body.as_is_blocks({"id": "s", "text": text, "heading": None, "page": None})
    assert blocks[0]["text"] == "````\na\n```\nb\n````" and blocks[1]["kind"] == "list"


def test_structure_counts_reads_lists_and_tables_as_the_as_is_blocks_do():
    text = "```\n- not an item\n| a | b |\n|---|---|\n```\n- a\n- b\n\n1. one\n\n- c\n\n| x |\n|---|\n| 1 |"
    seg = {"id": "s", "text": text, "heading": None, "page": None}
    got = structure.structure_counts([seg])
    blocks = refine_body.as_is_blocks(seg)
    lists = [b for b in blocks if b["kind"] == "list"]
    assert (got["lists"], got["list_items"], got["tables"], got["table_rows"]) == (3, 4, 1, 2)
    assert got["lists"] == len(lists) and got["list_items"] == sum(len(b["items"]) for b in lists)
    assert got["tables"] == sum(b["kind"] == "table" for b in blocks)


def test_structure_counts_carries_a_loose_list_across_segments_by_the_same_rule():
    def count(*texts: str) -> tuple[int, int]:
        got = structure.structure_counts([{"text": t, "heading": "h"} for t in texts])
        return got["lists"], got["list_items"]

    assert count("- a", "- b", "- c") == (1, 3)
    assert count("- a", "1. b") == (2, 2)
    assert count("1. a", "   - x", "2. b") == (1, 3)
    assert count("- a", "```\n- x\n```", "- b") == (2, 2)


def test_a_kind_change_at_a_deeper_indent_stays_in_the_parent_list():
    text = "1. a\n   - x\n   1. y\n2. b"
    assert structure.run_spans(text) == [("list", 0, 4)]
    blocks = refine_body.as_is_blocks({"id": "s", "text": text, "heading": None, "page": None})
    assert [(b["ordered"], [i["text"] for i in b["items"]]) for b in blocks] == [(True, ["a\n   - x\n   1. y", "b"])]


def test_a_line_opening_with_an_inline_triple_backtick_span_is_no_fence():
    text = "```x``` here\n- a"
    assert structure.run_spans(text) == [("list", 1, 2)]
    blocks = refine_body.as_is_blocks({"id": "s", "text": text, "heading": None, "page": None})
    assert [b["kind"] for b in blocks] == ["paragraph", "list"]
    assert structure.run_spans("```py\n- a\n```") == [("code", 0, 3)]


def test_a_less_indented_item_of_the_other_kind_starts_a_new_list():
    text = "  1. a\n- b"
    assert structure.run_spans(text) == [("list", 0, 1), ("list", 1, 2)]
    blocks = refine_body.as_is_blocks({"id": "s", "text": text, "heading": None, "page": None})
    assert [(b["ordered"], [i["text"] for i in b["items"]]) for b in blocks if b["kind"] == "list"] == [
        (True, ["a"]), (False, ["b"])]


def test_mark_many_marks_a_region_and_the_to_refine_count_drops(tmp_path: Path):
    library, _service, sid = _source(tmp_path, SHORT)
    group = {"sources": [{"id": sid}]}
    refine.add_region_counts(library, [group])
    assert group["refined"] == {"done": 0, "total": 1}
    got = refine.mark_many(library, [sid, sid, "source.missing"])
    assert got["marked"] == 1 and got["sources"]["source.missing"]["error"] == "not_found"
    refine.add_region_counts(library, [group])
    assert group["refined"] == {"done": 1, "total": 1}


def test_a_gated_source_can_be_kept_as_is_without_any_call(tmp_path: Path):
    library, sid = _fixture(tmp_path, "finished_guide.md")
    router = NoCallRouter()
    assert refine.preview(library, router, ("mock", "mock-a"), sid)["mode"] == "skipped"
    assert refine.mark_as_is(library, sid)["ok"]


def _delete(url: str) -> tuple[int, dict]:
    import urllib.error

    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="DELETE"), timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_http_mark_and_delete(monkeypatch, tmp_path: Path):
    from sai.knowledge.ingestion.collection import CollectionService
    from sai.runtime.core import SaiCore
    from tests.knowledge.test_source_revisions import _drop, _sid
    from tests.test_living_004r1 import WS

    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True)
    service = CollectionService(root=tmp_path / "c", staging_root=core.library.staging_root)
    service.library = core.library
    item = _drop(service, {"notes/a.md": b"# T\n\nfirst paragraph.\n\n- one\n- two"})["notes/a.md"]
    sid = _sid(item)
    httpd, base = _serve(monkeypatch, core)
    try:
        assert _call(f"{base}/v1/library/refined/as-is", {"source_ids": "x"})[0] == 400
        status, body = _call(f"{base}/v1/library/refined/as-is", {"source_ids": [sid, "source.nope"]})
        assert status == 200 and body["marked"] == 1 and "source.nope" not in body["sources"], body
        rid = body["sources"][sid]["id"]
        assert (core.library.delete_impact(sid) or {})["refined"] == 0  # the person never saw a note
        status, page = _call(f"{base}/v1/library/refined/{rid}")
        assert status == 200 and page["refined"]["mode"] == "as_is"
        flags = _call(f"{base}/v1/library/sources")[1]["sources"]
        assert next(s for s in flags if s["id"] == sid)["refined"]["as_is"] is True
        assert _delete(f"{base}/v1/library/refined/{rid}")[0] == 200
        assert _call(f"{base}/v1/library/refined/{rid}")[0] == 404
        assert _delete(f"{base}/v1/library/refined/{rid}")[0] == 404
    finally:
        httpd.shutdown()


def test_a_new_draft_with_a_tombstoned_id_shows_again(tmp_path: Path, monkeypatch):
    library, sid = _fixture(tmp_path, "finished_guide.md")
    monkeypatch.setattr(refine, "_now", lambda: "2026-11-14T08:00:00+00:00")
    first = refine.mark_as_is(library, sid)
    assert refine.delete(library, first["id"])["ok"] and refine.saved(library, sid) is None
    again = refine.mark_as_is(library, sid)
    assert again["id"] == first["id"]
    assert _present(refine.saved(library, sid))["id"] == again["id"] and refine.by_id(library, again["id"]) is not None


def test_as_is_blocks_keep_the_source_text_when_a_list_item_repeats():
    text = "intro\n- a\n- b\n- a\nend"
    blocks = refine_body.as_is_blocks({"id": "segment.0001", "text": text, "heading": None, "page": None})
    assert [b["kind"] for b in blocks] == ["paragraph", "list", "paragraph"]
    assert [i["text"] for i in blocks[1]["items"]] == ["a", "b", "a"]
    assert [blocks[0]["text"], blocks[2]["text"]] == ["intro", "end"]
    table = "| k | v |\n|---|---|\n| x | 1 |\n| k | v |\nafter"
    got = refine_body.as_is_blocks({"id": "segment.0002", "text": table, "heading": None, "page": None})
    assert [r["cells"] for r in got[0]["rows"]] == [["k", "v"], ["x", "1"], ["k", "v"]]
    assert got[1] == {**got[1], "kind": "paragraph", "text": "after"}


def _plain(text: str) -> str:
    from sai.runtime import refine_structure as structure

    kept = [refine_body._ITEM_MARK.sub("", ln, count=1) for ln in text.split("\n") if not structure.TABLE_SEP.match(ln)]
    return "".join("".join(kept).replace("|", "").split())


def _block_text(blocks: list[dict]) -> str:
    parts = []
    for b in blocks:
        if b["kind"] == "paragraph":
            parts.append(b["text"])
        elif b["kind"] == "list":
            parts += [i["text"] for i in b["items"]]
        else:
            parts += ["".join(r["cells"]) for r in b["rows"]]
    return "".join("".join(parts).replace("|", "").split())


@pytest.mark.parametrize("text", [
    "| x |\nmid\n| x |\n|---|\n| 1 |",
    "| k | v |\n| a | b |\nmid\n| k | v |\n|---|---|\n| 1 | 2 |",
    "intro\n- a\n- b\n- a\nend",
    "- a\n\n- b\nafter\n\n| h |\n|---|\n| h |\n| h |\ntail",
])
def test_as_is_blocks_round_trip_pipe_lines_and_repeats(text: str):
    blocks = refine_body.as_is_blocks({"id": "segment.0001", "text": text, "heading": None, "page": None})
    assert _block_text(blocks) == _plain(text)


def test_as_is_blocks_round_trip_every_refine_fixture(tmp_path: Path):
    from tests.knowledge.test_refined_documents import FIXTURES

    for i, path in enumerate(sorted(FIXTURES.iterdir())):
        library, sid = _fixture(tmp_path / str(i), path.name)
        for seg in library.segments(sid):
            text = str(seg["text"] or "")
            if not text.strip() or text.strip() == seg.get("heading"):
                continue
            assert _block_text(refine_body.as_is_blocks(seg)) == _plain(text), (path.name, seg["id"])


def _counts(library, sids: list[str]) -> dict:
    group: dict[str, Any] = {"sources": [{"id": s} for s in sids]}
    refine.add_region_counts(library, [group])
    return group["refined"]


def _drop_fixtures(tmp_path: Path, names: list[str]):
    from tests.knowledge.test_refined_documents import FIXTURES
    from tests.knowledge.test_source_revisions import _drop, _setup, _sid

    library, service = _setup(tmp_path)
    if not names:
        return library, []
    items = _drop(service, {f"notes/{i:03d}-{n}": (FIXTURES / n).read_bytes() for i, n in enumerate(names)})
    return library, [_sid(item) for item in items.values()]


def test_a_clear_source_counts_as_refined_before_anyone_opens_refine(tmp_path: Path):
    library, sid = _fixture(tmp_path, "finished_guide.md")
    assert not refine.store_file(library).exists()
    assert _counts(library, [sid]) == {"done": 1, "total": 1}
    draft = _present(refine.saved(library, sid))
    assert draft["mode"] == refine.AS_IS and draft["calls"] == []
    rows = refine.store_file(library).read_bytes()
    got = refine.respond(library, NoCallRouter(), ("mock", "mock-a"), sid, _consent(library, NoCallRouter(), sid))
    assert got["mode"] == "skipped" and got["refined_id"] == draft["id"]
    assert _counts(library, [sid]) == {"done": 1, "total": 1}
    assert refine.store_file(library).read_bytes() == rows


def test_backfill_appends_only_and_runs_once(tmp_path: Path, monkeypatch):
    library, sids = _drop_fixtures(tmp_path, ["finished_guide.md", "finished_memo.md", "loose_notes.md"])
    loose = sids[2]
    refine.mark_as_is(library, loose)
    refine.delete(library, _present(refine.saved(library, loose))["id"])
    before = refine.store_file(library).read_bytes()
    first = _counts(library, sids)
    after = refine.store_file(library).read_bytes()
    assert after.startswith(before) and len(after.splitlines()) == len(before.splitlines()) + 2
    assert first == {"done": 2, "total": 3}
    monkeypatch.setattr(library, "segments", lambda sid: (_ for _ in ()).throw(AssertionError("read again")))
    assert _counts(library, sids) == first
    assert refine.store_file(library).read_bytes() == after


def test_a_source_that_needs_refining_is_read_once_and_not_marked(tmp_path: Path, monkeypatch):
    library, _service, sid = _source(tmp_path, SHORT)
    assert _counts(library, [sid]) == {"done": 0, "total": 1}
    assert not refine.store_file(library).exists()
    monkeypatch.setattr(library, "segments", lambda s: (_ for _ in ()).throw(AssertionError("read again")))
    assert _counts(library, [sid]) == {"done": 0, "total": 1}


def test_auto_save_does_not_block_a_quick_refine_anyway(tmp_path: Path, monkeypatch):
    from tests.knowledge.test_refined_documents import _override

    library, sid = _fixture(tmp_path, "finished_guide.md")
    router = Router()
    override = _override(library, router, sid)
    real = refine._mark_as_is
    seen = {}

    def mark_while_the_person_clicks(lib, source_id):
        seen["override"] = refine.respond(lib, router, ("mock", "mock-a"), source_id, override)
        return real(lib, source_id)

    monkeypatch.setattr(refine, "_mark_as_is", mark_while_the_person_clicks)
    auto = refine.respond(library, NoCallRouter(), ("mock", "mock-a"), sid, _consent(library, NoCallRouter(), sid))
    assert auto["mode"] == "skipped"
    assert seen["override"]["ok"] and seen["override"]["mode"] == "rebuild"


def test_a_paid_draft_is_saved_after_an_automatic_save_in_progress(tmp_path: Path):
    from tests.knowledge.test_refined_documents import _override

    library, sid = _fixture(tmp_path, "finished_guide.md")
    router = Router()
    override = _override(library, router, sid)
    got: dict[str, dict[str, Any]] = {}
    worker = threading.Thread(target=lambda: got.update(
        made=refine.respond(library, router, ("mock", "mock-a"), sid, override)))
    with refine._MARK_LOCK:
        worker.start()
        worker.join(0.5)
        assert worker.is_alive() and refine.saved(library, sid) is None
        refine.mark_as_is(library, sid)
    worker.join(10)
    assert got["made"]["mode"] == "rebuild" and _present(refine.saved(library, sid))["id"] == got["made"]["id"]


def test_an_undo_during_a_count_stays_undone(tmp_path: Path):
    library, sid = _fixture(tmp_path, "finished_guide.md")
    counted: dict[str, dict[str, int]] = {}
    other_tab = threading.Thread(target=lambda: counted.update(c=_counts(library, [sid])))
    with refine._MARK_LOCK:
        other_tab.start()
        other_tab.join(0.3)
        refine.delete(library, refine.mark_as_is(library, sid)["id"])
    other_tab.join(10)
    assert counted["c"] == {"done": 0, "total": 1}
    assert refine.saved(library, sid) is None


def test_clicks_and_paid_drafts_do_not_wait_for_a_first_count(tmp_path: Path, monkeypatch):
    from tests.knowledge.test_refined_documents import _override

    library, (clicked, paid, undone) = _drop_fixtures(
        tmp_path, ["finished_guide.md", "finished_memo.md", "finished_policy.md"])
    router = Router()
    override = _override(library, router, paid)
    reading, release = threading.Event(), threading.Event()
    real = library.segments

    def slow_segments(sid):
        if threading.current_thread().name == "count":
            reading.set()
            assert release.wait(10)
        return real(sid)

    monkeypatch.setattr(library, "segments", slow_segments)
    counted: dict[str, dict[str, int]] = {}
    count = threading.Thread(name="count", target=lambda: counted.update(c=_counts(library, [clicked, paid, undone])))
    count.start()
    try:
        assert reading.wait(10)
        assert refine.mark_as_is(library, clicked)["ok"]
        made = refine.respond(library, router, ("mock", "mock-a"), paid, override)
        assert made["mode"] == "rebuild"
        refine.delete(library, refine.mark_as_is(library, undone)["id"])
        assert count.is_alive()
    finally:
        release.set()
        count.join(10)
    assert counted["c"] == {"done": 2, "total": 3}
    assert _present(refine.saved(library, clicked))["mode"] == refine.AS_IS
    assert _present(refine.saved(library, paid))["id"] == made["id"]
    assert refine.saved(library, undone) is None
    rows = [json.loads(line) for line in refine.store_file(library).read_text(encoding="utf-8").splitlines()]
    assert [r["source_id"] for r in rows if r["type"] == "result"].count(clicked) == 1


def test_a_run_manifest_is_read_once(tmp_path: Path, monkeypatch):
    library, sid = _fixture(tmp_path, "finished_guide.md")
    reads: list[str] = []
    monkeypatch.setattr(Path, "read_text", _noting(lambda self, *_a, **_k: reads.append(self.name), Path.read_text))
    first = library.segments(sid)
    assert library.segments(sid) == first and reads.count("manifest.json") <= 1


def test_a_failed_automatic_save_still_returns_counts(tmp_path: Path, monkeypatch, caplog):
    library, sid = _fixture(tmp_path, "finished_guide.md")
    monkeypatch.setattr(refine, "_append", lambda lib, row: (_ for _ in ()).throw(OSError("disk full")))
    assert _counts(library, [sid]) == {"done": 0, "total": 1}
    assert "automatic as-is save failed" in caplog.text


def test_refine_anyway_after_a_skip_still_counts_as_refined(tmp_path: Path):
    from tests.knowledge.test_refined_documents import _override

    library, sid = _fixture(tmp_path, "finished_guide.md")
    refine.respond(library, NoCallRouter(), ("mock", "mock-a"), sid, _consent(library, NoCallRouter(), sid))
    router = Router()
    made = refine.respond(library, router, ("mock", "mock-a"), sid, _override(library, router, sid))
    assert made["ok"] and made["mode"] == "rebuild"
    assert _present(refine.saved(library, sid))["id"] == made["id"]
    assert _counts(library, [sid]) == {"done": 1, "total": 1}


@pytest.mark.parametrize("names,pending", [
    ([], 0),
    (["finished_guide.md", "loose_notes.md"], 1),
    (["finished_guide.md", "finished_memo.md", "finished_policy.md", "loose_notes.md", "chat_log.txt",
      "daily_notes.md"] * 4, 12),
])
def test_region_counts_in_empty_sparse_and_heavy_libraries(tmp_path: Path, names: list[str], pending: int):
    import time

    library, sids = _drop_fixtures(tmp_path, names)
    start = time.perf_counter()
    first = _counts(library, sids)
    first_ms = (time.perf_counter() - start) * 1000
    start = time.perf_counter()
    again = _counts(library, sids)
    again_ms = (time.perf_counter() - start) * 1000
    print(f"region count, {len(sids)} sources: first {first_ms:.0f} ms, again {again_ms:.0f} ms")
    assert first == again == {"done": len(sids) - pending, "total": len(sids)}


def test_region_counts_read_refined_documents_once_for_every_group(tmp_path: Path, monkeypatch):
    library, _service, sid = _source(tmp_path, SHORT)
    refine.mark_as_is(library, sid)
    calls: list[int] = []
    monkeypatch.setattr(refine_store, "_build", _noting(lambda _raw: calls.append(1), refine_store._build))
    groups: list[dict[str, Any]] = [
        {"sources": [{"id": sid}]},
        {"sources": []},
        {"sources": [{"id": "source.missing"}]},
        {"sources": []},
    ]
    for _ in range(2):
        refine.add_region_counts(library, groups)
    assert refine.saved(library, sid) and refine.source_flags(library, [sid])[sid]
    assert len(calls) == 1
    assert [g["refined"] for g in groups] == [{"done": 1, "total": 1}, {"done": 0, "total": 0},
                                              {"done": 0, "total": 1}, {"done": 0, "total": 0}]


def test_as_is_keeps_the_name_of_a_chapter_that_has_only_subchapters(tmp_path: Path):
    library, _service, sid = _source(tmp_path, "# 買房\n\n## 常見錯誤\n\n### 零元買房\n\n一毛錢不用出，就能買房。\n")
    got = refine.mark_as_is(library, sid)
    assert [(s["heading"], len(s["blocks"])) for s in got["body"]["sections"]][-2:] == [("常見錯誤", 0), ("零元買房", 1)]
    assert got["omitted"] == []


def test_a_source_of_headings_only_has_no_as_is_draft(tmp_path: Path):
    library, _service, sid = _source(tmp_path, "# 一\n\n## 二\n")
    assert refine.mark_as_is(library, sid)["error"] == "no_text"


def _older_as_is(library, sid: str, **changed) -> dict:
    old = {**refine._as_is_result(sid, library.content_hash(sid), list(library.segments(sid))),
           "id": f"ref_old_{sid}", "pipeline": "refine/2", "body": {"sections": [{"heading": None, "blocks": []}]}, **changed}
    refine._append(library, {"type": "result", "source_id": sid, "pipeline": "refine/2", "result": old})
    return old


def test_an_older_as_is_draft_is_built_again_without_a_call(tmp_path: Path):
    library, sids = _drop_fixtures(tmp_path, ["finished_guide.md", "loose_notes.md"])
    old = [_older_as_is(library, sid) for sid in sids]
    before = refine.store_file(library).read_bytes()
    assert all(_present(refine.saved(library, sid))["stale_reason"] == "pipeline_changed" for sid in sids)
    assert _counts(library, sids) == {"done": 2, "total": 2}
    after = refine.store_file(library).read_bytes()
    assert after.startswith(before) and len(after.splitlines()) == 4
    for sid, was in zip(sids, old):
        now = _present(refine.saved(library, sid))
        assert now["id"] != was["id"] and now["mode"] == refine.AS_IS and not now["stale"] and now["body"]["sections"][0]["blocks"]
        assert _present(refine.by_id(library, was["id"]))["stale_reason"] == "pipeline_changed"
    assert _counts(library, sids) == {"done": 2, "total": 2}
    assert refine.store_file(library).read_bytes() == after
    refine.delete(library, _present(refine.saved(library, sids[1]))["id"])
    assert _counts(library, sids) == {"done": 1, "total": 2} and refine.saved(library, sids[1]) is None


@pytest.mark.parametrize("changed", [
    {"editor_notes": {"status": "written"}}, {"content_hash": "an earlier text"}, {"mode": "rebuild"},
])
def test_an_older_draft_with_notes_another_text_or_model_text_only_shows_as_out_of_date(tmp_path: Path, changed: dict):
    library, sid = _fixture(tmp_path, "finished_guide.md")
    old = _older_as_is(library, sid, **changed)
    before = refine.store_file(library).read_bytes()
    assert _counts(library, [sid]) == {"done": 0, "total": 1}
    assert refine.store_file(library).read_bytes() == before
    assert _present(refine.saved(library, sid))["id"] == old["id"] and _present(refine.saved(library, sid))["stale"]


def test_an_undo_while_an_older_as_is_draft_is_built_again_stays_undone(tmp_path: Path, monkeypatch):
    library, sid = _fixture(tmp_path, "finished_guide.md")
    old = _older_as_is(library, sid)
    real = library.segments
    monkeypatch.setattr(library, "segments", lambda s: (refine.delete(library, old["id"]), real(s))[1])
    assert _counts(library, [sid]) == {"done": 0, "total": 1} and refine.saved(library, sid) is None

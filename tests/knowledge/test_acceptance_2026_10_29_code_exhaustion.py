"""The live shelf cap, kept after shelf numbers were removed.

8 domains and 9 topics are counted from the shelves that still have a source.
An emptied name frees its slot. 封存 does not take a domain slot.
A proposal past the limit is needs-a-shelf, and accept refuses it.
"""

from __future__ import annotations

import pytest

from sai.knowledge.library_reorg import DOMAIN_FULL, TOPIC_FULL, LibraryReorg, ReorgError, shelf_rows, shelf_tree
from tests.knowledge.test_library_reorg import FILES, FakeRouter, _html, _ok, _owner_shelf, _reply, _setup


def test_emptied_domain_names_do_not_keep_a_slot(tmp_path):
    library, _service, ids, _view = _setup(tmp_path, FILES)
    a, b = ids["note.html"], ids["n2.html"]
    for name in ("甲", "乙", "丙", "丁", "戊", "己", "庚", "辛"):
        _owner_shelf(library, b, name, "t")
    assert [d["domain"] for d in shelf_tree(library) if d["domain"] != "未分類"] == ["辛"]
    reorg = LibraryReorg(library, router=FakeRouter(_reply(
        {"source_id": a, "domain": "醫學", "topic": "護理", "title": "高血壓護理筆記", "reason": "r"})))
    result = reorg.reorganize(consent=_ok(reorg))
    (proposal,) = result["proposals"]
    assert "needs_shelf" not in proposal and result["counts"]["needs_shelf"] == 0
    reorg.accept(proposal["id"])
    assert shelf_rows(library)[a]["domain"] == "醫學"


def test_accept_is_refused_when_the_live_tree_fills_after_the_proposal(tmp_path):
    files = {**FILES, **{f"drop/x{i}.html": _html(f"x{i}", "字" * 20) for i in range(8)}}
    library, _service, ids, _view = _setup(tmp_path, files)
    a = ids["note.html"]
    reorg = LibraryReorg(library, router=FakeRouter(_reply(
        {"source_id": a, "domain": "醫學", "topic": "護理", "title": "高血壓護理筆記", "reason": "r"})))
    proposal = reorg.reorganize(consent=_ok(reorg))["proposals"][0]
    for i, sid in enumerate(sid for path, sid in ids.items() if path.startswith("x")):
        _owner_shelf(library, sid, f"領域{i}", "t")
    with pytest.raises(ReorgError) as err:
        reorg.accept(proposal["id"])
    assert err.value.code == DOMAIN_FULL
    assert reorg.pending()[0]["id"] == proposal["id"]
    assert reorg.accept_all()["over_cap"] == {proposal["id"]: DOMAIN_FULL}


THREE = {**FILES, "drop/n3.html": _html("n3", "氣喘 吸入劑 護理")}


def _fill(tmp_path, extra: int):
    files = {**THREE, **{f"drop/x{i}.html": _html(f"x{i}", "字" * 20) for i in range(extra)}}
    library, _service, ids, _view = _setup(tmp_path, files)
    return library, ids


def test_one_batch_cannot_open_a_tenth_topic(tmp_path):
    library, ids = _fill(tmp_path, 8)
    holders = [sid for path, sid in ids.items() if path.startswith("x")]
    for i, sid in enumerate(holders):
        _owner_shelf(library, sid, "醫學", f"舊{i}")
    rows = [
        {"source_id": ids["note.html"], "domain": "醫學", "topic": "護理", "title": "A", "reason": "r"},
        {"source_id": ids["n3.html"], "domain": "醫學", "topic": "藥理", "title": "B", "reason": "r"},
    ]
    reorg = LibraryReorg(library, router=FakeRouter(_reply(*rows)))
    result = reorg.reorganize(consent=_ok(reorg))
    assert len(result["proposals"]) == 2 and result["counts"]["needs_shelf"] == 1
    first, second = result["proposals"]
    assert reorg.accept(first["id"])["proposal"]["status"] == "ACCEPTED"
    assert second["needs_shelf"] == TOPIC_FULL
    assert reorg.accept_all()["over_cap"] == {second["id"]: TOPIC_FULL}


def test_one_batch_cannot_open_a_ninth_domain(tmp_path):
    library, ids = _fill(tmp_path, 7)
    holders = [sid for path, sid in ids.items() if path.startswith("x")]
    for i, sid in enumerate(holders):
        _owner_shelf(library, sid, "甲乙丙丁戊己庚"[i], "t")
    rows = [
        {"source_id": ids["note.html"], "domain": "醫學", "topic": "護理", "title": "A", "reason": "r"},
        {"source_id": ids["n3.html"], "domain": "心理學", "topic": "情緒", "title": "B", "reason": "r"},
    ]
    reorg = LibraryReorg(library, router=FakeRouter(_reply(*rows)))
    result = reorg.reorganize(consent=_ok(reorg))
    assert len(result["proposals"]) == 2 and result["counts"]["needs_shelf"] == 1
    first, second = result["proposals"]
    assert reorg.accept(first["id"])["proposal"]["status"] == "ACCEPTED"
    assert second["needs_shelf"] == DOMAIN_FULL
    assert reorg.accept_all()["over_cap"] == {second["id"]: DOMAIN_FULL}

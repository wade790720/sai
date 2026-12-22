"""SAI-705: importing the same bytes again respects the person's latest choice between Personal and Knowledge."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge.ingestion import collection
from sai.knowledge.ingestion.collection import CollectionService
from sai.runtime.personal_context import PersonalContextStore
from tests.knowledge.test_intake_collection import WS, build, by_path, feed, page, post, put
from tests.knowledge.test_intake_image_ocr import png, snap
from tests.test_audit_corr_001 import _serve
from tests.test_runtime_chat_003a import http

NOTE = "定價的三個原則寫給後來的人。\n".encode()
GOAL = "今年要完成的事。\n".encode()
OTHER = b"other\n"


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Stamps hold whole seconds and two choices in one second are a tie, so each stamp here is a second later."""
    clock = [datetime(2026, 12, 1, tzinfo=timezone.utc)]

    def later() -> str:
        clock[0] += timedelta(seconds=1)
        return clock[0].isoformat()

    monkeypatch.setattr(collection, "_now", later)
    httpd, core, url = _serve(tmp_path)
    yield core, url
    httpd.shutdown()


@pytest.fixture
def base(server: Any) -> str:
    return str(server[1])


def _bring(base: str, files: dict[str, bytes], *, waits: bool = False) -> tuple[str, dict[str, Any]]:
    """Imports the files. A Library import is active on arrival; with `waits` they stay staged until a release."""
    cid = post(base, "/v1/collections", {"name": "", "loose_is_new": not waits})[1]["collection"]["id"]
    for path, data in files.items():
        assert put(base, cid, path, data)[0] == 201
    status, body = post(base, f"/v1/collections/{cid}/inventory", {})
    assert status == 200, body
    return cid, by_path(body["collection"])


def _confirm(base: str, cid: str, split: dict[str, str]) -> None:
    status, body = post(base, f"/v1/collections/{cid}/confirm", {"routes": split})
    assert status == 200, body


def _activate(base: str, cid: str) -> list[str]:
    status, body = post(base, f"/v1/collections/{cid}/activate", {})
    assert status == 200, body
    return list(body["activated"])


def _shelf(base: str) -> set[str]:
    return {row["id"] for row in http("GET", f"{base}/v1/library/sources")[1]["sources"]}


def _in_use(server: Any, *items: dict[str, Any]) -> list[bool]:
    """For each item: whether Sai still shows it on the shelf or can cite it."""
    core, base = server
    ids = _shelf(base) | {s.id for s in core.knowledge.list_sources(scope_id=core.workspace_id)}
    return [f"source.ingest.{i['run_id']}" in ids for i in items]


def _item(base: str, cid: str, path: str) -> dict[str, Any]:
    return dict(by_path(http("GET", f"{base}/v1/collections/{cid}")[1]["collection"])[path])


def _older_reader(core: Any, item: dict[str, Any]) -> None:
    """As if an older reader had made this text, so a reread finds a difference."""
    manifest = core.collections.staging_root / item["run_id"] / "manifest.json"
    stored = json.loads(manifest.read_text(encoding="utf-8"))
    manifest.write_text(json.dumps(stored | {"content_hash": "0" * 64}), encoding="utf-8")


def _import(svc: CollectionService, files: dict[str, bytes], workspace: str = WS) -> str:
    cid = svc.create(workspace, "again", loose_is_new=True)["id"]
    for path, data in files.items():
        svc.add_file(cid, workspace, path, feed(data))
    svc.inventory(cid, workspace)
    return cid


def _choose(svc: CollectionService, cid: str, split: dict[str, str], at: str, **state: Any) -> None:
    """The person's split, with the time it was made and any other field an older file had."""
    svc.confirm(cid, WS, split, PersonalContextStore(persist=False))
    _edit(svc, cid, confirmed_at=at, **state)


def _edit(svc: CollectionService, cid: str, **fields: Any) -> None:
    path = svc._state_path(cid)
    path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | fields), encoding="utf-8")


def _targets(svc: CollectionService, cid: str) -> set[str]:
    return {i["path"] for i in svc.knowledge_targets(cid, WS)}


@pytest.fixture
def moved(tmp_path: Path) -> CollectionService:
    """筆記.txt was moved to Personal, 目標.txt (which Sai proposed as Personal) was left alone."""
    svc, cid = build(tmp_path, {"筆記.txt": NOTE, "目標.txt": GOAL})
    svc.inventory(cid, WS)
    _choose(svc, cid, {"筆記.txt": "personal"}, "2026-12-01T09:00:00+08:00")
    return svc


def test_the_same_bytes_stay_out_and_an_unchanged_file_is_active(moved: CollectionService) -> None:
    cid = _import(moved, {"別的名字.txt": NOTE, "目標.txt": GOAL, "新的.txt": b"new words\n"})
    assert _targets(moved, cid) == {"目標.txt", "新的.txt"}
    items = by_path(moved.get(cid, WS))
    assert items["別的名字.txt"]["kept_personal"] is True
    assert "kept_personal" not in items["目標.txt"]


def test_the_latest_choice_wins(moved: CollectionService) -> None:
    second = _import(moved, {"筆記.txt": NOTE})
    # The offset puts this one after 09:00+08:00 although its text sorts before it.
    _choose(moved, second, {"筆記.txt": "knowledge"}, "2026-12-01T02:00:00+00:00")
    assert _targets(moved, second) == {"筆記.txt"}
    third = _import(moved, {"筆記.txt": NOTE})
    assert _targets(moved, third) == {"筆記.txt"}
    _choose(moved, third, {"筆記.txt": "personal"}, "2026-12-01T11:00:00+08:00")
    assert _targets(moved, _import(moved, {"筆記.txt": NOTE})) == set()


def test_a_choice_made_after_the_inventory_counts_at_release(tmp_path: Path) -> None:
    svc, first = build(tmp_path, {"筆記.txt": NOTE})
    svc.inventory(first, WS)
    waiting = _import(svc, {"筆記.txt": NOTE})
    assert _targets(svc, waiting) == {"筆記.txt"}
    _choose(svc, first, {"筆記.txt": "personal"}, "2026-12-01T09:00:00+08:00")
    assert _targets(svc, waiting) == set()


def test_a_split_that_names_no_file_is_not_a_choice(tmp_path: Path) -> None:
    svc, cid = build(tmp_path, {"筆記.txt": NOTE, "目標.txt": GOAL})
    svc.inventory(cid, WS)
    _choose(svc, cid, {}, "2026-12-01T09:00:00+08:00")
    assert _targets(svc, _import(svc, {"筆記.txt": NOTE, "目標.txt": GOAL})) == {"筆記.txt", "目標.txt"}


def test_a_split_from_the_card_counts_as_the_persons_choice(tmp_path: Path) -> None:
    """The card stored no route_by. Personal there was the person's choice, and so was a proposal they changed."""
    svc, cid = build(tmp_path, {"筆記.txt": NOTE, "目標.txt": GOAL, "計畫.txt": b"six stages\n"})
    svc.inventory(cid, WS)
    _choose(svc, cid, {"計畫.txt": "knowledge"}, "2026-11-01T09:00:00+08:00")
    items = [{k: v for k, v in i.items() if k != "route_by"} for i in svc.get(cid, WS)["items"]]
    _edit(svc, cid, items=items)
    assert _targets(svc, _import(svc, {"目標.txt": GOAL, "計畫.txt": b"six stages\n"})) == {"計畫.txt"}


def test_a_removed_or_broken_collection_and_another_workspace_do_not_count(moved: CollectionService) -> None:
    other = _import(moved, {"筆記.txt": NOTE}, workspace="workspace.other")
    assert {i["path"] for i in moved.knowledge_targets(other, "workspace.other")} == {"筆記.txt"}
    for path in (moved.root / "state").glob("*.json"):
        if other not in path.name:
            path.unlink()
    (moved.root / "state" / "col_broken.json").write_text("{", encoding="utf-8")
    assert _targets(moved, _import(moved, {"筆記.txt": NOTE})) == {"筆記.txt"}


def test_personal_wins_a_tie_and_a_later_knowledge_ends_it(tmp_path: Path) -> None:
    svc, first = build(tmp_path, {"筆記.txt": NOTE, "另一份.txt": NOTE})
    svc.inventory(first, WS)
    _choose(svc, first, {"筆記.txt": "personal", "另一份.txt": "knowledge"}, "2026-12-01T09:00:00+08:00")
    assert _targets(svc, _import(svc, {"筆記.txt": NOTE})) == set()
    for second, expected in (("00", set()), ("01", {"筆記.txt"})):
        cid = _import(svc, {"筆記.txt": NOTE})
        _choose(svc, cid, {"筆記.txt": "knowledge"}, f"2026-12-01T09:00:{second}+08:00")
        assert _targets(svc, _import(svc, {"筆記.txt": NOTE})) == expected


def test_an_image_the_person_called_knowledge_stays_knowledge_once_its_text_is_read(tmp_path: Path) -> None:
    """The text reads like a plan, so Sai proposes Personal. The person has already decided."""
    svc = build(tmp_path)[0]

    def read(cid: str) -> dict[str, Any]:
        svc.read_images(cid, WS, lambda _path: snap("我今年的目標是把書寫完。"))
        return by_path(svc.get(cid, WS))["我的目標.png"]

    first = _import(svc, {"我的目標.png": png()})
    _choose(svc, first, {"我的目標.png": "knowledge"}, "2026-12-01T00:00:00+00:00")
    assert (read(first)["route_proposed"], _targets(svc, first)) == ("personal", {"我的目標.png"})
    again = _import(svc, {"我的目標.png": png()})
    assert "kept_personal" not in read(again) and _targets(svc, again) == {"我的目標.png"}


def test_other_bytes_are_never_held_whatever_their_path(server: Any) -> None:
    """說明.txt gets the Personal bytes for one version. Its own texts, before and after, were never named."""
    _, base = server
    first, _ = _bring(base, {"d/日記.txt": NOTE, "d/其他.txt": OTHER})
    _, old = _bring(base, {"g/說明.txt": GOAL, "g/其他.txt": OTHER})
    _confirm(base, first, {"日記.txt": "personal"})
    _, same = _bring(base, {"g/說明.txt": NOTE, "g/其他.txt": OTHER})
    assert same["說明.txt"]["kept_personal"] is True and _in_use(server, same["說明.txt"]) == [False]
    for data in ("說明的第三版。\n".encode(), GOAL):
        _, items = _bring(base, {"g/說明.txt": data, "g/其他.txt": OTHER})
        assert "kept_personal" not in items["說明.txt"] and items["說明.txt"]["activated"] is True
        assert _in_use(server, items["說明.txt"], old["說明.txt"]) == [True, True]


def test_an_imported_file_moved_to_personal_stays_off_the_shelf_when_imported_again(base: str) -> None:
    before = _shelf(base)
    first, items = _bring(base, {"定價.txt": NOTE})
    assert items["定價.txt"]["activated"] is True
    _confirm(base, first, {"定價.txt": "personal"})
    second, items = _bring(base, {"定價.txt": NOTE})
    assert not items["定價.txt"].get("activated") and items["定價.txt"]["kept_personal"] is True
    assert _shelf(base) == before

    # The person moves this copy back: it is Knowledge again, and so is the next import.
    _confirm(base, second, {"定價.txt": "knowledge"})
    assert _activate(base, second) == [items["定價.txt"]["run_id"]]
    back = _item(base, second, "定價.txt")
    assert back["activated"] is True and "kept_personal" not in back
    assert f"source.ingest.{back['run_id']}" in _shelf(base)
    assert _bring(base, {"定價.txt": NOTE})[1]["定價.txt"]["activated"] is True


def test_a_reread_leaves_a_kept_copy_off_the_shelf(server: Any) -> None:
    core, base = server
    html = {"定價.html": page("定價", "三個原則")}
    first, _ = _bring(base, html)
    _confirm(base, first, {"定價.html": "personal"})
    second, items = _bring(base, html)
    _older_reader(core, items["定價.html"])
    before = _shelf(base)
    status, body = post(base, f"/v1/collections/{second}/reread", {})
    assert status == 200 and body["failed"] == [] and _shelf(base) == before

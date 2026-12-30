"""SAI-705: importing the same bytes again respects the person's latest choice between Personal and Knowledge."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge.ingestion import collection
from sai.knowledge.ingestion.collection import CollectionService
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.routes import collections as routes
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
    first, was = _bring(base, {"定價.txt": NOTE})
    assert was["定價.txt"]["activated"] is True
    _confirm(base, first, {"定價.txt": "personal"})
    second, items = _bring(base, {"定價.txt": NOTE})
    assert not items["定價.txt"].get("activated") and items["定價.txt"]["kept_personal"] is True
    assert _shelf(base) == before

    # The person moves this copy back: the file is the source it was (SAI-721), and the next import is in use too.
    _confirm(base, second, {"定價.txt": "knowledge"})
    assert _activate(base, second) == [was["定價.txt"]["run_id"]]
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


#: Sai proposes Knowledge for the first name and Personal for the second.
NAMES = ["定價.txt", "我的目標.txt"]


@pytest.mark.parametrize("name", NAMES)
def test_a_waiting_copy_said_knowledge_after_a_personal_one_is_in_use_again(server: Any, name: str) -> None:
    _, base = server
    waiting, items = _bring(base, {name: NOTE}, waits=True)
    other, _ = _bring(base, {name: NOTE})
    _confirm(base, other, {name: "personal"})
    assert _in_use(server, items[name]) == [False]
    _confirm(base, waiting, {name: "knowledge"})
    assert _activate(base, waiting) == [items[name]["run_id"]]
    assert f"source.ingest.{items[name]['run_id']}" in _shelf(base)


def test_an_active_file_sai_proposed_as_personal_leaves_when_the_person_says_personal(base: str) -> None:
    """Sai's proposal alone keeps a file active (ADR-134 point 10); the person's word takes it out."""
    cid = post(base, "/v1/collections", {"name": "", "loose_is_new": True})[1]["collection"]["id"]
    for name in ("我的目標.txt", "我的計畫.txt"):
        assert put(base, cid, name, f"{name}：今年要完成的事。\n".encode())[0] == 201
    items = by_path(post(base, f"/v1/collections/{cid}/inventory", {})[1]["collection"])
    assert {(i["route_proposed"], i["activated"]) for i in items.values()} == {("personal", True)}

    assert post(base, f"/v1/collections/{cid}/confirm", {"routes": {"我的目標.txt": "personal"}})[0] == 200
    shelf = {row["id"] for row in http("GET", f"{base}/v1/library/sources")[1]["sources"]}
    ids = {name: f"source.ingest.{i['run_id']}" for name, i in items.items()}
    assert ids["我的目標.txt"] not in shelf and ids["我的計畫.txt"] in shelf


@pytest.mark.parametrize("name", NAMES)
def test_a_file_that_waits_leaves_when_the_person_says_personal(server: Any, name: str) -> None:
    _, base = server
    cid, items = _bring(base, {name: NOTE}, waits=True)
    _confirm(base, cid, {name: "personal"})
    assert _in_use(server, items[name]) == [False]


@pytest.mark.parametrize("name", NAMES)
def test_the_active_copy_leaves_when_the_person_says_personal_on_a_waiting_copy(server: Any, name: str) -> None:
    _, base = server
    _, active = _bring(base, {name: NOTE})
    cid, waiting = _bring(base, {name: NOTE}, waits=True)
    assert _in_use(server, active[name]) == [True]
    _confirm(base, cid, {name: "personal"})
    assert _in_use(server, active[name], waiting[name]) == [False, False]


@pytest.mark.parametrize("name", NAMES)
def test_the_active_version_leaves_when_the_person_says_personal_on_a_waiting_one(server: Any, name: str) -> None:
    _, base = server
    _, old = _bring(base, {f"f/{name}": NOTE, "f/其他.txt": OTHER})
    cid, new = _bring(base, {f"f/{name}": GOAL, "f/其他.txt": OTHER}, waits=True)
    assert new[name]["revision_of"] == f"source.ingest.{old[name]['run_id']}"
    _confirm(base, cid, {name: "personal"})
    assert _in_use(server, old[name], new[name], old["其他.txt"]) == [False, False, True]


def test_a_copy_moved_back_leaves_when_the_person_says_personal_on_another_kept_copy(server: Any) -> None:
    _, base = server
    first, back = _bring(base, {"定價.txt": NOTE})
    _confirm(base, first, {"定價.txt": "personal"})
    second, _ = _bring(base, {"定價.txt": NOTE})
    third, kept = _bring(base, {"定價.txt": NOTE})
    _confirm(base, second, {"定價.txt": "knowledge"})
    _activate(base, second)
    assert _in_use(server, back["定價.txt"]) == [True]
    _confirm(base, third, {"定價.txt": "personal"})
    assert _in_use(server, back["定價.txt"], kept["定價.txt"]) == [False, False]


def test_personal_and_knowledge_for_the_same_bytes_in_one_split_take_both_out(server: Any) -> None:
    _, base = server
    cid, items = _bring(base, {"我的目標.txt": GOAL, "我的計畫.txt": GOAL})
    _confirm(base, cid, {"我的目標.txt": "personal", "我的計畫.txt": "knowledge"})
    assert _in_use(server, *items.values()) == [False, False]
    assert _activate(base, cid) == []
    later, _ = _bring(base, {"我的計畫.txt": GOAL})
    _confirm(base, later, {"我的計畫.txt": "knowledge"})
    _activate(base, later)
    assert _in_use(server, *items.values()) == [True, True]  # both were in use when they left


def test_every_copy_leaves_when_the_last_choice_is_personal(server: Any) -> None:
    """The third copy was staged while the others were out, so the Library does not link it to them."""
    _, base = server
    first, one = _bring(base, {"定價.txt": NOTE}, waits=True)
    second, two = _bring(base, {"定價.txt": NOTE})
    _confirm(base, second, {"定價.txt": "personal"})
    third, three = _bring(base, {"定價.txt": NOTE})
    _confirm(base, first, {"定價.txt": "knowledge"})
    _activate(base, first)
    assert _in_use(server, one["定價.txt"]) == [True]
    _confirm(base, third, {"定價.txt": "personal"})
    assert _in_use(server, one["定價.txt"], two["定價.txt"], three["定價.txt"]) == [False] * 3
    assert _item(base, first, "定價.txt")["activated"] is False


def test_an_earlier_text_the_person_called_knowledge_stays_active(server: Any) -> None:
    _, base = server
    _bring(base, {"f/定價.txt": GOAL, "f/其他.txt": OTHER})
    second, _ = _bring(base, {"f/定價.txt": NOTE, "f/其他.txt": OTHER})
    _confirm(base, second, {"定價.txt": "personal"})
    third, _ = _bring(base, {"甲.txt": NOTE})
    fourth, own = _bring(base, {"乙.txt": GOAL})
    _confirm(base, fourth, {"乙.txt": "knowledge"})
    _confirm(base, third, {"甲.txt": "personal"})
    assert _in_use(server, own["乙.txt"]) == [True]


def test_a_version_the_person_called_knowledge_stays_when_a_later_version_is_personal(server: Any) -> None:
    _, base = server
    first, old = _bring(base, {"f/定價.txt": GOAL, "f/其他.txt": OTHER})
    _confirm(base, first, {"定價.txt": "knowledge"})
    second, new = _bring(base, {"f/定價.txt": NOTE, "f/其他.txt": OTHER})
    _confirm(base, second, {"定價.txt": "personal"})
    assert _in_use(server, old["定價.txt"], new["定價.txt"]) == [True, False]


@pytest.mark.parametrize("name", NAMES)
def test_knowledge_on_the_copy_that_was_active_brings_it_back(server: Any, name: str) -> None:
    _, base = server
    first, one = _bring(base, {name: NOTE})
    second, two = _bring(base, {name: NOTE})
    _confirm(base, second, {name: "personal"})
    assert _in_use(server, one[name], two[name]) == [False, False]
    view = http("GET", f"{base}/v1/collections/{first}")[1]["collection"]
    assert view["summary"]["activated"] == 0 and by_path(view)[name]["activated"] is False
    _confirm(base, first, {name: "knowledge"})
    assert _activate(base, first) == [one[name]["run_id"]]
    assert _in_use(server, one[name]) == [True] and f"source.ingest.{one[name]['run_id']}" in _shelf(base)


def test_a_later_release_does_not_bring_back_what_a_personal_choice_took_out(server: Any) -> None:
    _, base = server
    first, old = _bring(base, {"f/定價.txt": GOAL, "f/其他.txt": OTHER})
    second, _ = _bring(base, {"f/定價.txt": NOTE, "f/其他.txt": OTHER})
    _confirm(base, second, {"定價.txt": "personal"})
    assert _in_use(server, old["定價.txt"]) == [False]
    assert _item(base, first, "定價.txt")["activated"] is False
    status, body = post(base, f"/v1/collections/{first}/release", {})
    assert status == 200 and body["activated"] == [] and _in_use(server, old["定價.txt"]) == [False]


def test_the_text_before_a_waiting_reread_leaves_too(server: Any) -> None:
    core, base = server
    html = {"定價.html": page("定價", "三個原則")}
    first, one = _bring(base, html)
    second, _ = _bring(base, html)
    _confirm(base, second, {"定價.html": "personal"})
    third, _ = _bring(base, html)
    _confirm(base, first, {"定價.html": "knowledge"})
    _activate(base, first)
    _older_reader(core, one["定價.html"])
    assert post(base, f"/v1/collections/{first}/reread", {})[1]["reread"] != []
    assert _in_use(server, one["定價.html"]) == [True]
    _confirm(base, third, {"定價.html": "personal"})
    assert _in_use(server, one["定價.html"], _item(base, first, "定價.html")) == [False, False]


def test_one_failed_archive_keeps_no_other_file_on_the_shelf(base: str, monkeypatch: pytest.MonkeyPatch) -> None:
    cid, items = _bring(base, {f"{n}.txt": f"第 {n} 份\n".encode() for n in "abc"})

    def broken(*_: Any, **__: Any) -> None:
        raise OSError("injected")

    monkeypatch.setattr(routes, "archive_promoted_bundle", broken)
    status, _body = post(base, f"/v1/collections/{cid}/confirm", {"routes": dict.fromkeys(items, "personal")})
    assert status == 500
    assert not _shelf(base) & {f"source.ingest.{i['run_id']}" for i in items.values()}


def test_personal_said_while_a_release_promotes_wins(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    _, base = server
    first, one = _bring(base, {"定價.txt": NOTE, "說明.txt": GOAL}, waits=True)
    second, two = _bring(base, {"定價.txt": NOTE})
    real = routes._promote
    said: list[str] = []

    def promote(core: Any, run_id: str, scope: Any) -> Any:
        if not said:
            said.append(run_id)
            _confirm(base, second, {"定價.txt": "personal"})
        return real(core, run_id, scope)

    monkeypatch.setattr(routes, "_promote", promote)
    status, body = post(base, f"/v1/collections/{first}/release", {})
    assert status == 200 and said and body["activated"] == [one["說明.txt"]["run_id"]]
    assert _in_use(server, one["定價.txt"], two["定價.txt"], one["說明.txt"]) == [False, False, True]
    assert not _item(base, first, "定價.txt").get("activated")


def test_personal_said_while_a_release_restores_the_file_wins(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The choice is saved after the release read the choices, so only the shared lock can order the two."""
    core, base = server
    first, one = _bring(base, {"定價.txt": NOTE}, waits=True)
    second, _ = _bring(base, {"定價.txt": NOTE})
    _confirm(base, second, {"定價.txt": "personal"})
    third, _ = _bring(base, {"定價.txt": NOTE})
    _confirm(base, first, {"定價.txt": "knowledge"})
    real_restore, real_confirm = core.library.restore, core.collections.confirm
    saved = threading.Event()
    threads: list[threading.Thread] = []

    def confirm(*args: Any) -> Any:
        view = real_confirm(*args)
        saved.set()
        return view

    def restore(*args: Any, **kwargs: Any) -> Any:
        if not threads:
            threads.append(threading.Thread(target=_confirm, args=(base, third, {"定價.txt": "personal"})))
            threads[0].start()
            assert saved.wait(30)
            threads[0].join(0.5)
        return real_restore(*args, **kwargs)

    monkeypatch.setattr(core.collections, "confirm", confirm)
    monkeypatch.setattr(core.library, "restore", restore)
    _activate(base, first)
    threads[0].join(30)
    assert not threads[0].is_alive() and _in_use(server, one["定價.txt"]) == [False]
    assert not _item(base, first, "定價.txt").get("activated")

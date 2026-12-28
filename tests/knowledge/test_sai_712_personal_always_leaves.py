"""Once the person says Personal, the choice is stored and the file leaves the Library, also when something fails."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from sai.attachments.extract import FAILED
from sai.knowledge.ingestion.collection import CollectionError, CollectionService
from sai.knowledge.standing_grant import consent_id
from sai.runtime import server as runtime_server
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.routes import collections as routes
from tests.isolation import FakeVision, use_vision
from tests.knowledge.test_intake_collection import WS, build, by_path, feed, page, post, put
from tests.knowledge.test_intake_image_ocr import SEEN, png, snap
from tests.knowledge.test_intake_scanned_pdf_ocr import scanned
from tests.knowledge.test_sai_705_personal_reimport import GOAL, NOTE, OTHER, _bring, _confirm, _in_use, _item, _shelf
from tests.test_audit_corr_001 import _serve


@pytest.fixture
def server(tmp_path: Path) -> Any:
    httpd, core, url = _serve(tmp_path)
    yield core, url
    httpd.shutdown()


def _fails(_path: Path) -> Any:
    return snap(text="", status=FAILED, code="VISION_TIMEOUT")


def _never(_path: Path) -> Any:
    raise AssertionError("a file the person called Personal was sent to a model")


def _collection(svc: CollectionService, files: dict[str, bytes]) -> str:
    cid = str(svc.create(WS, "", loose_is_new=True)["id"])
    for path, data in files.items():
        svc.add_file(cid, WS, path, feed(data))
    svc.inventory(cid, WS)
    return cid


@pytest.mark.parametrize(
    ("name", "files", "tried"),
    [
        ("照片.png", {"照片.png": png()}, True),
        ("照片.png", {"照片.png": png(), "說明.txt": OTHER}, False),
        ("掃描.pdf", {"掃描.pdf": scanned(1)}, False),
    ],
    ids=["first reading failed", "beside a document", "a scan not read yet"],
)
def test_personal_on_an_unread_file_is_stored_and_it_is_never_read(
    tmp_path: Path, name: str, files: dict[str, bytes], tried: bool
) -> None:
    svc = build(tmp_path)[0]
    cid = _collection(svc, files)
    if tried:
        assert by_path(svc.read_images(cid, WS, _fails))[name]["reason"] == "vision_timeout"
    context = PersonalContextStore(persist=False)
    item = by_path(svc.confirm(cid, WS, {name: "personal"}, context))[name]
    assert (item["route"], item["route_by"]) == ("personal", "owner")
    assert [i.id for i in context.list_all(workspace_id=WS)] == [item["personal_context_id"]]

    after = by_path(svc.read_images(cid, WS, _never))[name]
    assert after["status"] == item["status"] and after["route"] == "personal"
    assert name not in {i["path"] for i in svc.knowledge_targets(cid, WS)}

    again = _collection(svc, {name: files[name]})
    assert by_path(svc.get(again, WS))[name]["kept_personal"] is True  # the import screen asks nothing for it
    after = by_path(svc.read_images(again, WS, _never))[name]
    assert after["kept_personal"] is True and after["status"] != "STAGED"
    assert svc.knowledge_targets(again, WS) == []


@pytest.mark.parametrize("batch", ["images", "pages of one scan"])
def test_personal_said_while_an_earlier_one_is_read_stops_the_next_call(tmp_path: Path, batch: str) -> None:
    svc = build(tmp_path)[0]
    data = {"a.png": png(), "b.png": png() + b" "} if batch == "images" else {"掃描.pdf": scanned(3)}
    last = list(data)[-1]
    reading, other = _collection(svc, data), _collection(svc, {last: data[last]})
    calls: list[Path] = []

    def reader(path: Path) -> Any:
        calls.append(path)
        svc.confirm(other, WS, {last: "personal"}, PersonalContextStore(persist=False))
        return snap()

    items = by_path(svc.read_images(reading, WS, reader))
    assert len(calls) == 1
    assert items[last]["kept_personal"] is True and items[last]["status"] != "STAGED"
    assert last not in {i["path"] for i in svc.knowledge_targets(reading, WS)}


@pytest.mark.parametrize("want", ["personal", "knowledge"])
def test_a_choice_for_a_figure_is_refused_and_nothing_is_stored(tmp_path: Path, want: str) -> None:
    svc = build(tmp_path)[0]
    html = page("定價", '<img src="fig.png" alt="圖">')
    cid = _collection(svc, {"定價.html": html, "fig.png": png(), "說明.txt": OTHER})
    before = svc._load(cid, WS)
    assert by_path(before)["fig.png"]["status"] == "FIGURE"
    context = PersonalContextStore(persist=False)
    with pytest.raises(CollectionError) as refused:
        svc.confirm(cid, WS, {"說明.txt": "personal", "fig.png": want}, context)
    assert (refused.value.status, refused.value.code) == (400, "figure_follows_page")
    assert svc._load(cid, WS) == before and context.list_all(workspace_id=WS) == []


def test_knowledge_on_an_unread_image_ends_an_earlier_personal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    svc = build(tmp_path)[0]
    stamps = iter(f"2026-12-01T00:00:{n:02d}+00:00" for n in range(60))
    monkeypatch.setattr("sai.knowledge.ingestion.collection._now", lambda: next(stamps))
    first = _collection(svc, {"照片.png": png()})
    svc.confirm(first, WS, {"照片.png": "personal"}, PersonalContextStore(persist=False))
    second = _collection(svc, {"照片.png": png()})
    svc.read_images(second, WS, _never)
    chosen = by_path(svc.confirm(second, WS, {"照片.png": "knowledge"}, PersonalContextStore(persist=False)))
    assert "kept_personal" not in chosen["照片.png"]
    item = by_path(svc.read_images(second, WS, lambda _path: snap()))["照片.png"]
    assert "kept_personal" not in item and [i["path"] for i in svc.knowledge_targets(second, WS)] == ["照片.png"]


@pytest.mark.parametrize("step", ["take_out", "withdraw old", "withdraw new", "archive old", "archive new", "reload"])
def test_the_same_request_again_finishes_a_withdrawal_that_failed(
    server: Any, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    """The document has an earlier version with other bytes, which leaves with it."""
    core, base = server
    _, old = _bring(base, {"f/定價.txt": GOAL, "f/其他.txt": OTHER})
    cid, new = _bring(base, {"f/定價.txt": NOTE, "f/其他.txt": OTHER})
    split = {"定價.txt": "personal", "其他.txt": "knowledge"}
    target, attr = {
        "take_out": (core.collections, "take_out_personal"),
        "withdraw": (core.library, "withdraw"),
        "archive": (routes, "archive_promoted_bundle"),
        "reload": (core.knowledge, "reload"),
    }[step.split()[0]]
    real = getattr(target, attr)
    run = {"old": old, "new": new}[step.split()[1]]["定價.txt"]["run_id"] if " " in step else ""

    def fails(*args: Any, **kwargs: Any) -> Any:
        if not run or str(args[0]).endswith(run):
            raise OSError("injected")
        return real(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(target, attr, fails)
        assert post(base, f"/v1/collections/{cid}/confirm", {"routes": split})[0] == 500
    status, body = post(base, f"/v1/collections/{cid}/confirm", {"routes": split})
    assert status == 200, body
    assert _in_use(server, old["定價.txt"], new["定價.txt"], new["其他.txt"]) == [False, False, True]
    assert not _left_on_disk(core, *(i["定價.txt"]["run_id"] for i in (old, new)))
    assert core.collections.leaving(core.workspace_id) == {}
    assert len(core.personal_context.list_all(workspace_id=core.workspace_id)) == 1


def _left_on_disk(core: Any, *runs: str) -> list[str]:
    """What a withdrawal still has to do: the shelf rows in use and the live bundles of these runs. Read from the
    stored files, because every reader already leaves out a file with the mark."""
    rows = map(json.loads, Path(core.library.file).read_text(encoding="utf-8").splitlines())
    latest = {row["source_id"]: row for row in rows if "source_id" in row}
    shelf = [sid for sid, row in latest.items() if not row.get("withdrawn")]
    live = [path.name for path in Path(core.knowledge.root).rglob("*.yaml")]
    return [name for name in shelf + live if any(run in name for run in runs)]


def test_a_repeat_that_names_fewer_files_withdraws_every_marked_file(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    cid, items = _bring(base, {"a.txt": NOTE, "b.txt": GOAL})
    runs = [items[path]["run_id"] for path in ("a.txt", "b.txt")]

    def stops(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("injected")

    split = {"a.txt": "personal", "b.txt": "personal"}
    with monkeypatch.context() as patch:
        patch.setattr(core.library, "withdraw", stops)
        assert post(base, f"/v1/collections/{cid}/confirm", {"routes": split})[0] == 500
        assert post(base, f"/v1/collections/{cid}/confirm", {"routes": {"a.txt": "personal"}})[0] == 500
    assert set(core.collections.leaving(core.workspace_id)[cid]) == {"a.txt", "b.txt"}
    assert len(_left_on_disk(core, *runs)) == 4
    assert post(base, f"/v1/collections/{cid}/confirm", {"routes": {"a.txt": "personal"}})[0] == 200
    assert _left_on_disk(core, *runs) == [] and _in_use(server, *items.values()) == [False, False]
    assert core.collections.leaving(core.workspace_id) == {}


def _start() -> Any:
    """A runtime built the way serve() builds it, on the sandbox data folder. A second one is a restart."""
    return runtime_server._build_core(prefer_mock=True)


def _active(core: Any, data: bytes) -> tuple[str, str]:
    """Imports one text the way the inventory route does. Returns the collection and its run."""
    ws = core.workspace_id
    cid = str(core.collections.create(ws, "", loose_is_new=True, consent=consent_id(core.auto_growth))["id"])
    core.collections.add_file(cid, ws, "定價.txt", feed(data))
    view = routes._on_arrival(core, cid, core.collections.inventory(cid, ws))["collection"]
    return cid, str(by_path(view)["定價.txt"]["run_id"])


def _found(core: Any) -> bool:
    """Whether chat can find the text, or the Library still lists it."""
    ws = core.workspace_id
    hits = core.assembler.knowledge_retriever.retrieve(request_text="定價的三個原則", workspace_id=ws)
    listed = {s.id for s in core.knowledge.list_sources(scope_id=ws)} - core.library.withdrawn_ids(ws)
    return bool(hits or listed)


SPLIT = {"定價.txt": "personal"}


@pytest.mark.parametrize("step", ["take_out", "withdraw", "archive", "reload", "clear the mark"])
def test_a_restart_finishes_a_withdrawal_that_nobody_repeats(monkeypatch: pytest.MonkeyPatch, step: str) -> None:
    core = _start()
    cid, run = _active(core, NOTE)
    assert _found(core)
    target, attr = {
        "take_out": (core.collections, "take_out_personal"),
        "withdraw": (core.library, "withdraw"),
        "archive": (routes, "archive_promoted_bundle"),
        "reload": (core.knowledge, "reload"),
        "clear the mark": (core.collections, "mark_left"),
    }[step]

    def stops(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("injected")

    core.collections.confirm(cid, core.workspace_id, SPLIT, core.personal_context)
    with monkeypatch.context() as patch:
        patch.setattr(target, attr, stops)
        with pytest.raises(OSError, match="injected"):
            routes._withdraw_personal(core, cid)
    for _ in range(2):
        again = _start()
        assert not _found(again) and not _left_on_disk(again, run)
        assert again.collections.leaving(again.workspace_id) == {}


def test_a_start_that_cannot_finish_one_withdrawal_finishes_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    core = _start()
    done = {}
    for data in (NOTE, GOAL):
        cid, run = _active(core, data)
        core.collections.confirm(cid, core.workspace_id, SPLIT, core.personal_context)
        done[cid] = run
    stuck, other = sorted(done)
    real = CollectionService.take_out_personal

    def take_out(self: CollectionService, cid: str, *args: Any) -> Any:
        if cid == stuck:
            raise OSError("injected")
        return real(self, cid, *args)

    with monkeypatch.context() as patch:
        patch.setattr(CollectionService, "take_out_personal", take_out)
        half = _start()
    assert not _found(half) and list(half.collections.leaving(half.workspace_id)) == [stuck]
    assert _left_on_disk(half, done[stuck]) and not _left_on_disk(half, done[other])
    assert not _left_on_disk(_start(), *done.values())


def test_a_later_knowledge_wins_over_an_unfinished_withdrawal(monkeypatch: pytest.MonkeyPatch) -> None:
    stamps = iter(f"2026-12-01T00:00:{n:02d}+00:00" for n in range(60))
    monkeypatch.setattr("sai.knowledge.ingestion.collection._now", lambda: next(stamps))
    core = _start()
    cid, _run = _active(core, NOTE)
    core.collections.confirm(cid, core.workspace_id, SPLIT, core.personal_context)
    later, _copy = _active(core, NOTE)
    core.collections.confirm(later, core.workspace_id, {"定價.txt": "knowledge"}, core.personal_context)
    again = _start()
    assert _found(again) and again.collections.leaving(again.workspace_id) == {}


def test_a_start_finishes_a_choice_stored_before_the_mark_existed() -> None:
    core = _start()
    cid, run = _active(core, NOTE)
    core.collections.confirm(cid, core.workspace_id, SPLIT, core.personal_context)
    path = core.collections._state_path(cid)
    old = json.loads(path.read_text(encoding="utf-8"))
    del old["leaving"]
    path.write_text(json.dumps(old), encoding="utf-8")
    again = _start()
    assert not _found(again) and not _left_on_disk(again, run)
    assert "leaving" not in json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("split", [{}, {"定價.txt": "knowledge"}])
def test_a_start_does_not_touch_a_file_that_nobody_called_personal(split: dict[str, str]) -> None:
    core = _start()
    cid, run = _active(core, NOTE)
    if split:
        core.collections.confirm(cid, core.workspace_id, split, core.personal_context)
    path = core.collections._state_path(cid)
    before = path.read_bytes()
    again = _start()
    assert _found(again) and len(_left_on_disk(again, run)) == 2 and path.read_bytes() == before


def test_a_start_does_not_mark_a_file_that_only_sai_proposed_as_personal() -> None:
    core = _start()
    cid, run = _active(core, NOTE)
    path = core.collections._state_path(cid)
    state = json.loads(path.read_text(encoding="utf-8"))
    for item in state["items"]:
        item.update(route="personal", route_by="sai")
    path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    before = path.read_bytes()
    again = _start()
    assert _found(again) and len(_left_on_disk(again, run)) == 2 and path.read_bytes() == before


@pytest.mark.parametrize("split", [{}, {"定價.txt": "knowledge"}, {"定價.txt": "personal", "說明.txt": "personal"}])
def test_another_split_after_the_first_is_still_refused(server: Any, split: dict[str, str]) -> None:
    _, base = server
    cid, items = _bring(base, {"定價.txt": NOTE, "說明.txt": GOAL})
    _confirm(base, cid, {"定價.txt": "personal"})
    status, body = post(base, f"/v1/collections/{cid}/confirm", {"routes": split})
    assert (status, body["error"]) == (409, "triage_confirmed")
    assert _in_use(server, items["定價.txt"], items["說明.txt"]) == [False, True]


def test_the_same_request_after_a_later_knowledge_takes_nothing_out(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, base = server
    stamps = iter(f"2026-12-01T00:00:{n:02d}+00:00" for n in range(60))
    monkeypatch.setattr("sai.knowledge.ingestion.collection._now", lambda: next(stamps))
    first, _ = _bring(base, {"定價.txt": NOTE})
    _confirm(base, first, {"定價.txt": "personal"})
    second, items = _bring(base, {"定價.txt": NOTE})
    _confirm(base, second, {"定價.txt": "knowledge"})
    assert post(base, f"/v1/collections/{second}/activate", {})[1]["activated"] == [items["定價.txt"]["run_id"]]
    _confirm(base, first, {"定價.txt": "personal"})
    assert _in_use(server, items["定價.txt"]) == [True]


def test_a_later_knowledge_keeps_the_earlier_version_of_an_unfinished_withdrawal(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    stamps = iter(f"2026-12-01T00:00:{n:02d}+00:00" for n in range(60))
    monkeypatch.setattr("sai.knowledge.ingestion.collection._now", lambda: next(stamps))
    _, old = _bring(base, {"f/定價.txt": GOAL, "f/其他.txt": OTHER})
    cid, new = _bring(base, {"f/定價.txt": NOTE, "f/其他.txt": OTHER})

    def stops(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("injected")

    with monkeypatch.context() as patch:
        patch.setattr(core.library, "withdraw", stops)
        assert post(base, f"/v1/collections/{cid}/confirm", {"routes": SPLIT})[0] == 500
    assert _in_use(server, old["定價.txt"], new["定價.txt"]) == [False, False]
    later, _ = _bring(base, {"定價.txt": NOTE})
    _confirm(base, later, {"定價.txt": "knowledge"})
    routes.finish_withdrawals(core)
    assert _in_use(server, old["定價.txt"], new["定價.txt"]) == [True, True]
    assert core.collections.leaving(core.workspace_id) == {}


def _image(base: str) -> tuple[str, list[dict[str, str]]]:
    cid = post(base, "/v1/collections", {"name": "", "loose_is_new": True})[1]["collection"]["id"]
    assert put(base, cid, "照片.png", png())[0] == 201
    return cid, post(base, f"/v1/collections/{cid}/inventory", {})[1]["collection"]["vision_routes"]


@pytest.mark.parametrize("moment", ["during the reading", "between the reading and the save"])
def test_personal_said_while_the_image_is_read_wins(server: Any, monkeypatch: pytest.MonkeyPatch, moment: str) -> None:
    core, base = server
    use_vision(core, FakeVision(reply=SEEN))
    reading, vision_routes = _image(base)
    other, _ = _image(base)
    before = _shelf(base)
    target, attr = {
        "during the reading": (core.router.providers["fakevis"], "generate"),
        "between the reading and the save": (core.collections, "_stage"),
    }[moment]
    real = getattr(target, attr)

    def says_personal(*args: Any, **kwargs: Any) -> Any:
        out = real(*args, **kwargs)
        _confirm(base, other, {"照片.png": "personal"})
        return out

    monkeypatch.setattr(target, attr, says_personal)
    status, body = post(base, f"/v1/collections/{reading}/read-images", {"vision_consent": vision_routes})
    assert status == 200, body
    item = _item(base, reading, "照片.png")
    assert item["status"] == "STAGED" and not item.get("activated") and item["kept_personal"] is True
    assert _shelf(base) == before


def test_bytes_called_personal_in_another_import_are_not_sent(server: Any) -> None:
    core, base = server
    vision = FakeVision(reply=SEEN)
    use_vision(core, vision)
    other, _ = _image(base)
    waiting, vision_routes = _image(base)
    _confirm(base, other, {"照片.png": "personal"})
    later, _ = _image(base)
    assert _item(base, later, "照片.png")["kept_personal"] is True
    for cid in (waiting, later):
        status, body = post(base, f"/v1/collections/{cid}/read-images", {"vision_consent": vision_routes})
        assert status == 200 and by_path(body["collection"])["照片.png"]["kept_personal"] is True, body
    assert vision.calls == []


def test_personal_said_as_soon_as_the_read_image_is_saved_wins(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The choice waits for the service lock, so it must find the run that the reading just saved."""
    core, base = server
    use_vision(core, FakeVision(reply=SEEN))
    reading, vision_routes = _image(base)
    other, _ = _image(base)
    before, real, threads = _shelf(base), core.library.on_staged, []

    def on_staged(*args: Any, **kwargs: Any) -> Any:
        threads.append(threading.Thread(target=_confirm, args=(base, other, {"照片.png": "personal"})))
        threads[0].start()
        threads[0].join(0.5)
        return real(*args, **kwargs)

    monkeypatch.setattr(core.library, "on_staged", on_staged)
    status, body = post(base, f"/v1/collections/{reading}/read-images", {"vision_consent": vision_routes})
    assert status == 200 and len(threads) == 1, body
    threads[0].join(30)
    assert not threads[0].is_alive() and _shelf(base) == before
    assert _in_use(server, _item(base, reading, "照片.png")) == [False]


def test_a_stop_before_the_read_image_is_saved_leaves_nothing_on_the_shelf(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    use_vision(core, FakeVision(reply=SEEN))
    reading, vision_routes = _image(base)
    other, _ = _image(base)
    before, svc = _shelf(base), core.collections

    def stops(*_: Any) -> None:
        raise OSError("injected")

    with monkeypatch.context() as patch:
        patch.setattr(svc, "_save", stops)
        assert post(base, f"/v1/collections/{reading}/read-images", {"vision_consent": vision_routes})[0] == 500
    assert _shelf(base) == before
    _confirm(base, other, {"照片.png": "personal"})
    assert post(base, f"/v1/collections/{reading}/read-images", {"vision_consent": vision_routes})[0] == 200
    assert _item(base, reading, "照片.png")["kept_personal"] is True and _shelf(base) == before

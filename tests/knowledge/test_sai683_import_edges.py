"""An import whose activation fails keeps its files and says so, and a busy collection file is named and stops only the
imports it can matter to."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge.ingestion import stored
from sai.knowledge.ingestion.collection import CollectionError
from sai.knowledge.workspace_store import WorkspaceKnowledgeError
from sai.runtime.routes import collections as routes
from tests.knowledge.test_instagram_import import make_zip
from tests.knowledge.test_intake_collection import by_path, feed, post, put
from tests.knowledge.test_sai_705_personal_reimport import GOAL, NOTE, OTHER
from tests.knowledge.test_sai_712_personal_always_leaves import _active, _start
from tests.test_audit_corr_001 import _serve


def _held_by_another_program(patch: pytest.MonkeyPatch, *held: Path) -> None:
    real = Path.read_text

    def read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        if self in held:
            raise PermissionError(13, "held by another program", str(self))
        return real(self, *args, **kwargs)

    patch.setattr(Path, "read_text", read_text)


ELSEWHERE = "workspace.other"


@pytest.fixture
def server(tmp_path: Path) -> Any:
    httpd, core, url = _serve(tmp_path)
    yield core, url
    httpd.shutdown()


def _uploaded(base: str, files: dict[str, bytes]) -> str:
    cid = str(post(base, "/v1/collections", {"name": "", "loose_is_new": True})[1]["collection"]["id"])
    for path, data in files.items():
        assert put(base, cid, path, data)[0] == 201
    return cid


def test_an_import_whose_activation_breaks_keeps_its_files_and_says_so(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _core, base = server
    cid = _uploaded(base, {"定價.txt": NOTE})

    def broken(*_args: Any) -> Any:
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(routes, "_promote", broken)
        status, body = post(base, f"/v1/collections/{cid}/inventory", {})
    assert status == 200 and body["activation_error"]["error"] == "activation_failed", body
    assert body["activation_error"]["failed"] == [{"path": "定價.txt", "error": "disk full"}]
    item = by_path(body["collection"])["定價.txt"]
    assert item["status"] == "STAGED" and not item.get("activated")

    status, body = post(base, f"/v1/collections/{cid}/inventory", {})
    assert status == 200 and "activation_error" not in body
    assert by_path(body["collection"])["定價.txt"]["activated"] is True


def test_an_import_names_each_file_it_could_not_activate(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    _core, base = server
    cid = _uploaded(base, {"定價.txt": NOTE, "其他.txt": OTHER})
    real = routes._promote
    refused: list[str] = []

    def one_refused(core: Any, run_id: str, scope: Any) -> Any:
        if not refused:
            refused.append(run_id)
            raise WorkspaceKnowledgeError("bundle_invalid")
        return real(core, run_id, scope)

    monkeypatch.setattr(routes, "_promote", one_refused)
    status, body = post(base, f"/v1/collections/{cid}/inventory", {})
    assert status == 200, body
    items = body["collection"]["items"]
    (path,) = [i["path"] for i in items if i["run_id"] == refused[0]]
    assert body["activation_error"] == {
        "error": "activation_failed",
        "failed": [{"path": path, "error": "bundle_invalid"}],
    }
    assert [i["path"] for i in items if i.get("activated")] == [i["path"] for i in items if i["path"] != path]


@pytest.mark.parametrize(("step", "during"), [("inventory", "_on_arrival"), ("release", "_imported")])
def test_a_short_hold_of_the_shelf_log_while_an_import_is_activated_is_a_failed_activation(
    server: Any, monkeypatch: pytest.MonkeyPatch, step: str, during: str
) -> None:
    core, base = server
    log, ws = core.library.file, core.workspace_id
    activate, real = getattr(routes, during), Path.read_bytes
    here: list[int] = []
    reads, held = 0, 0

    def activation(*args: Any) -> Any:
        here.append(threading.get_ident())
        try:
            return activate(*args)
        finally:
            here.clear()

    def read_bytes(self: Path) -> bytes:
        nonlocal reads
        if self == log and threading.get_ident() in here:
            reads += 1
            if reads == held:
                raise PermissionError(13, "held by another program", str(self))
        return real(self)

    monkeypatch.setattr(routes, during, activation)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    ended: list[bool] = []
    monkeypatch.setattr(core, "note_job", lambda _kind, ok, *_args: ended.append(ok))
    failures = 0
    while reads == held:
        reads, held = 0, held + 1
        ended.clear()
        cid = str(core.collections.create(ws, "", loose_is_new=True)["id"])
        core.collections.add_file(cid, ws, "定價.txt", feed(NOTE + str(held).encode()))
        status, body = post(base, f"/v1/collections/{cid}/{step}", {})
        said = body.get("activation_error") or body.get("failed") or body.get("error")
        failures += bool(said)
        if step == "inventory":
            assert status == 200 and (not said or said["error"] == "activation_failed"), (held, body)
        else:
            assert said == "collection_busy" if status == 503 else status == 200, (held, body)
        assert said or by_path(body["collection"])["定價.txt"]["activated"] is True, held
        # No job has started while the targets are still looked up.
        assert ended == [not said] or (step == "inventory" and said and not ended), (held, body)
    assert held > 10 and failures > 10 and not said, "the last round meets no hold"


def test_a_busy_import_record_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    core = _start()
    cid, _run = _active(core, NOTE)
    with monkeypatch.context() as held:
        _held_by_another_program(held, core.collections._state_path(cid))
        core = _start()
        with pytest.raises(CollectionError) as refused:
            _active(core, GOAL)
        with pytest.raises(CollectionError) as read:
            core.collections.get(cid, core.workspace_id)
    for busy in (refused.value, read.value):
        assert busy.status == 503
        assert busy.payload() == {
            "ok": False,
            "error": "collection_busy",
            "file": f"{cid}.json",
            "files": [f"{cid}.json"],
            "message": f"another program is using Sai's file {cid}.json; try again",
        }


def test_every_busy_import_record_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    core = _start()
    cids = sorted(_active(core, note)[0] for note in (NOTE, OTHER))
    _held_by_another_program(monkeypatch, *map(core.collections._state_path, cids))
    with pytest.raises(CollectionError) as refused:
        _active(_start(), GOAL)
    assert refused.value.code == "collection_busy"
    assert refused.value.payload().get("files") == [f"{cid}.json" for cid in cids]


@pytest.mark.parametrize("own_known", [True, False], ids=["own-read-before", "own-never-read"])
def test_a_held_import_names_its_own_record_and_the_others(monkeypatch: pytest.MonkeyPatch, own_known: bool) -> None:
    core = _start()
    others = sorted(_active(core, note)[0] for note in (NOTE, OTHER))
    foreign = _brought(core, ELSEWHERE, "目標.txt", GOAL)
    ws = core.workspace_id
    own = str(core.collections.create(ws, "", loose_is_new=True)["id"])
    core.collections.add_file(own, ws, "目標.txt", feed(GOAL))
    record = core.collections._state_path
    _held_by_another_program(monkeypatch, *map(record, (*others, foreign)))
    if own_known:
        core = _start()
    _held_by_another_program(monkeypatch, record(own))
    if not own_known:
        core = _start()
    for step in (
        lambda: core.collections.add_file(own, ws, "instagram.zip", feed(make_zip()), source="instagram"),
        lambda: core.collections.add_file(own, ws, "其他.txt", feed(OTHER)),
        lambda: core.collections.inventory(own, ws),
    ):
        with pytest.raises(CollectionError) as refused:
            step()
        assert refused.value.payload().get("files") == [f"{cid}.json" for cid in (own, *others)]
    with pytest.raises(CollectionError) as read:
        core.collections.get(own, ws)
    assert read.value.payload().get("files") == [f"{own}.json"]


def _brought(core: Any, workspace: str, path: str, data: bytes) -> str:
    cid = str(core.collections.create(workspace, "", loose_is_new=True)["id"])
    core.collections.add_file(cid, workspace, path, feed(data))
    core.collections.inventory(cid, workspace)
    return cid


def test_a_busy_import_record_stops_no_other_workspace(monkeypatch: pytest.MonkeyPatch) -> None:
    core = _start()
    cid = _brought(core, ELSEWHERE, "定價.txt", NOTE)
    with monkeypatch.context() as held:
        _held_by_another_program(held, core.collections._state_path(cid))
        core = _start()
        assert _active(core, GOAL)[1]
        with pytest.raises(CollectionError) as refused:
            _brought(core, ELSEWHERE, "目標.txt", GOAL)
    assert refused.value.code == "collection_busy"


def test_a_busy_record_that_no_read_got_through_since_the_upgrade_stops_every_workspace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing on disk says whose it is, and a Personal choice in it would be missed."""
    core = _start()
    monkeypatch.setattr(stored, "new_collection_id", lambda _ws: "col_0123456789abcdef0123")
    cid = _brought(core, ELSEWHERE, "表格.xyz", b"unknown type")
    for name in core.collections._state_path(cid).parent.glob(f"{cid}.w*"):
        name.unlink()
    with monkeypatch.context() as held:
        _held_by_another_program(held, core.collections._state_path(cid))
        core = _start()
        with pytest.raises(CollectionError) as refused:
            core.collections._kept.choices(core.workspace_id)
    assert refused.value.code == "collection_busy"


def test_only_a_collection_that_is_not_a_library_import_waits_for_its_release(server: Any) -> None:
    core, base = server
    arrived = _uploaded(base, {"定價.txt": NOTE, "我的計畫.txt": GOAL, "亂碼.txt": ("�" * 400 + "\n").encode()})
    assert post(base, f"/v1/collections/{arrived}/inventory", {})[0] == 200
    older = str(post(base, "/v1/collections", {"name": "c"})[1]["collection"]["id"])
    assert put(base, older, "其他.txt", OTHER)[0] == 201
    assert post(base, f"/v1/collections/{older}/inventory", {})[0] == 200
    waits = {row["title"] for row in core.library.list_sources() if not row["active"]}
    assert waits == {"其他"}

"""A collection file that cannot be read is named in the Library, blocks no other Workspace, and costs nothing that
comes back only by a restart."""

from __future__ import annotations

import json
import random
from itertools import combinations
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge.ingestion import stored
from sai.knowledge.ingestion.collection import CollectionError
from sai.knowledge.standing_grant import consent_id
from sai.runtime.routes import collections as routes
from tests.knowledge.test_auto_growth import Model, drain, turn_on, use
from tests.knowledge.test_intake_collection import feed, post, put
from tests.knowledge.test_lib_grant_chain_001 import _router
from tests.knowledge.test_sai683_import_edges import ELSEWHERE, _brought, _held_by_another_program
from tests.knowledge.test_sai_705_personal_reimport import GOAL, NOTE, OTHER
from tests.knowledge.test_sai_712_no_reader_serves_a_leaving_file import _in_reach
from tests.knowledge.test_sai_712_personal_always_leaves import _active, _start
from tests.test_audit_corr_001 import _serve
from tests.test_runtime_chat_003a import http

PERSONAL = {"定價.txt": "personal"}


def _sid(run: str) -> str:
    return f"source.ingest.{run}"


def _path(core: Any, cid: str) -> Path:
    return Path(core.collections._state_path(cid))


def _forget(core: Any) -> None:
    """What a start leaves in memory: nothing read yet."""
    core.collections._kept._kept.clear()
    core.collections._kept._ids = None
    core.collections._kept._leaving.clear()


@pytest.mark.parametrize("fault", ["held", "broken"])
def test_the_library_names_the_file_until_it_can_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    httpd, core, base = _serve(tmp_path)
    try:
        cid, run = _active(core, NOTE)
        elsewhere = _brought(core, ELSEWHERE, "目標.txt", GOAL)
        path, whole = _path(core, cid), _path(core, cid).read_bytes()
        _forget(core)
        _path(core, elsewhere).write_bytes(b"\0")
        with monkeypatch.context() as held:
            if fault == "held":
                _held_by_another_program(held, path)
            else:
                path.write_bytes(b"\0" * len(whole))
            during = http("GET", f"{base}/v1/library")[1]
        path.write_bytes(whole)
        after = http("GET", f"{base}/v1/library")[1]
    finally:
        httpd.shutdown()
    assert during["unread_files"] == [f"{cid}.json"] and _sid(run) not in str(during["groups"])
    assert after["unread_files"] == [] and _sid(run) in str(after["groups"])


def test_the_text_route_refuses_a_held_or_deleted_original(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    httpd, core, base = _serve(tmp_path)
    try:
        (held_id, copy), (_cid, run) = _active(core, NOTE), _active(core, NOTE)

        def answer(of: str) -> tuple[int, str | None]:
            status, body = http("GET", f"{base}/v1/library/sources/{_sid(of)}/text")
            return status, body.get("text", body.get("error"))

        before = answer(copy)
        _forget(core)
        with monkeypatch.context() as held:
            _held_by_another_program(held, _path(core, held_id))
            during = answer(copy)
            shown = answer(run)
            core.library.delete(_sid(run))
        after = [answer(copy), answer(run)]
    finally:
        httpd.shutdown()
    assert before == shown == (200, NOTE.decode())
    assert [during, *after] == [(404, "not_found")] * 3


def test_a_held_file_of_another_workspace_that_staged_nothing_stops_no_import_here(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    core = _start()
    cid = _brought(core, ELSEWHERE, "表格.xyz", b"unknown type")
    with monkeypatch.context() as held:
        _held_by_another_program(held, _path(core, cid))
        core = _start()
        assert _active(core, GOAL)[1]
        with pytest.raises(CollectionError) as refused:
            _brought(core, ELSEWHERE, "目標.txt", GOAL)
    assert refused.value.payload()["file"] == f"{cid}.json"


def _with_queue(core: Any) -> Any:
    router = _router()
    router.providers["qwen"] = Model("qwen", "qwen-a")
    use(core, router)
    core.growth.enabled = True
    core.auto_growth._queue_organize = lambda: None
    return router.providers["qwen"]


def _queue_states(core: Any, run: str) -> list[str]:
    return [i["state"] for i in core.auto_growth.queue().items.values() if i["source_id"] == _sid(run)]


def test_background_refining_waits_for_the_file_and_then_starts_by_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    httpd, core, base = _serve(tmp_path)
    try:
        model = _with_queue(core)
        turn_on(base)
        cid, run = _active(core, NOTE)
        _other, ready = _active(core, OTHER)
        _forget(core)
        with monkeypatch.context() as held:
            _held_by_another_program(held, _path(core, cid))
            drain(core)
            assert _queue_states(core, run) == ["pending", "pending"]
            assert _queue_states(core, ready) == ["done", "done"]
        asked = len(model.calls)
        drain(core)
    finally:
        httpd.shutdown()
        core.auto_growth.release()
    assert _queue_states(core, run) == ["done", "done"] and len(model.calls) > asked


def _copies(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def _exporting(core: Any, folder: Path) -> Any:
    export = core.library.archive_export
    export.update(enabled=True, path=str(folder))
    return export


def test_a_sync_keeps_the_copies_of_documents_whose_file_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = _start()
    held_id, _run = _active(core, NOTE)
    _active(core, OTHER)
    _exporting(core, tmp_path / "copy")
    before = _copies(tmp_path / "copy")
    assert sorted(before.values()) == sorted([NOTE, OTHER])
    with monkeypatch.context() as held:
        _held_by_another_program(held, _path(core, held_id))
        core = _start()
        export = core.library.archive_export
        export.sync()
        assert _copies(tmp_path / "copy") == before and export.status()["blocked"] == []
    export.sync()
    assert _copies(tmp_path / "copy") == before


@pytest.mark.parametrize("held_is", [0, 1], ids=["first", "second"])
def test_the_copy_of_a_file_called_personal_leaves_although_its_collection_file_is_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, held_is: int
) -> None:
    """The same bytes sit in two collections. The one that is held cannot say that its copy leaves too. The folder
    has one copy, of the first."""
    core = _start()
    twins = [_active(core, NOTE)[0] for _ in range(2)]
    held_id, said = twins[held_is], twins[1 - held_is]
    _exporting(core, tmp_path / "copy")
    assert list(_copies(tmp_path / "copy").values()) == [NOTE]
    with monkeypatch.context() as held:
        _held_by_another_program(held, _path(core, held_id))
        core = _start()
        core.collections.confirm(said, core.workspace_id, PERSONAL, core.personal_context)
        core.library.archive_export.sync()
        assert _copies(tmp_path / "copy") == {}


def test_a_leaving_file_leaves_the_folder_once_its_collection_file_is_readable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = _start()
    cid, _run = _active(core, NOTE)
    _exporting(core, tmp_path / "copy")
    core.collections.confirm(cid, core.workspace_id, PERSONAL, core.personal_context)
    asked: list[bool] = []
    with monkeypatch.context() as held:
        _held_by_another_program(held, _path(core, cid))
        core = _start()
        monkeypatch.setattr(core.library.archive_export, "request_sync", lambda **k: asked.append(k["library_changed"]))
        assert _in_reach(core) == (set(), set()) and asked == []
    assert _in_reach(core) == (set(), set()) and asked == [True]
    core.library.archive_export.sync()
    assert _copies(tmp_path / "copy") == {}


def test_a_copy_that_was_deleted_leaves_the_folder_although_its_collection_file_is_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = _start()
    held_id, run = _active(core, NOTE)
    _exporting(core, tmp_path / "copy")
    core.library._append(_sid(run), by="owner", reason="deleted", withdrawn=True)
    with monkeypatch.context() as held:
        _held_by_another_program(held, _path(core, held_id))
        core = _start()
        core.library.archive_export.sync()
        assert _copies(tmp_path / "copy") == {}


def test_a_new_file_does_not_take_the_folder_path_of_a_copy_that_stays(tmp_path: Path) -> None:
    """A broken record stops no import, so a file of the same name can arrive while the copy waits."""
    core = _start()
    broken, _run = _active(core, NOTE)
    _exporting(core, tmp_path / "copy")
    before = _copies(tmp_path / "copy")
    _path(core, broken).write_bytes(b"\0")
    core = _start()
    _active(core, GOAL)
    core.library.archive_export.sync()
    after = _copies(tmp_path / "copy")
    assert before.items() <= after.items() and sorted(after.values()) == sorted([NOTE, GOAL])


def test_an_import_that_reads_the_file_first_asks_for_the_folder_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = _start()
    cid, _run = _active(core, NOTE)
    with monkeypatch.context() as held:
        _held_by_another_program(held, _path(core, cid))
        core = _start()
        _in_reach(core)
    asked: list[bool] = []
    monkeypatch.setattr(core.library.archive_export, "request_sync", lambda **k: asked.append(k["library_changed"]))
    core.collections._kept.choices(core.workspace_id)
    core.collections._kept.choices(core.workspace_id)
    assert asked == [True]


def _version(core: Any, data: bytes, path: str = "書/定價.txt") -> tuple[str, str]:
    """An import of the same uploaded path is the next version of one document."""
    svc, ws = core.collections, core.workspace_id
    cid = str(svc.create(ws, "", loose_is_new=True, consent=consent_id(core.auto_growth))["id"])
    svc.add_file(cid, ws, path, feed(data))
    svc.inventory(cid, ws)
    return cid, str(routes._activate_collection(core, cid, svc.knowledge_targets(cid, ws))["activated"][0])


def _unlinked_twin(core: Any, monkeypatch: pytest.MonkeyPatch, first: str) -> tuple[str, str]:
    """An import cannot read the first copy, so nothing on disk links the two."""
    with monkeypatch.context() as held:
        _held_by_another_program(held, _path(core, first))
        return _active(core, NOTE)


@pytest.mark.parametrize("taken", ["deleted", "personal"])
@pytest.mark.parametrize(
    "held_is", ["copy", "original", "unlinked copy", "older version", "newer version", "older version of a shown copy"]
)
def test_what_the_person_took_away_is_not_sent_or_shown_when_the_lock_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, taken: str, held_is: str
) -> None:
    httpd, core, base = _serve(tmp_path)
    try:
        model = _with_queue(core)
        turn_on(base)
        if "version" in held_is:
            first, second = _version(core, NOTE), _version(core, NOTE + b"more\n")
            if held_is == "older version of a shown copy":
                _active(core, NOTE)
        else:
            first = _active(core, NOTE)
            second = _unlinked_twin(core, monkeypatch, first[0]) if held_is == "unlinked copy" else _active(core, NOTE)
        hidden, shown = (second, first) if held_is in ("copy", "newer version") else (first, second)
        assert _queue_states(core, hidden[1]) == ["pending", "pending"]
        _forget(core)
        with monkeypatch.context() as held:
            _held_by_another_program(held, _path(core, hidden[0]))
            if taken == "deleted":
                assert _sid(hidden[1]) in core.library.delete(_sid(shown[1]))["deleted"]
            else:
                core.collections.confirm(shown[0], core.workspace_id, PERSONAL, core.personal_context)
                routes._withdraw_personal(core, shown[0])
            drain(core)
        assert _in_reach(core)[1] == set() and http("GET", f"{base}/v1/library")[1]["unread_files"] == []
        drain(core)
    finally:
        httpd.shutdown()
        core.auto_growth.release()
    assert model.calls == []


def test_a_withdrawn_copy_without_a_link_stays_out_of_the_document_while_another_file_is_held(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A copy in use belongs to the document, also while a file is held. One that is withdrawn does not come back in."""
    core = _start()
    first, run = _active(core, NOTE)
    twin = _unlinked_twin(core, monkeypatch, first)[1]
    held_id, hidden = _version(core, OTHER, "書/別的.txt")
    _forget(core)
    with monkeypatch.context() as held:
        _held_by_another_program(held, _path(core, held_id))
        assert set(core.library.hidden_rows()) == {_sid(hidden)}
        assert core.library._linked_ids(_sid(run)) == [_sid(run), _sid(twin)]
        assert set(core.library.whole_document(_sid(run))) == {_sid(run), _sid(twin)}
        core.library.withdraw(_sid(twin), reason="deleted")
        assert core.library._linked_ids(_sid(run)) == [_sid(run)]


def test_the_document_under_a_lock_is_the_document_with_nothing_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Versions, copies, copies of versions and restored versions, with one or two of four files held."""
    rnd, core = random.Random(1), _start()
    compared, too_much, too_little = 0, [], []
    for case in range(14):
        paths, texts = ["目標.txt", f"書{case}/甲.txt", f"書{case}/乙.txt"], [NOTE, GOAL, OTHER]
        steps = [(rnd.choice(paths), rnd.choice(texts) + f"{case}\n".encode()) for _ in range(4)]
        made = [_version(core, data, path) for path, data in steps]
        unlocked = [set(core.library.document_ids(_sid(run))) for _cid, run in made]
        for held_ones in [*combinations(range(4), 1), *combinations(range(4), 2)]:
            _forget(core)
            with monkeypatch.context() as held:
                for i in held_ones:
                    _held_by_another_program(held, _path(core, made[i][0]))
                for shown in set(range(4)).difference(held_ones):
                    found = set(core.library.whole_document(_sid(made[shown][1])))
                    compared += 1
                    too_much += [(steps, held_ones, shown)] * bool(found - unlocked[shown])
                    too_little += [(steps, held_ones, shown)] * bool(unlocked[shown] - found)
    assert (compared, len(too_much), len(too_little)) == (336, 0, 0), (too_much[:2], too_little[:2])


@pytest.mark.parametrize("locked", [False, True], ids=["nothing held", "held"])
def test_the_delete_question_counts_what_the_delete_removes(monkeypatch: pytest.MonkeyPatch, locked: bool) -> None:
    core = _start()
    older, newer, copy = _version(core, NOTE), _version(core, NOTE + b"more\n"), _active(core, NOTE)
    _forget(core)
    with monkeypatch.context() as held:
        if locked:
            _held_by_another_program(held, _path(core, older[0]))
        asked = core.library.delete_impact(_sid(newer[1]))["ids"]
        core.library.delete(_sid(newer[1]))
    removed = _start().library.withdrawn_ids(core.workspace_id)
    assert len(asked) == 3 and set(asked) == removed == {_sid(run) for _cid, run in (older, newer, copy)}


def test_a_start_finishes_the_withdrawal_that_waited_for_the_file(monkeypatch: pytest.MonkeyPatch) -> None:
    core = _start()
    (held_id, version), (said, _run) = _version(core, NOTE), _version(core, NOTE + b"more\n")
    with monkeypatch.context() as held:
        _held_by_another_program(held, _path(core, held_id))
        core = _start()
        core.collections.confirm(said, core.workspace_id, PERSONAL, core.personal_context)
        routes._withdraw_personal(core, said)
        assert list(core.collections.leaving(core.workspace_id)) == [said]
    core = _start()
    routes.finish_withdrawals(core)
    assert core.collections.leaving(core.workspace_id) == {} and _sid(version) in core.library.withdrawn_ids(
        core.workspace_id
    )
    assert [i["activated"] for i in core.collections.get(held_id, core.workspace_id)["items"]] == [False]


def test_a_version_called_knowledge_in_the_held_file_comes_back(monkeypatch: pytest.MonkeyPatch) -> None:
    core = _start()
    (held_id, version), (said, _run) = _version(core, NOTE), _version(core, NOTE + b"more\n")
    core.collections.confirm(held_id, core.workspace_id, {"定價.txt": "knowledge"}, core.personal_context)
    with monkeypatch.context() as held:
        _held_by_another_program(held, _path(core, held_id))
        core = _start()
        core.collections.confirm(said, core.workspace_id, PERSONAL, core.personal_context)
        routes._withdraw_personal(core, said)
        assert _in_reach(core)[1] == set()
    assert _in_reach(core)[1] == {_sid(version)}


def test_deleting_a_document_that_the_held_file_hides_says_that_it_was_not_deleted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    httpd, core, base = _serve(tmp_path)
    try:
        cid, run = _active(core, NOTE)
        url = f"{base}/v1/library/sources/{_sid(run)}/delete"
        _forget(core)
        with monkeypatch.context() as held:
            _held_by_another_program(held, _path(core, cid))
            answers = [http("GET", url), post(base, url.removeprefix(base), {"confirm": True})]
        assert [(status, body["error"], body["file"]) for status, body in answers] == [
            (503, "collection_busy", f"{cid}.json")
        ] * 2
        assert http("GET", url)[1]["already_deleted"] is False
    finally:
        httpd.shutdown()


OLDER_ID = "col_0123456789abcdef0123"


def _names(core: Any) -> list[str]:
    return sorted(path.name for path in _path(core, OLDER_ID).parent.glob(f"{OLDER_ID}.w*"))


def _moved(core: Any, workspace: str) -> None:
    path = _path(core, OLDER_ID)
    path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | {"workspace_id": workspace}), "utf-8")


def test_an_older_file_of_another_workspace_stops_no_import_here_and_is_not_named_here(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stored, "new_collection_id", lambda _ws: OLDER_ID)
    httpd, core, base = _serve(tmp_path)
    try:
        _brought(core, ELSEWHERE, "表格.xyz", b"unknown type")
        monkeypatch.undo()
        _forget(core)
        with monkeypatch.context() as held:
            _held_by_another_program(held, _path(core, OLDER_ID))
            assert http("GET", f"{base}/v1/library")[1]["unread_files"] == []
            assert core.collections.unread(ELSEWHERE).ids == [OLDER_ID]
            mine = post(base, "/v1/collections", {"name": "", "loose_is_new": True})[1]["collection"]["id"]
            assert put(base, mine, "目標.txt", GOAL)[0] == 201
            assert post(base, f"/v1/collections/{mine}/inventory", {})[0] == 200
            with pytest.raises(CollectionError):
                core.collections._kept.choices(ELSEWHERE)
    finally:
        httpd.shutdown()


def test_the_name_beside_an_older_file_follows_its_workspace(monkeypatch: pytest.MonkeyPatch) -> None:
    core = _start()
    with monkeypatch.context() as patch:
        patch.setattr(stored, "new_collection_id", lambda _ws: OLDER_ID)
        _brought(core, ELSEWHERE, "表格.xyz", b"unknown type")
    elsewhere = _names(core)
    assert len(elsewhere) == 1
    (_path(core, OLDER_ID).parent / elsewhere[0]).unlink()
    for _ in range(2):
        core = _start()
        core.collections._kept.of(core.workspace_id)
        assert _names(core) == elsewhere
    _moved(core, core.workspace_id)
    core = _start()
    core.collections._kept.of(core.workspace_id)
    here = _names(core)
    assert len(here) == 1 and here != elsewhere
    _forget(core)
    with monkeypatch.context() as held:
        _held_by_another_program(held, _path(core, OLDER_ID))
        assert core.collections.unread(core.workspace_id).ids == [OLDER_ID]
        assert core.collections.unread(ELSEWHERE).ids == []


def test_a_name_that_cannot_be_written_stops_no_read_and_is_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    core = _start()
    with monkeypatch.context() as patch:
        patch.setattr(stored, "new_collection_id", lambda _ws: OLDER_ID)
        patch.setattr(Path, "touch", _refused)
        _brought(core, core.workspace_id, "表格.xyz", b"unknown type")
        assert core.collections._kept.choices(core.workspace_id).routes == {} and _names(core) == []
    core.collections._kept.choices(core.workspace_id)
    assert len(_names(core)) == 1


def _refused(self: Path, *_args: Any, **_kwargs: Any) -> None:
    raise PermissionError(13, "refused", str(self))


def test_a_collection_with_an_id_from_before_still_loads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    core = _start()
    monkeypatch.setattr(stored, "new_collection_id", lambda _ws: OLDER_ID)
    cid = str(core.collections.create(core.workspace_id)["id"])
    core.collections.add_file(cid, core.workspace_id, "定價.txt", feed(NOTE))
    assert core.collections.inventory(cid, core.workspace_id)["status"] == "INVENTORIED"
    core = _start()
    assert core.collections.get(cid, core.workspace_id)["id"] == cid and len(_in_reach(core)[1]) == 1

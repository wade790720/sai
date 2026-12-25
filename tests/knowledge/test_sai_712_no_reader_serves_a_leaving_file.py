"""After the person says Personal, no reader serves the file, also when its withdrawal failed and Sai keeps running."""

from __future__ import annotations

import io
import json
import logging
import zipfile
from pathlib import Path
from typing import Any

import pytest

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate
from sai.cognition.universe import UniverseRef
from sai.knowledge.claims import derive_source_check
from sai.knowledge.ingestion.collection import CollectionError
from sai.knowledge.ingestion.stored import CollectionBusy
from sai.knowledge.library import Library
from sai.runtime import essence, hints, refine
from sai.runtime.routes import collections as routes
from tests.isolation import FakeVision, use_vision
from tests.knowledge.test_claim_store_library import regions
from tests.knowledge.test_intake_collection import post
from tests.knowledge.test_intake_image_ocr import SEEN
from tests.knowledge.test_sai_705_personal_reimport import GOAL, NOTE, OTHER, _bring, _confirm, _item
from tests.knowledge.test_sai_712_personal_always_leaves import _active, _found, _image, _left_on_disk, _start
from tests.test_audit_corr_001 import _serve
from tests.test_runtime_chat_003a import http

NAME, QUESTION = "私人筆記", "定價的三個原則是什麼？"
TEXT = NOTE.decode().strip()
SPLIT = {f"{NAME}.txt": "personal"}


def _busy(cid: str) -> dict[str, Any]:
    message = f"another program is using Sai's file {cid}.json; try again"
    return {
        "ok": False,
        "error": "collection_busy",
        "message": message,
        "file": f"{cid}.json",
        "files": [f"{cid}.json"],
    }


def _injected(*_args: Any, **_kwargs: Any) -> None:
    raise OSError("injected")


@pytest.fixture
def server(tmp_path: Path) -> Any:
    httpd, core, url = _serve(tmp_path)
    yield core, url
    httpd.shutdown()


def _import(core: Any, base: str) -> tuple[str, str, str]:
    """An active file in a region, with a refined document and a concept grown from it. The other file stays."""
    cid, items = _bring(base, {f"{NAME}.txt": NOTE, "其他.txt": OTHER})
    sid, other = (f"source.ingest.{items[path]['run_id']}" for path in (f"{NAME}.txt", "其他.txt"))
    (region,) = regions(core.library, "工作")
    for source in (sid, other):
        core.library.move_to_region(source, region)
    assert refine.mark_many(core.library, [sid])["marked"]
    core.growth.candidates.append(
        KnowledgeCandidate(
            kind=CandidateKind.CONCEPT,
            owner=UniverseRef.for_workspace(core.workspace_id),
            title="定價原則",
            payload={"description": TEXT},
            source_refs=[sid],
        )
    )
    return cid, sid, other


def _served(core: Any, base: str, sid: str, other: str) -> dict[str, bool]:
    """For each reader: whether it still gives the file's text or name."""
    ws, library = core.workspace_id, core.library
    refined = (refine.source_flags(library, [sid])[sid] or {}).get("id")
    segment = library.segments(sid)[0]
    segment_id = segment["id"] if isinstance(segment, dict) else segment.id
    (region,) = [r for r, name in library.region_index().names.items() if name == "工作"]

    def shows(method: str, path: str, body: dict[str, Any] | None = None) -> bool:
        status, answer = post(base, path, body) if body is not None else http(method, f"{base}{path}")
        text = json.dumps(answer, ensure_ascii=False)
        return status == 200 and any(word in text for word in (sid, NAME, TEXT))

    sent: list[str] = []

    def synthesize(_router: Any, sources: list[dict[str, Any]], *_args: Any, **_kwargs: Any) -> dict[str, Any]:
        sent.extend(source["id"] for source in sources)
        return {}

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(essence, "synthesize", synthesize)
        essence.respond(core, {"source_ids": [sid, other]})
        essence.respond(core, {"region_id": region})
    assert other in sent
    try:
        names = zipfile.ZipFile(io.BytesIO(library.archive_export.zip_bytes())).namelist()
    except CollectionBusy:  # GET /v1/library/archive.zip answers 503
        names = []
    prompt_items = core.assembler.hybrid_retriever.retrieve(request_text=QUESTION, workspace_id=ws)
    return {
        "chat answer": shows("POST", "/v1/chat", {"message": QUESTION}),
        "chat retrieval": bool(prompt_items),
        "hybrid pool": any(c.source_id == sid for c in core.assembler.knowledge_retriever.candidates(ws)),
        "knowledge search": shows("GET", "/v1/knowledge/search?q=%E5%AE%9A%E5%83%B9%E5%8E%9F%E5%89%87"),
        "candidate recall": bool(core.growth.recall("定價原則是什麼？")),
        "hints": sid in hints._titles(core) or any(source == sid for source, _ in hints._sections(core)),
        "active sources": any(s.id == sid for s in core.knowledge.list_sources(scope_id=ws)),
        "library tree": shows("GET", "/v1/library"),
        "library list": shows("GET", "/v1/library/sources"),
        "library search": any(row["id"] == sid for row in library.list_sources(q="三個原則")),
        "source page": shows("GET", f"/v1/library/sources/{sid}"),
        "passage": shows("GET", f"/v1/library/sources/{sid}/passage?segment_id={segment_id}"),
        "text": shows("GET", f"/v1/library/sources/{sid}/text"),
        "original": library.head(sid) is not None,
        "refined document": shows("GET", f"/v1/library/refined/{refined}"),
        "refine": refine.preview(library, None, (None, None), sid)["error"] != "not_found",
        "essence": sid in sent,
        "claim evidence": derive_source_check(library, sid, "rev").reason != "source_missing",
        "region index": sid in library.region_index().primary,
        "background growth": core.auto_growth._source_check()(sid) != "source_deleted",
        "library zip": any(NAME in name for name in names),
    }


@pytest.mark.parametrize("step", ["take_out", "withdraw", "archive", "reload"])
def test_no_reader_serves_a_file_whose_withdrawal_failed(
    server: Any, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    core, base = server
    cid, sid, other = _import(core, base)
    before = _served(core, base, sid, other)
    assert [reader for reader, serves in before.items() if not serves] == []
    target, attr = {
        "take_out": (core.collections, "take_out_personal"),
        "withdraw": (core.library, "withdraw"),
        "archive": (routes, "archive_promoted_bundle"),
        "reload": (core.knowledge, "reload"),
    }[step]
    with monkeypatch.context() as patch:
        patch.setattr(target, attr, _injected)
        assert post(base, f"/v1/collections/{cid}/confirm", {"routes": SPLIT})[0] == 500
        failed = _served(core, base, sid, other)
    assert [reader for reader, serves in failed.items() if serves] == []
    assert other in {row["id"] for row in core.library.list_sources()}
    assert post(base, f"/v1/collections/{cid}/confirm", {"routes": SPLIT})[0] == 200
    assert core.collections.leaving(core.workspace_id) == {}
    assert _served(core, base, sid, other) == failed


def _held_by_another_program(patch: pytest.MonkeyPatch, *files: Path, reads_that_fail: int = 1000) -> list[Path]:
    """Every read of a collection file is noted, and the first reads of these fail, as while a scanner holds them."""
    reads: list[Path] = []
    real = Path.read_text

    def read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        if self.parent.name == "state":
            reads.append(self)
            if self in files and len(reads) <= reads_that_fail:
                raise PermissionError(13, "held by another program", str(self))
        return real(self, *args, **kwargs)

    patch.setattr(Path, "read_text", read_text)
    return reads


@pytest.mark.parametrize("save", [1, 2], ids=["the save of the choice", "the save at the start of the withdrawal"])
def test_a_collection_file_held_right_after_a_save_loses_no_mark(
    server: Any, monkeypatch: pytest.MonkeyPatch, save: int
) -> None:
    core, base = server
    cid, sid, other = _import(core, base)
    svc = core.collections
    real, saves = svc._save, iter(range(1, 100))
    with monkeypatch.context() as held:

        def saved(state: dict[str, Any]) -> None:
            real(state)
            if next(saves) == save:
                _held_by_another_program(held, svc._state_path(cid))

        held.setattr(svc, "_save", saved)
        assert post(base, f"/v1/collections/{cid}/confirm", {"routes": SPLIT}) == (503, _busy(cid))
        during = _served(core, base, sid, other)
    assert [reader for reader, serves in during.items() if serves] == []
    assert list(svc.leaving(core.workspace_id)) == [cid]
    assert [reader for reader, serves in _served(core, base, sid, other).items() if serves] == []
    assert post(base, f"/v1/collections/{cid}/confirm", {"routes": SPLIT})[0] == 200
    assert svc.leaving(core.workspace_id) == {} and not _left_on_disk(core, sid.removeprefix("source.ingest."))


def test_a_mark_that_cannot_be_read_back_does_not_count_as_withdrawn(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    cid, sid, _other = _import(core, base)
    svc = core.collections
    real, saves = svc._save, iter(range(1, 100))

    def saved(state: dict[str, Any]) -> None:
        real(state)
        if next(saves) == 2:
            _held_by_another_program(monkeypatch, svc._state_path(cid), reads_that_fail=1)

    monkeypatch.setattr(svc, "_save", saved)
    assert post(base, f"/v1/collections/{cid}/confirm", {"routes": SPLIT})[0] == 200
    assert svc.leaving(core.workspace_id) == {} and not _left_on_disk(core, sid.removeprefix("source.ingest."))


def _in_reach(core: Any) -> tuple[set[str], set[str]]:
    """The sources that search can return, and the ones the Library lists."""
    pool = core.assembler.knowledge_retriever.candidates(core.workspace_id)
    return {hit.source_id for hit in pool}, {row["id"] for row in core.library.list_sources()}


def test_a_collection_file_that_a_start_cannot_read_serves_nothing_until_it_can(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    core = _start()
    cid, run = _active(core, NOTE)
    unmarked, back = _active(core, GOAL)
    _readable, stays = _active(core, OTHER)
    core.collections.confirm(cid, core.workspace_id, {"定價.txt": "personal"}, core.personal_context)
    with monkeypatch.context() as held:
        _held_by_another_program(held, *map(core.collections._state_path, (cid, unmarked)))
        again = _start()
        during = _in_reach(again)
    assert _left_on_disk(again, run)
    assert during == ({f"source.ingest.{stays}"}, {f"source.ingest.{stays}"})
    assert _in_reach(again) == (
        {f"source.ingest.{r}" for r in (stays, back)},
        {f"source.ingest.{r}" for r in (stays, back)},
    )


def test_a_save_makes_no_reader_read_the_collection_files_again(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, base = server
    cid, sid, _other = _import(core, base)
    svc, ws = core.collections, core.workspace_id
    assert svc.leaving_ids(ws) == frozenset()
    reads = _held_by_another_program(monkeypatch)
    svc.create(ws)
    assert svc.leaving_ids(ws) == frozenset() and reads == []
    svc.confirm(cid, ws, SPLIT, core.personal_context)
    reads.clear()
    assert svc.leaving_ids(ws) == {sid} and reads == []


def test_a_path_leaves_the_mark_only_after_its_own_withdrawal(server: Any) -> None:
    core, base = server
    cid, sid, other = _import(core, base)
    svc, ws = core.collections, core.workspace_id
    svc.confirm(cid, ws, SPLIT | {"其他.txt": "personal"}, core.personal_context)
    assert svc.leaving_ids(ws) == {sid, other}
    svc.mark_left(cid, ws, [f"{NAME}.txt"])
    assert list(svc.leaving(ws)[cid]) == ["其他.txt"] and svc.leaving_ids(ws) == {other}


def test_a_start_that_fails_again_serves_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    core = _start()
    cid, run = _active(core, NOTE)
    core.collections.confirm(cid, core.workspace_id, {"定價.txt": "personal"}, core.personal_context)
    monkeypatch.setattr(Library, "withdraw", _injected)
    again = _start()
    assert _left_on_disk(again, run) and list(again.collections.leaving(again.workspace_id)) == [cid]
    assert not _found(again) and again.library.head(f"source.ingest.{run}") is None


@pytest.mark.parametrize("personal", ["first", "later"])
def test_the_version_called_personal_stays_out_and_the_one_called_knowledge_stays_in(
    server: Any, monkeypatch: pytest.MonkeyPatch, personal: str
) -> None:
    """Every version carries the first one's id as its document key, so the key alone does not say who left."""
    core, base = server
    stamps = iter(f"2026-12-01T00:00:{n:02d}+00:00" for n in range(60))
    monkeypatch.setattr("sai.knowledge.ingestion.collection._now", lambda: next(stamps))
    first, old = _bring(base, {"f/定價.txt": GOAL, "f/其他.txt": OTHER})
    later, new = _bring(base, {"f/定價.txt": NOTE, "f/其他.txt": OTHER})
    leaves, stays = (first, later) if personal == "first" else (later, first)
    assert post(base, f"/v1/collections/{stays}/confirm", {"routes": {"定價.txt": "knowledge"}})[0] == 200
    core.library.list_sources()
    monkeypatch.setattr(core.library, "withdraw", _injected)
    assert post(base, f"/v1/collections/{leaves}/confirm", {"routes": {"定價.txt": "personal"}})[0] == 500
    served = {c.source_id for c in core.assembler.knowledge_retriever.candidates(core.workspace_id)}
    sids = [f"source.ingest.{items['定價.txt']['run_id']}" for items in (old, new)]
    listed = {row["id"] for row in core.library.list_sources()}
    assert (
        [sid in served for sid in sids] == [sid in listed for sid in sids] == [personal == "later", personal == "first"]
    )


def test_the_mark_of_one_workspace_hides_nothing_in_another(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, base = server
    cid, sid, _other = _import(core, base)
    monkeypatch.setattr(core.library, "withdraw", _injected)
    assert post(base, f"/v1/collections/{cid}/confirm", {"routes": SPLIT})[0] == 500
    assert core.collections.leaving_ids(core.workspace_id) == {sid}
    assert core.collections.leaving_ids("workspace.other") == frozenset()


def test_the_folder_copy_leaves_although_the_withdrawal_failed(
    server: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    core, base = server
    cid, _sid, _other = _import(core, base)
    export = core.library.archive_export
    export.debounce = 0
    export.update(enabled=True, path=str(tmp_path / "copy"))
    export.sync()
    assert any(NAME in path.name for path in (tmp_path / "copy").rglob("*"))
    asked: list[bool] = []
    monkeypatch.setattr(export, "request_sync", lambda **k: asked.append(k["library_changed"]))
    monkeypatch.setattr(core.library, "withdraw", _injected)
    assert post(base, f"/v1/collections/{cid}/confirm", {"routes": SPLIT})[0] == 500
    assert asked == [True]
    export.sync()
    assert not any(NAME in path.name for path in (tmp_path / "copy").rglob("*"))


@pytest.mark.parametrize("fault", ["held", "broken"])
def test_a_choice_whose_file_cannot_be_read_still_keeps_the_image_from_the_model(
    server: Any, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    core, base = server
    vision = FakeVision(reply=SEEN)
    use_vision(core, vision)
    other, _ = _image(base)
    waiting, vision_routes = _image(base)
    _confirm(base, other, {"照片.png": "personal"})
    path = core.collections._state_path(other)
    if fault == "broken":
        path.write_bytes(b"\0" * path.stat().st_size)
    with monkeypatch.context() as held:
        if fault == "held":
            _held_by_another_program(held, path)
        consent = {"vision_consent": vision_routes}
        assert post(base, f"/v1/collections/{waiting}/read-images", consent)[0] == 200
    item = _item(base, waiting, "照片.png")
    assert vision.calls == [] and item["kept_personal"] is True and item["status"] != "STAGED"


def test_a_choice_made_during_the_reading_counts_when_its_file_is_held(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    use_vision(core, FakeVision(reply=SEEN))
    other, _ = _image(base)
    reading, vision_routes = _image(base)
    provider = core.router.providers["fakevis"]
    real = provider.generate
    with monkeypatch.context() as held:

        def says_personal(*args: Any, **kwargs: Any) -> Any:
            _confirm(base, other, {"照片.png": "personal"})
            _held_by_another_program(held, core.collections._state_path(other))
            return real(*args, **kwargs)

        held.setattr(provider, "generate", says_personal)
        consent = {"vision_consent": vision_routes}
        assert post(base, f"/v1/collections/{reading}/read-images", consent)[0] == 200
    item = _item(base, reading, "照片.png")
    assert item["status"] == "STAGED" and item["kept_personal"] is True and not item.get("activated")
    assert all(f"source.ingest.{item['run_id']}" not in ids for ids in _in_reach(core))


def test_a_text_called_personal_stays_out_when_imported_again_while_the_choice_is_held(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    first, _ = _bring(base, {"定價.txt": NOTE})
    _confirm(base, first, {"定價.txt": "personal"})
    with monkeypatch.context() as held:
        _held_by_another_program(held, core.collections._state_path(first))
        _, again = _bring(base, {"定價.txt": NOTE})
    item = again["定價.txt"]
    assert item["kept_personal"] is True and not item.get("activated")
    assert all(f"source.ingest.{item['run_id']}" not in ids for ids in _in_reach(core))


def test_nothing_is_read_or_imported_while_a_choice_may_be_in_a_file_no_read_got_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    core = _start()
    ws = core.workspace_id
    cid, _run = _active(core, NOTE)
    core.collections.confirm(cid, ws, {"定價.txt": "personal"}, core.personal_context)
    routes._withdraw_personal(core, cid)
    with monkeypatch.context() as held:
        _held_by_another_program(held, core.collections._state_path(cid))
        core = _start()
        with pytest.raises(CollectionError) as refused:
            _active(core, NOTE)
    assert (refused.value.status, refused.value.payload()) == (503, _busy(cid))
    _again, run = _active(core, NOTE)
    assert not _found(core) and run


def test_a_start_marks_a_file_whose_active_copy_is_in_a_held_collection(monkeypatch: pytest.MonkeyPatch) -> None:
    core = _start()
    svc, ws = core.collections, core.workspace_id
    (said, _), (held_id, copy) = _active(core, NOTE), _active(core, NOTE)
    svc.confirm(said, ws, {"定價.txt": "personal"}, core.personal_context)
    svc.mark_left(said, ws, ["定價.txt"])
    _held_by_another_program(monkeypatch, svc._state_path(held_id))
    svc.mark_still_active(ws, {f"source.ingest.{copy}"})
    assert f"source.ingest.{copy}" in svc.leaving_ids(ws)


def test_a_collection_file_that_cannot_be_read_is_named_in_one_warning(caplog: pytest.LogCaptureFixture) -> None:
    core = _start()
    _active(core, NOTE)
    broken, run = _active(core, GOAL)
    path = core.collections._state_path(broken)
    path.write_bytes(b"\0" * path.stat().st_size)
    with caplog.at_level(logging.WARNING):
        core = _start()
        for _ in range(3):
            assert all(f"source.ingest.{run}" not in ids for ids in _in_reach(core))
    (line,) = [r for r in caplog.records if path.name in r.getMessage()]
    assert line.levelno == logging.WARNING and "hidden until it can be read" in line.getMessage()


def test_a_withdrawal_stopped_by_a_locked_file_asks_for_a_retry(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The collection file can be read but not replaced, as while a program without delete sharing has it open."""
    core, base = server
    cid, sid, _other = _import(core, base)

    def locked(*_args: Any, **_kwargs: Any) -> None:
        raise PermissionError(13, "held by another program")

    with monkeypatch.context() as patch:
        patch.setattr(core.collections, "take_out_personal", locked)
        assert post(base, f"/v1/collections/{cid}/confirm", {"routes": SPLIT}) == (503, _busy(cid))
    assert list(core.collections.leaving(core.workspace_id)) == [cid]
    assert post(base, f"/v1/collections/{cid}/confirm", {"routes": SPLIT})[0] == 200
    assert not _left_on_disk(core, sid.removeprefix("source.ingest."))


def test_a_held_collection_of_another_workspace_still_answers_like_a_missing_one(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    cid, _sid, _other = _import(core, base)
    _held_by_another_program(monkeypatch, core.collections._state_path(cid))
    codes = []
    for workspace in (core.workspace_id, "workspace.other"):
        with pytest.raises(CollectionError) as refused:
            core.collections.get(cid, workspace)
        codes.append(refused.value.status)
    assert codes == [503, 404]

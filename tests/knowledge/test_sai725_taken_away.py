"""What a person turned off, deleted, withdrew or called Personal stays out of use and is never sent, on every path that
activates a source or sends its text, and after a lock ends or Sai starts again (ADR-138 point 7)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, cast

import pytest

from sai.connectors.gdrive import DriveAdapter
from sai.knowledge import claim_check, library_reorg
from sai.knowledge.claims import ClaimError, ClaimStore, EvidenceRef
from sai.models.provider_chain import JSON_ONLY_HINT
from sai.runtime import essence, essence_batches, refine, staged_activation
from sai.runtime import server as srv
from sai.runtime.routes import gdrive
from sai.runtime.staged_activation import activate_staged
from tests.knowledge.test_auto_growth import drain, turn_on
from tests.knowledge.test_intake_collection import by_path, http, post, put
from tests.knowledge.test_library_reorg import _region
from tests.knowledge.test_sai683_import_edges import _held_by_another_program
from tests.knowledge.test_sai725_sai_uses_it import add, in_use, server, sid_of, source
from tests.knowledge.test_sai_718_unreadable_collection_file import _forget, _path
from tests.test_gdrive_connector import FakeDrive, _drive_states

__all__ = ["server"]

#: In the title and in the text, so either one in a request is seen.
MARK = "藍鯨"
QUOTE = "藍鯨定價法先問客人願意付多少錢"
TEXT = f"{QUOTE}。\n先列成本，再列客人，最後才寫價錢。\n"
PLAIN = "開店的第二份筆記寫排班。\n每個人每週都排兩天休息。\n"
NAME, FILE = "藍鯨定價.txt", "1BlueWhaleFileAbcdefghij"
CHOICES = ["off", "deleted", "withdrawn", "personal"]
Sent = list[str]


@pytest.fixture
def sent(server: Any) -> Iterator[Sent]:
    """Every prompt that leaves, whichever provider gets it."""
    core, _base = server
    prompts: Sent = []
    for provider in core.router.providers.values():
        real = provider.generate_request

        def keep(req: Any, model: str | None = None, real: Any = real) -> Any:
            prompts.append(f"{req.system}\n{req.prompt}")
            return real(req, model)

        provider.generate_request = keep
    yield prompts


@pytest.fixture
def drive(server: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeDrive:
    fake = FakeDrive()
    adapter = DriveAdapter(cast(Any, fake), cache_dir=tmp_path / "gdrive")
    monkeypatch.setattr(srv, "_gdrive_adapter", lambda _core: adapter)
    monkeypatch.setattr(staged_activation, "DriveAdapter", lambda *_a, **_kw: adapter)
    fake.add(FILE, "text/plain", TEXT.encode(), name=NAME)
    return fake


def pick(base: str, file_id: str = FILE) -> dict[str, Any]:
    status, body = post(base, "/v1/connectors/gdrive/import", {"file_id": file_id})
    assert status == 200, body
    return dict(body["import"])


def pick_and_stop(base: str, monkeypatch: pytest.MonkeyPatch) -> str:
    """A Drive import that stops before it is activated."""
    with monkeypatch.context() as stopped:
        stopped.setattr(gdrive, "_activate", lambda *_a: False)
        return f"source.ingest.{pick(base)['run_id']}"


def take(server: Any, how: str, cid: str, sid: str) -> None:
    core, base = server
    if how == "off":
        assert post(base, f"/v1/library/sources/{sid}/deactivate", {})[0] == 200
    elif how == "deleted":
        assert post(base, f"/v1/library/sources/{sid}/delete", {"confirm": True})[0] == 200
    elif how == "personal":
        assert post(base, f"/v1/collections/{cid}/confirm", {"routes": {NAME: "personal"}})[0] == 200
    elif how == "withdrawn":
        for one in core.library.whole_document(sid):
            core.library.withdraw(one, reason="withdrawn")


def start_again(core: Any) -> None:
    _forget(core)
    activate_staged(core)


def reachable(core: Any) -> set[str]:
    pool = core.assembler.knowledge_retriever.candidates(core.workspace_id)
    return {hit.source_id for hit in pool}


def _queue(core: Any, _base: str, _sids: list[str]) -> None:
    drain(core)


def _organise(core: Any, base: str, _sids: list[str]) -> None:
    shown = core.library_jobs.preview()
    consent = {k: shown[k] for k in ("purpose", "provider", "egress_host", "chain", "scope", "model") if k in shown}
    status, body = post(base, "/v1/library/grants", {"consent": consent})
    if status != 201:
        return
    job = post(base, "/v1/library/jobs", {"grant_id": body["grant"]["id"]})[1]["job"]
    end = time.time() + 10
    while core.library_jobs.get(job["id"])["state"] in ("PENDING", "RUNNING") and time.time() < end:
        time.sleep(0.02)


def _refine(_core: Any, base: str, sids: list[str]) -> None:
    for sid in sids:
        status, body = http("GET", f"{base}/v1/library/sources/{sid}/refine")
        if status == 200:
            shown = body["preview"]
            consent = {k: shown.get(k) for k in ("purpose", "provider", "egress_host", "scope")}
            post(base, f"/v1/library/sources/{sid}/refine", {"consent": consent})


def _refine_standing(_core: Any, base: str, sids: list[str]) -> None:
    for sid in sids:
        post(base, f"/v1/library/sources/{sid}/refine", {"standing": True})


def _essence(core: Any, base: str, sids: list[str]) -> None:
    post(base, "/v1/essence", {"source_ids": sids})
    post(base, "/v1/essence", {"region_id": next(iter(core.library.region_index().names))})


def _handbook(_core: Any, base: str, sids: list[str]) -> None:
    status, body = http("GET", f"{base}/v1/library/handbook?source_ids={','.join(sids)}")
    shown = body.get("preview") or {}
    if status != 200 or not shown.get("ok"):
        return
    consent = {k: shown[k] for k in ("purpose", "provider", "egress_host", "chain", "scope", "calls")}
    status, body = post(base, "/v1/library/handbook", {"source_ids": sids, "consent": consent})
    if status != 202:
        return
    job, end = f"{base}/v1/library/handbook/jobs/{body['job']['id']}", time.time() + 10
    while http("GET", job)[1]["job"]["state"] == "RUNNING" and time.time() < end:
        time.sleep(0.02)


def _claims(core: Any, _base: str, _sids: list[str]) -> None:
    store, route = ClaimStore.for_library(core.library), ("qwen", None)
    region_id = next(iter(core.library.region_index().names))
    shown = claim_check.preview(store, core.router, route, region_id)
    if shown["ok"]:
        consent = {k: shown[k] for k in ("purpose", "provider", "egress_host", "models", "scope")}
        try:
            claim_check.run(store, core.router, route, {"region_id": region_id, "consent": consent})
        except ClaimError as exc:
            assert exc.code == "model_failed"  # the fake model's answer holds no label


def _chat(_core: Any, base: str, sids: list[str]) -> None:
    for sid in sids[:-1]:
        about = {"type": "source", "id": sid, "label": NAME, "summary": TEXT, "metadata": {"source_ids": [sid]}}
        post(base, "/v1/chat", {"input": "這份在講什麼？", "provider": "qwen", "selected_context": about})


def _embeddings(core: Any, _base: str, _sids: list[str]) -> None:
    """What the vector index would send: it reads the same candidates as a search."""
    pool = core.assembler.knowledge_retriever.candidates(core.workspace_id)
    core.router.providers["qwen"].generate_request(
        type("Request", (), {"system": "", "prompt": "\n".join(f"{c.title} {c.text}" for c in pool)})()
    )


SENDERS: dict[str, Callable[[Any, str, list[str]], None]] = {
    "queue": _queue,
    "organise": _organise,
    "refine": _refine,
    "refine standing": _refine_standing,
    "essence": _essence,
    "handbook": _handbook,
    "claims": _claims,
    "chat": _chat,
    "index": _embeddings,
}


def _ready_for(server: Any, sender: str, sids: list[str]) -> None:
    core, _base = server
    if sender in ("essence", "claims"):
        region = _region(core, "開店")
        for sid in sids:
            core.library.move_to_region(sid, region.id)
    if sender == "claims":
        ref = EvidenceRef(
            source_id=sids[0],
            quote=QUOTE,
            independence_key=sids[0],
            source_rev=core.library.content_hash(sids[0]),
            origin="essence",
        )
        check = {"label": essence.SUPPORTED, "basis": essence.LABEL_BASIS, "checks": [{"ok": True, "quote": QUOTE}]}
        for text in ("藍鯨定價法要先問客人的預算", "藍鯨定價法看重客人的想法"):
            ClaimStore.for_library(core.library).propose(text, [ref], [check])


@pytest.mark.parametrize("sender", SENDERS)
@pytest.mark.parametrize("how", ["nothing", *CHOICES])
@pytest.mark.parametrize("locked", [False, True], ids=["readable", "after a lock"])
def test_no_request_carries_what_the_person_took_away(
    server: Any, sent: Sent, monkeypatch: pytest.MonkeyPatch, sender: str, how: str, locked: bool
) -> None:
    core, base = server
    if sender in ("queue", "refine standing"):
        turn_on(base)
    first_cid, first = add(base, {NAME: TEXT})
    cid, again = add(base, {NAME: TEXT})
    _cid, other = add(base, {"排班.txt": PLAIN})
    sids = [sid_of(first[NAME]), sid_of(again[NAME]), sid_of(other["排班.txt"])]
    _ready_for(server, sender, sids)
    _forget(core)
    with monkeypatch.context() as held:
        if locked:
            _held_by_another_program(held, _path(core, first_cid))
        take(server, how, cid, sids[1])
    start_again(core)

    SENDERS[sender](core, base, [sids[0], sids[2]] if sender in ("essence", "handbook") else sids)

    assert any(MARK in prompt for prompt in sent) is (how == "nothing")


@pytest.mark.parametrize("sender", ["essence", "handbook", "claims", "refine"])
def test_a_choice_made_while_a_run_is_sending_stops_its_next_request(
    server: Any, sent: Sent, monkeypatch: pytest.MonkeyPatch, sender: str
) -> None:
    core, base = server
    cid, items = add(base, {NAME: f"# 定價\n\n{TEXT}\n# 例子\n\n{TEXT}", "排班.txt": PLAIN})
    sids = [sid_of(items[NAME]), sid_of(items["排班.txt"])]
    _ready_for(server, sender, sids)
    qwen = core.router.providers["qwen"]
    asked: list[int] = []
    real = qwen.generate_request

    def answer(req: Any, model: str | None = None) -> Any:
        if not asked:
            asked.append(1)
            take(server, "off", cid, sids[0])
        response = real(req, model)
        if sender == "essence":
            logic = [{"text": "先問客人", "source_ids": sids}]
            response.text = json.dumps({"logic": logic, "stances": [], "summary": "先問客人願意付多少。"})
        return response

    monkeypatch.setattr(qwen, "generate_request", answer)
    if sender == "refine":
        refine.extract(
            core.library, core.router, sids[0], provider="qwen", models=["qwen-a"], override=True, window_chars=20
        )
    elif sender == "claims":
        monkeypatch.setattr(claim_check, "BATCH", 1)
        region_id = next(iter(core.library.region_index().names))
        assert len(ClaimStore.for_library(core.library).to_check(region_id)) == 2
        _claims(core, base, sids)
    elif sender == "essence":
        monkeypatch.setattr(essence, "MAX_SOURCES", 1)
        monkeypatch.setattr(essence_batches, "MAX_SOURCES", 1)
        post(base, "/v1/essence", {"source_ids": sids})
    else:
        _handbook(core, base, sids)
    assert asked and len(sent) == 1


@pytest.mark.parametrize("how", CHOICES)
@pytest.mark.parametrize("way", ["hand", "drive", "older drive"])
@pytest.mark.parametrize("when", ["waiting", "in use"])
def test_a_copy_that_another_import_brought_leaves_or_stays_out_too(
    server: Any, sent: Sent, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, how: str, way: str, when: str
) -> None:
    """A Drive file from before its SHA-256 was kept is matched by its text."""
    core, base = server
    if way == "older drive":
        real = DriveAdapter.to_envelope

        def older(self: DriveAdapter, fetched: Any) -> Any:
            envelope = real(self, fetched)
            envelope.metadata.pop("original_sha256", None)
            return envelope

        monkeypatch.setattr(DriveAdapter, "to_envelope", older)
    if way == "hand":
        copy = sid_of(add(base, {NAME: TEXT}, loose=when == "in use")[1][NAME])
    elif when == "in use":
        copy = f"source.ingest.{pick(base)['run_id']}"
    else:
        copy = pick_and_stop(base, monkeypatch)
    assert (copy in in_use(core)) is (when == "in use")
    cid, items = add(base, {NAME: TEXT})

    take(server, how, cid, sid_of(items[NAME]))

    for _ in range(2):
        assert reachable(core) == set()
        start_again(core)
    turn_on(base, include="all")
    drain(core)
    assert sent == []


@pytest.mark.parametrize("how", ["off", "deleted"])
def test_a_choice_on_the_drive_copy_holds_for_the_copy_from_the_computer(
    server: Any, drive: FakeDrive, how: str
) -> None:
    core, base = server
    add(base, {NAME: TEXT})
    take(server, how, "", f"source.ingest.{pick(base)['run_id']}")
    assert reachable(core) == set()
    start_again(core)
    assert reachable(core) == set()


def test_turning_a_drive_file_off_takes_its_copy_along_and_only_the_source_page_brings_both_back(
    server: Any, drive: FakeDrive
) -> None:
    core, base = server
    mine = sid_of(add(base, {NAME: TEXT})[1][NAME])
    run = pick(base)["run_id"]
    take(server, "off", "", f"source.ingest.{run}")
    start_again(core)
    assert reachable(core) == set() and source(base, mine)["off"] is True
    assert pick(base)["state"] == "off" and reachable(core) == set()
    assert post(base, f"/v1/knowledge/{run}/activate", {})[0] == 200
    assert reachable(core) == {mine, f"source.ingest.{run}"}


@pytest.mark.parametrize("how", ["nothing", *CHOICES])
def test_picking_a_drive_file_is_the_person_adding_it_again_unless_it_is_off_or_its_bytes_are_personal(
    server: Any, sent: Sent, drive: FakeDrive, how: str
) -> None:
    core, base = server
    cid, items = add(base, {NAME: TEXT})
    take(server, how, cid, sid_of(items[NAME]))
    got = pick(base)
    out = how in ("off", "personal")
    assert got["active"] is not out
    assert (f"source.ingest.{got['run_id']}" in reachable(core)) is not out
    start_again(core)
    assert (f"source.ingest.{got['run_id']}" in reachable(core)) is not out
    if out:
        assert _drive_states(base) == {got["run_id"]: how}


@pytest.mark.parametrize("how", CHOICES)
def test_turning_one_source_on_again_is_refused_for_what_was_deleted_or_called_personal(server: Any, how: str) -> None:
    core, base = server
    cid, items = add(base, {NAME: TEXT})
    _later, copies = add(base, {NAME: TEXT})
    for one in (items, copies) if how == "deleted" else (items,):
        take(server, how, cid, sid_of(one[NAME]))
    for run in (items[NAME]["run_id"], copies[NAME]["run_id"]):
        status, body = post(base, f"/v1/knowledge/{run}/activate", {})
        assert (status, body.get("error")) == ((200, None) if how == "off" else (409, "taken_away"))
    assert bool(reachable(core)) is (how == "off")


def _stop_after_the_first_file(core: Any, monkeypatch: pytest.MonkeyPatch, cid: str) -> None:
    seen: list[int] = []
    real = core.collections._stage

    def one_file(*args: Any, **kw: Any) -> Any:
        if seen:
            raise OSError("the program stopped")
        seen.append(1)
        return real(*args, **kw)

    with monkeypatch.context() as patch:
        patch.setattr(core.collections, "_stage", one_file)
        with pytest.raises(OSError, match="stopped"):
            core.collections.inventory(cid, core.workspace_id)


def _upload(base: str, files: dict[str, str]) -> str:
    cid = str(post(base, "/v1/collections", {"name": "", "loose_is_new": True})[1]["collection"]["id"])
    for name, text in files.items():
        assert put(base, cid, name, text.encode())[0] == 201
    return cid


@pytest.mark.parametrize("how", CHOICES)
def test_a_start_that_finishes_an_import_does_not_undo_a_choice(
    server: Any, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    core, base = server
    first, items = add(base, {NAME: TEXT})
    cid = _upload(base, {"1.txt": PLAIN, "2.txt": TEXT})
    _stop_after_the_first_file(core, monkeypatch, cid)
    take(server, how, first, sid_of(items[NAME]))
    for _ in range(2):
        start_again(core)
    done = by_path(core.collections.get(cid, core.workspace_id))
    assert reachable(core) == {sid_of(done["1.txt"])}


def test_a_file_added_after_the_delete_is_a_new_one_also_when_a_start_finishes_its_import(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    first, items = add(base, {NAME: TEXT})
    take(server, "deleted", first, sid_of(items[NAME]))
    time.sleep(1.1)  # the two stamps hold whole seconds
    cid = _upload(base, {"1.txt": PLAIN, "2.txt": TEXT})
    _stop_after_the_first_file(core, monkeypatch, cid)
    start_again(core)
    assert sid_of(by_path(core.collections.get(cid, core.workspace_id))["2.txt"]) in reachable(core)


def test_a_delete_holds_for_bytes_the_person_had_called_knowledge_before(
    server: Any, sent: Sent, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    first, items = add(base, {NAME: TEXT})
    second, _copy = add(base, {NAME: TEXT})
    for one, route in ((second, "personal"), (first, "knowledge")):
        assert post(base, f"/v1/collections/{one}/confirm", {"routes": {NAME: route}})[0] == 200
        time.sleep(1.1)  # the stamps of a choice hold whole seconds
    start_again(core)
    sid = sid_of(items[NAME])
    assert sid in reachable(core)
    cid = _upload(base, {"1.txt": PLAIN, "2.txt": TEXT})
    _stop_after_the_first_file(core, monkeypatch, cid)
    take(server, "deleted", first, sid)
    start_again(core)
    assert reachable(core) == {sid_of(by_path(core.collections.get(cid, core.workspace_id))["1.txt"])}
    assert post(base, f"/v1/knowledge/{items[NAME]['run_id']}/activate", {})[0] == 409
    _chat(core, base, [sid, ""])
    assert not any(MARK in prompt for prompt in sent)


def test_a_drive_version_turned_off_before_the_stop_stays_off(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    old = pick(base)["run_id"]
    take(server, "off", "", f"source.ingest.{old}")
    drive.add(FILE, "text/plain", PLAIN.encode(), name=NAME)
    pick_and_stop(base, monkeypatch)
    start_again(core)
    assert f"source.ingest.{old}" not in reachable(core)


def test_turning_off_while_a_copy_is_locked_holds_when_the_lock_ends(
    server: Any, sent: Sent, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    turn_on(base)
    first, a = add(base, {NAME: TEXT})
    _second, b = add(base, {NAME: TEXT})
    _forget(core)
    with monkeypatch.context() as held:
        _held_by_another_program(held, _path(core, first))
        assert post(base, f"/v1/library/sources/{sid_of(b[NAME])}/deactivate", {})[0] == 200
    assert core.library.off_ids() == {sid_of(a[NAME]), sid_of(b[NAME])} and reachable(core) == set()
    assert activate_staged(core) is True
    drain(core)
    assert in_use(core) == set() and sent == []


def test_the_organise_preview_does_not_count_a_source_that_is_off(server: Any) -> None:
    core, base = server
    cid, items = add(base, {NAME: TEXT})
    assert core.library_jobs.preview()["source_ids"] == [sid_of(items[NAME])]
    take(server, "off", cid, sid_of(items[NAME]))
    shown = core.library_jobs.preview()
    assert shown["source_ids"] == [] and core.library_reorg.run_titles([sid_of(items[NAME])]) == []


def test_an_old_copy_that_is_off_and_cannot_be_read_does_not_stop_the_other_files(server: Any) -> None:
    core, base = server
    first, items = add(base, {NAME: TEXT})
    take(server, "off", first, sid_of(items[NAME]))
    staged = core.collections.staging_root / items[NAME]["run_id"] / "staged_bundle.yaml"
    staged.write_text("{", encoding="utf-8")
    cid = _upload(base, {"0.txt": TEXT, "1.txt": PLAIN})
    status, body = post(base, f"/v1/collections/{cid}/inventory", {})
    done = by_path(body["collection"])
    assert status == 200 and "activation_error" not in body and done["0.txt"]["off"] is True
    assert (done["0.txt"].get("activated"), done["1.txt"].get("activated")) == (None, True)
    assert reachable(core) == {sid_of(done["1.txt"])}


def test_an_import_told_that_its_bytes_are_personal_holds_while_the_choice_cannot_be_read(
    server: Any, sent: Sent, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    chosen, items = add(base, {NAME: TEXT})
    take(server, "personal", chosen, sid_of(items[NAME]))
    copy = sid_of(add(base, {NAME: TEXT})[1][NAME])
    _forget(core)
    with monkeypatch.context() as held:
        _held_by_another_program(held, _path(core, chosen))
        _chat(core, base, [copy, ""])
        _chat(core, base, [sid_of(items[NAME]), ""])
    assert not any(MARK in prompt for prompt in sent)


def _asked(core: Any, then: Callable[[], None], reply: str | None = None) -> list[str]:
    """The prompts after the first organise request, which is out while `then` runs. `reply` is its answer."""
    later: list[str] = []
    out: list[int] = []
    qwen = core.router.providers["qwen"]
    real = qwen.generate_request

    def answer(req: Any, model: str | None = None) -> Any:
        if out:
            later.append(f"{req.system}\n{req.prompt}")
        response = real(req, model)
        if '"proposals"' in (req.system or ""):
            response.text = '{"proposals": []}'
            if not out:
                out.append(1)
                then()
                response.text = reply or response.text
        return response

    qwen.generate_request = answer
    return later


ORGANISERS = {"queue": _queue, "pressed": _organise}


@pytest.mark.parametrize("how", CHOICES)
@pytest.mark.parametrize("sender", ORGANISERS)
@pytest.mark.parametrize("size", [1, library_reorg.BATCH_SIZE])
def test_a_later_batch_of_a_running_organise_leaves_out_what_was_taken_away_meanwhile(
    server: Any, sent: Sent, monkeypatch: pytest.MonkeyPatch, sender: str, how: str, size: int
) -> None:
    core, base = server
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", size)
    if sender == "queue":
        turn_on(base)
    add(base, {f"排班{n}.txt": f"第{n}份。{PLAIN}" for n in range(size)})
    cid, items = add(base, {NAME: TEXT, "清潔.txt": "每天打烊後擦桌子和地板。\n"})
    sid = sid_of(items[NAME])
    later = _asked(core, lambda: take(server, how, cid, sid))

    ORGANISERS[sender](core, base, [])

    assert any("每天打烊後" in prompt for prompt in later)
    assert not any(MARK in prompt for prompt in later)
    if sender == "pressed":
        assert core.library_jobs.list(1)[0]["state"] == "SUCCEEDED"
    else:
        assert sid not in core.library_reorg.asked()


@pytest.mark.parametrize("how", CHOICES)
@pytest.mark.parametrize("sender", ORGANISERS)
@pytest.mark.parametrize("alone", [True, False])
def test_the_retry_of_an_unusable_answer_leaves_out_what_was_taken_away_meanwhile(
    server: Any, sent: Sent, sender: str, how: str, alone: bool
) -> None:
    core, base = server
    if sender == "queue":
        turn_on(base)
    cid, items = add(base, {NAME: TEXT} if alone else {NAME: TEXT, "排班.txt": PLAIN})
    sid = sid_of(items[NAME])
    later = _asked(core, lambda: take(server, how, cid, sid), "not json")

    ORGANISERS[sender](core, base, [])

    assert len(later) == (0 if alone else 1) and not any(MARK in prompt for prompt in later)
    assert alone or ("排班" in later[0] and later[0].endswith(JSON_ONLY_HINT))
    assert sid in core.library_reorg.asked()  # its text left once, so Sai does not send it again by itself
    if sender == "pressed":
        job = core.library_jobs.list(1)[0]
        assert job["state"] == "SUCCEEDED"
        assert job["batches"][0]["skipped"] == [sid] and sid not in job["batches"][0]["missing"]


@pytest.mark.parametrize("how", CHOICES)
def test_the_persons_retry_of_a_failed_organise_leaves_out_what_was_taken_away_since(
    server: Any, sent: Sent, how: str
) -> None:
    core, base = server
    cid, items = add(base, {NAME: TEXT, "排班.txt": PLAIN})
    qwen = core.router.providers["qwen"]
    real = qwen.generate_request

    def broken(req: Any, model: str | None = None) -> Any:
        response = real(req, model)
        response.text = "not json"
        return response

    qwen.generate_request = broken
    _organise(core, base, [])
    job = core.library_jobs.list(1)[0]
    assert job["state"] == "FAILED"
    qwen.generate_request = real
    take(server, how, cid, sid_of(items[NAME]))
    _asked(core, lambda: None)
    sent.clear()
    shown = core.library_jobs.preview()
    grant = core.library_jobs.grant(
        consent={k: shown[k] for k in ("purpose", "provider", "egress_host", "chain", "scope")}
    )
    core.library_jobs.create(grant["id"])
    assert core.library_jobs.process(job["id"])["state"] == "SUCCEEDED"
    assert sent and not any(MARK in prompt for prompt in sent)


def test_the_naming_request_leaves_out_what_was_taken_away_before_its_next_model(
    server: Any, sent: Sent, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", 1)
    monkeypatch.setattr(core.library_reorg, "chain", lambda _provider: ["qwen-a", "qwen-b"])
    cid, items = add(base, {NAME: TEXT, "排班.txt": PLAIN})
    qwen = core.router.providers["qwen"]
    real = qwen.generate_request

    def refused_once(req: Any, model: str | None = None) -> Any:
        if not sent:
            qwen.errors = ["QUOTA_EXHAUSTED"]
            response = real(req, model)
            take(server, "off", cid, sid_of(items[NAME]))
            return response
        return real(req, model)

    qwen.generate_request = refused_once
    _organise(core, base, [])
    assert "TITLES:" in sent[1] and "排班" in sent[1]
    assert [MARK in prompt for prompt in sent[:2]] == [True, False]


def test_turning_a_drive_file_off_reaches_a_copy_that_is_locked(
    server: Any, sent: Sent, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    turn_on(base)
    first, _items = add(base, {NAME: TEXT})
    run = pick(base)["run_id"]
    _forget(core)
    with monkeypatch.context() as held:
        _held_by_another_program(held, _path(core, first))
        take(server, "off", "", f"source.ingest.{run}")
    start_again(core)
    drain(core)
    assert reachable(core) == set() and not any(MARK in prompt for prompt in sent)


@pytest.mark.parametrize("broken", [min, max], ids=["first copy", "last copy"])
def test_a_press_that_fails_on_an_unreadable_copy_puts_nothing_in_use(
    server: Any, broken: Callable[[list[str]], str]
) -> None:
    core, base = server
    first, items = add(base, {NAME: TEXT})
    take(server, "off", first, sid_of(items[NAME]))
    cid = _upload(base, {"0.txt": TEXT})
    run = by_path(post(base, f"/v1/collections/{cid}/inventory", {})[1]["collection"])["0.txt"]["run_id"]
    staged = core.collections.staging_root / broken([items[NAME]["run_id"], run]) / "staged_bundle.yaml"
    staged.write_text("{", encoding="utf-8")
    assert post(base, f"/v1/knowledge/{run}/activate", {})[0] == 400
    core.knowledge.reload()
    assert in_use(core) == set()

"""SAI-725 (ADR-138): a file a person adds is in use without a press, and one that was left waiting is taken into use at
the next start. The person turns a source off afterwards."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from sai.knowledge.auto_growth import AutoGrowth
from sai.knowledge.ingestion import pipeline
from sai.knowledge.ingestion.quality import text_quality
from sai.knowledge.loader import load_knowledge_bundle
from sai.knowledge.models import Concept
from sai.knowledge.workspace_store import safe_scope_dir
from sai.runtime.routes import collections as routes
from sai.runtime.staged_activation import activate_staged
from tests.knowledge.test_auto_growth import Model, drain, turn_on, use
from tests.knowledge.test_intake_collection import by_path, http, post, put
from tests.knowledge.test_lib_grant_chain_001 import _router
from tests.knowledge.test_library_reorg import _region
from tests.knowledge.test_sai681_organize_places_unplaced import _answer_organize
from tests.knowledge.test_sai_705_personal_reimport import NOTE, OTHER
from tests.test_audit_corr_001 import _serve

LABELLED = (
    "開店前先回答下面的問題：(a) 客人是誰 (b) 他們在哪裡 (c) 他們付多少錢 (d) 誰來做 (e) 什麼時候做 (f) 做不到怎麼辦。\n"
    "Pricing plan for store owners and staff。\n"
) * 6
GARBLED = "�" * 400 + "abc\n"


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Any]:
    httpd, core, url = _serve(tmp_path)
    core.growth.enabled = True
    use(core, _router())
    core.router.providers["qwen"] = Model("qwen", "qwen-a")
    yield core, url
    httpd.shutdown()
    core.auto_growth.release()


def add(base: str, files: dict[str, str], *, loose: bool = True) -> tuple[str, dict[str, Any]]:
    """Imports the files the way 匯入檔案 does: upload, then inventory. Nothing else is called."""
    cid = post(base, "/v1/collections", {"name": "", "loose_is_new": loose})[1]["collection"]["id"]
    for path, text in files.items():
        assert put(base, cid, path, text.encode())[0] == 201
    status, body = post(base, f"/v1/collections/{cid}/inventory", {})
    assert status == 200, body
    return cid, by_path(body["collection"])


def sid_of(item: dict[str, Any]) -> str:
    return f"source.ingest.{item['run_id']}"


def in_use(core: Any) -> set[str]:
    return {s.id for s in core.knowledge.list_sources(scope_id=core.workspace_id)}


def source(base: str, sid: str) -> dict[str, Any]:
    status, body = http("GET", f"{base}/v1/library/sources/{sid}")
    assert status == 200, body
    return dict(body["source"])


def test_a_text_with_lettered_points_is_not_garbled() -> None:
    assert text_quality(LABELLED)["flags"] == []
    dotted = "a.客人是誰 b.他們在哪裡 甲方案c.誰來做，Pricing plan for owners。i. 什麼時候" * 8
    assert text_quality(dotted)["flags"] == []


@pytest.mark.parametrize("text", [LABELLED, GARBLED], ids=["lettered points", "garbled"])
def test_every_imported_file_is_in_use_with_no_press(server: Any, text: str) -> None:
    core, base = server
    _cid, items = add(base, {"檔案.txt": text})
    assert items["檔案.txt"].get("activated") is True
    assert sid_of(items["檔案.txt"]) in in_use(core)
    assert [row["title"] for row in core.library.list_sources() if not row["active"]] == []


def test_the_next_start_takes_an_older_waiting_source_into_use(server: Any) -> None:
    core, base = server
    _cid, items = add(base, {"其他.txt": OTHER.decode()}, loose=False)
    assert sid_of(items["其他.txt"]) not in in_use(core)
    assert activate_staged(core) is True
    assert sid_of(items["其他.txt"]) in in_use(core)


def test_the_start_can_run_twice_and_leaves_out_what_the_person_took_away(server: Any) -> None:
    core, base = server
    cid, items = add(
        base,
        {"其他.txt": OTHER.decode(), "刪掉.txt": "一份要刪掉的筆記。\n", "關掉.txt": "一份關掉的筆記。\n"},
        loose=False,
    )
    gone, off = sid_of(items["刪掉.txt"]), sid_of(items["關掉.txt"])
    assert post(base, f"/v1/library/sources/{gone}/delete", {"confirm": True})[0] == 200
    assert post(base, f"/v1/library/sources/{off}/deactivate", {})[0] == 200
    private, mine = add(base, {"私人.txt": "私人的一頁。\n"}, loose=False)
    assert post(base, f"/v1/collections/{private}/confirm", {"routes": {"私人.txt": "personal"}})[0] == 200

    for _ in range(2):
        assert activate_staged(core) is True
        assert in_use(core) == {sid_of(items["其他.txt"])}
    assert core.collections.get(cid, core.workspace_id)["summary"]["activated"] == 1
    assert sid_of(mine["私人.txt"]) not in in_use(core)


@pytest.mark.parametrize("clock", ["right", "20 ms back"])
@pytest.mark.parametrize("step", ["inventory", "promote", "queue", "mark"])
def test_a_stop_at_any_step_ends_in_the_same_state_after_the_next_start(
    server: Any, monkeypatch: pytest.MonkeyPatch, step: str, clock: str
) -> None:
    core, base = server
    turn_on(base)
    given = datetime.fromisoformat(core.auto_growth.grant()["authorization"]["at"]).timestamp()
    cid = post(base, "/v1/collections", {"name": "", "loose_is_new": True})[1]["collection"]["id"]
    for name, text in {"甲.txt": "甲的筆記。\n", "乙.txt": "乙的筆記。\n"}.items():
        assert put(base, cid, name, text.encode())[0] == 201

    def stop(*_args: Any, **_kw: Any) -> Any:
        raise OSError("the program stopped")

    staged: list[int] = []
    real = core.collections._stage

    def one_file(*args: Any, **kw: Any) -> Any:
        if staged:
            stop()
        staged.append(1)
        return real(*args, **kw)

    where = {
        "inventory": (core.collections, "_stage", one_file),
        "promote": (routes, "_shelve_activated", stop),
        "queue": (core.auto_growth, "_missing", stop),
        "mark": (core.collections, "mark_activated", stop),
    }[step]
    with monkeypatch.context() as patch:
        patch.setattr(*where)
        try:
            routes._on_arrival(core, cid, core.collections.inventory(cid, core.workspace_id))
        except OSError:
            pass
    if step == "queue":  # a stop there also means that the mark was never written
        state = core.collections._load(cid, core.workspace_id)
        for item in state["items"]:
            item.pop("activated", None)
        core.collections._save(state)
    if clock == "20 ms back":
        for path in safe_scope_dir(core.knowledge.root, core.workspace_id).glob("bundle.workspace.*.yaml"):
            os.utime(path, (given - 0.02, given - 0.02))

    assert activate_staged(core) is True
    items = by_path(core.collections.get(cid, core.workspace_id))
    ids = {sid_of(items[name]) for name in ("甲.txt", "乙.txt")}
    assert in_use(core) == ids and all(items[name]["activated"] for name in ("甲.txt", "乙.txt"))
    assert {i["id"] for i in core.auto_growth.queue().pending()} == {
        f"{kind}:{sid}" for kind in ("growth", "refine") for sid in ids
    }
    assert core.router.providers["qwen"].calls == []


def test_a_source_in_use_before_the_switch_is_marked_and_not_sent(server: Any) -> None:
    """「只整理之後加入的」 stays true for a source whose collection file never got its mark."""
    core, base = server
    _cid, items = add(base, {"其他.txt": OTHER.decode()}, loose=False)
    run_id = items["其他.txt"]["run_id"]
    assert post(base, f"/v1/knowledge/{run_id}/activate", {})[0] == 200
    turn_on(base)
    assert activate_staged(core) is True
    assert core.auto_growth.queue().pending() == []
    assert core.collections.unfinished(core.workspace_id) == []


def test_the_person_turns_a_source_off_and_on_again(server: Any) -> None:
    core, base = server
    _cid, items = add(base, {"定價.txt": NOTE.decode()})
    sid = sid_of(items["定價.txt"])

    def found() -> bool:
        ws = core.workspace_id
        return bool(core.assembler.knowledge_retriever.retrieve(request_text="定價的三個原則", workspace_id=ws))

    assert found() and source(base, sid)["off"] is False
    assert post(base, f"/v1/library/sources/{sid}/deactivate", {})[0] == 200
    assert not found() and sid in core.library.withdrawn_refs(core.workspace_id)
    shown = source(base, sid)
    assert (shown["off"], shown["active"]) == (True, False)
    assert [(r["title"], r["off"]) for r in core.library.list_sources()] == [("定價", True)]
    assert core.auto_growth._source_check()(sid) == "source_not_active"

    assert post(base, f"/v1/knowledge/{items['定價.txt']['run_id']}/activate", {})[0] == 200
    assert found() and source(base, sid)["off"] is False

    assert post(base, f"/v1/library/sources/{sid}/deactivate", {})[0] == 200
    add(base, {"定價.txt": NOTE.decode()})
    assert not found() and source(base, sid)["off"] is True
    assert post(base, "/v1/library/sources/source.ingest.nobody/deactivate", {})[0] == 404


def test_a_stop_between_the_mark_and_the_archive_of_a_turn_off_is_finished(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    _cid, items = add(base, {"定價.txt": NOTE.decode()})
    sid = sid_of(items["定價.txt"])
    with monkeypatch.context() as patch:
        patch.setattr(routes, "archive_off", lambda _core: None)
        routes.turn_off(core, sid)
    assert sid in in_use(core)
    assert activate_staged(core) is True
    assert sid not in in_use(core) and source(base, sid)["off"] is True


def test_shelf_rows_from_before_the_off_field_still_load(server: Any) -> None:
    core, base = server
    _cid, items = add(base, {"定價.txt": NOTE.decode()})
    sid = sid_of(items["定價.txt"])
    assert all("off" not in row for row in core.library._stored_rows())
    core.library.rename(sid, "新名字")
    core.library.set_off([sid], True)
    assert source(base, sid)["title"] == "新名字" and core.library.off_ids() == {sid}


def test_the_page_says_when_the_text_looks_broken_and_an_old_wrong_flag_goes_away(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    _cid, items = add(base, {"亂碼.txt": GARBLED})
    assert source(base, sid_of(items["亂碼.txt"]))["text_quality"]["low_quality"] is True
    wrong = {"version": "quality.v3", "low_quality": True, "flags": ["single_letter_word_ratio"], "metrics": {}}
    with monkeypatch.context() as patch:
        patch.setattr(pipeline, "text_quality", lambda _text: wrong)
        _cid, items = add(base, {"檔案.txt": LABELLED})
    sid = sid_of(items["檔案.txt"])
    stored = core.library._find_source(sid).metadata["text_quality"]
    assert stored["low_quality"] is True and source(base, sid)["text_quality"]["low_quality"] is False


def test_nothing_leaves_when_sending_is_off_and_the_page_says_why(server: Any) -> None:
    core, base = server
    _cid, items = add(base, {"定價.txt": NOTE.decode()})
    drain(core)
    shown = source(base, sid_of(items["定價.txt"]))["auto_growth"]
    assert core.router.providers["qwen"].calls == [] and shown["refine"]["reason"] == "off"
    assert shown["organize"] == {"state": None, "reason": None, "until": None}


@pytest.mark.parametrize("answer", ["nothing", "new region"])
def test_a_source_sai_cannot_place_is_organised_and_stays_unplaced(server: Any, answer: str) -> None:
    core, base = server
    names = [{"new_region": "開店"}] if answer == "new region" else []
    _answer_organize(core.router, lambda rows: [{"source_id": r["id"], **name} for r in rows for name in names])
    turn_on(base)
    _cid, items = add(base, {"定價.txt": NOTE.decode()})
    sid = sid_of(items["定價.txt"])
    assert source(base, sid)["auto_growth"]["organize"]["state"] == "pending"
    drain(core)
    shown = source(base, sid)
    assert shown["primary_region"] is None and shown["auto_growth"]["refine"]["state"] == "done"
    want = {"state": "done", "reason": "new_region" if answer == "new region" else None, "until": None}
    assert shown["auto_growth"]["organize"] == want


def test_a_stop_before_the_placing_is_finished_by_the_next_worker(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, base = server
    region = _region(core, "定價")
    asked = _answer_organize(core.router, lambda rows: [{"source_id": r["id"], "region_id": region.id} for r in rows])
    turn_on(base)
    _cid, items = add(base, {"定價.txt": NOTE.decode()})
    sid = sid_of(items["定價.txt"])
    with monkeypatch.context() as patch:
        patch.setattr(core.library_reorg, "place_unplaced", list)
        drain(core)
    assert source(base, sid)["primary_region"] is None
    calls = len(asked)
    core.auto_growth.release()
    core.auto_growth = AutoGrowth(core)
    drain(core)
    core.auto_growth.release()
    assert source(base, sid)["primary_region"]["id"] == region.id and len(asked) == calls


def test_activating_again_loses_no_concept_added_since(server: Any) -> None:
    """The next start activates a source whose mark was lost, and 重新啟用 brings back an archived one."""
    core, base = server
    cid, items = add(base, {"定價.txt": NOTE.decode()})
    run = str(items["定價.txt"]["run_id"])
    path = safe_scope_dir(core.knowledge.root, core.workspace_id) / f"bundle.workspace.{run}.yaml"
    bundle = load_knowledge_bundle(path)
    bundle.concepts.append(
        Concept(id="concept.later", canonical_name="後來加的", source_refs=[sid_of(items["定價.txt"])])
    )
    path.write_text(yaml.safe_dump(bundle.model_dump(mode="json"), allow_unicode=True), encoding="utf-8")

    def kept() -> bool:
        return "concept.later" in {concept.id for concept in load_knowledge_bundle(path).concepts}

    state = next(core.collections.root.rglob(f"{cid}.json"))
    state.write_text(
        state.read_text(encoding="utf-8").replace('"activated": true', '"activated": false'), encoding="utf-8"
    )
    assert activate_staged(core) and kept()

    assert post(base, f"/v1/library/sources/{sid_of(items['定價.txt'])}/deactivate", {})[0] == 200
    assert not path.is_file()
    assert post(base, f"/v1/knowledge/{run}/activate", {})[0] == 200
    assert kept()

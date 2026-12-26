"""SAI-771: whether a source was in use before the standing consent is read from the consent, not from file times or a
clock. Every test plants the wrong order of times; none waits for the clock."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge import auto_growth, standing_grant
from sai.knowledge.standing_grant import renewed_row
from sai.knowledge.workspace_store import safe_scope_dir
from sai.runtime.routes import collections as routes
from sai.runtime.staged_activation import _before_switch, activate_staged
from tests.knowledge.test_auto_growth import Model, ask_on, http, shown, turn_off, turn_on, use
from tests.knowledge.test_intake_collection import by_path, post, put
from tests.knowledge.test_lib_grant_chain_001 import _router
from tests.test_audit_corr_001 import _serve

HOUR = timedelta(hours=1)


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Any]:
    httpd, core, url = _serve(tmp_path)
    core.growth.enabled = True
    use(core, _router())
    core.router.providers["qwen"] = Model("qwen", "qwen-a")
    yield core, url
    httpd.shutdown()
    core.auto_growth.release()


def stopped_import(
    core: Any, base: str, monkeypatch: pytest.MonkeyPatch, name: str, at: str = "_shelve_activated"
) -> str:
    """An import that stopped after the source came into Knowledge, before the queue and the mark. `at` is the step
    that did not run."""

    def stop(*_args: Any, **_kw: Any) -> Any:
        raise OSError("the program stopped")

    cid = post(base, "/v1/collections", {"name": "", "loose_is_new": True})[1]["collection"]["id"]
    assert put(base, cid, name, f"{name}的筆記。\n".encode())[0] == 201
    with monkeypatch.context() as patch:
        patch.setattr(routes, at, stop)
        routes._on_arrival(core, cid, core.collections.inventory(cid, core.workspace_id))
    item = by_path(core.collections.get(cid, core.workspace_id))[name]
    assert not item.get("activated")
    return f"source.ingest.{item['run_id']}"


def consent(core: Any, base: str) -> dict[str, Any]:
    """The stored consent: an HTTP answer leaves `authorization` out."""
    turn_on(base)
    return dict(core.auto_growth.grant())


def file_time(core: Any, sid: str, grant: dict[str, Any], delta: timedelta) -> None:
    run_id = sid.removeprefix("source.ingest.")
    path = safe_scope_dir(core.knowledge.root, core.workspace_id) / f"bundle.workspace.{run_id}.yaml"
    at = (datetime.fromisoformat(grant["authorization"]["at"]) + delta).timestamp()
    os.utime(path, (at, at))


def clock(patch: pytest.MonkeyPatch, delta: timedelta) -> None:
    real = auto_growth._now
    patch.setattr(auto_growth, "_now", lambda: real() + delta)


def queued(core: Any) -> set[str]:
    return {str(i["source_id"]) for i in core.auto_growth.queue().pending()}


def without_list(core: Any, **damaged: Any) -> None:
    """Rewrites the stored consents to the shape they had before `in_use`, or with a damaged `in_use`."""
    path = core.library_jobs.grants_file
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    for row in rows:
        row.pop("in_use", None)
        row.update(damaged)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


@pytest.mark.parametrize("delta", [-timedelta(milliseconds=20), -HOUR, HOUR], ids=["20ms before", "before", "after"])
def test_a_source_added_after_the_consent_is_queued_whatever_its_file_time(
    server: Any, monkeypatch: pytest.MonkeyPatch, delta: timedelta
) -> None:
    core, base = server
    grant = consent(core, base)
    sid = stopped_import(core, base, monkeypatch, "新的.txt")
    file_time(core, sid, grant, delta)
    assert activate_staged(core) is True
    assert queued(core) == {sid}
    assert core.collections.unfinished(core.workspace_id) == []


@pytest.mark.parametrize("delta", [-HOUR, HOUR], ids=["before", "restored from a backup"])
def test_a_source_in_use_at_the_consent_is_only_marked_whatever_its_file_time(
    server: Any, monkeypatch: pytest.MonkeyPatch, delta: timedelta
) -> None:
    core, base = server
    sid = stopped_import(core, base, monkeypatch, "舊的.txt")
    file_time(core, sid, consent(core, base), delta)
    assert activate_staged(core) is True
    assert queued(core) == set()
    assert core.collections.unfinished(core.workspace_id) == []


def test_a_consent_given_again_after_the_clock_went_back_is_the_one_in_force(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    turn_off(base, turn_on(base))
    between = stopped_import(core, base, monkeypatch, "關著時加的.txt")
    with monkeypatch.context() as patch:
        clock(patch, -HOUR)
        given = turn_on(base)
        second = core.auto_growth.grant()
        assert second["id"] == given["id"] and shown(base)["on"] is True
    after = stopped_import(core, base, monkeypatch, "之後加的.txt")
    file_time(core, after, second, -HOUR)
    assert activate_staged(core) is True
    assert queued(core) == {after} and between in second["in_use"]


def test_a_second_consent_after_the_clock_went_back_organises_no_older_source(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    turn_on(base)
    cid = post(base, "/v1/collections", {"name": "", "loose_is_new": True})[1]["collection"]["id"]
    assert put(base, cid, "舊的.txt", "舊的筆記。\n".encode())[0] == 201
    post(base, f"/v1/collections/{cid}/inventory", {})
    first = core.auto_growth.grant()
    assert [row["title"] for row in core.auto_growth._organize_rows(first)] == ["舊的"]
    clock(monkeypatch, -HOUR)
    second = consent(core, base)
    assert core.auto_growth._organize_rows(second) == []


def test_a_consent_from_before_the_list_gets_one_and_never_sends_an_older_source(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    older = stopped_import(core, base, monkeypatch, "舊的.txt")
    grant = consent(core, base)
    file_time(core, older, grant, HOUR)
    without_list(core)
    for _ in range(2):
        assert activate_staged(core) is True
    assert queued(core) == set()
    assert core.auto_growth.grant() == {**grant, "in_use": [older]}
    assert len(core.library_jobs.grants_file.read_text(encoding="utf-8").splitlines()) == 2

    newer = stopped_import(core, base, monkeypatch, "新的.txt")
    file_time(core, newer, grant, -HOUR)
    assert activate_staged(core) is True
    assert queued(core) == {newer}


def test_the_list_of_an_older_consent_leaves_out_what_came_under_it(server: Any) -> None:
    core, base = server
    turn_on(base)
    cid = post(base, "/v1/collections", {"name": "", "loose_is_new": True})[1]["collection"]["id"]
    assert put(base, cid, "新的.txt", "新的筆記。\n".encode())[0] == 201
    post(base, f"/v1/collections/{cid}/inventory", {})
    without_list(core)
    assert activate_staged(core) is True
    grant = core.auto_growth.grant()
    assert grant["in_use"] == [] and len(core.auto_growth._organize_rows(grant)) == 1


def test_the_list_keeps_the_period_of_a_renewed_consent(server: Any) -> None:
    core, base = server
    grant = consent(core, base)
    core.library_jobs._append(core.library_jobs.grants_file, renewed_row(grant))
    renewed = core.auto_growth.grant()
    assert renewed["expires_at"] > grant["expires_at"] and renewed["in_use"] == []
    without_list(core)
    assert activate_staged(core) is True
    assert core.auto_growth.grant() == renewed


def test_a_withdrawn_consent_from_before_the_list_stays_as_it_is(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, base = server
    turn_off(base, turn_on(base))
    without_list(core)
    before = core.library_jobs.grants_file.read_bytes()
    stopped_import(core, base, monkeypatch, "新的.txt")
    assert activate_staged(core) is True
    assert core.library_jobs.grants_file.read_bytes() == before and queued(core) == set()


@pytest.mark.parametrize("value", ["", {}, "source", None, 5, ["source.ingest.x", 5]], ids=repr)
def test_a_damaged_list_counts_as_missing_and_sends_nothing(
    server: Any, monkeypatch: pytest.MonkeyPatch, value: Any
) -> None:
    core, base = server
    older = stopped_import(core, base, monkeypatch, "舊的.txt")
    turn_on(base)
    without_list(core, in_use=value)
    assert http("GET", f"{base}/v1/library/sources/{older}")[0] == 200
    assert _before_switch(core, older.removeprefix("source.ingest.")) is True
    assert activate_staged(core) is True
    assert queued(core) == set() and core.auto_growth.grant()["in_use"] == [older]


@pytest.mark.parametrize("damaged", [False, True])
def test_a_provider_change_in_settings_keeps_the_list_of_the_person_s_consent(
    server: Any, monkeypatch: pytest.MonkeyPatch, damaged: bool
) -> None:
    core, base = server
    older = stopped_import(core, base, monkeypatch, "舊的.txt")
    given = consent(core, base)
    newer = stopped_import(core, base, monkeypatch, "新的.txt")
    if damaged:
        without_list(core)
    assert post(base, "/v1/providers/chain", {"order": ["local_openai_compatible", "qwen"]})[0] == 200
    changed = core.auto_growth.grant()
    assert changed["id"] != given["id"] and changed["provider"] == "local_openai_compatible"
    assert changed["in_use"] == (sorted([older, newer]) if damaged else [older])
    assert activate_staged(core) is True
    assert queued(core) == (set() if damaged else {newer})


def test_a_consent_the_person_gives_again_has_its_own_list(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, base = server
    turn_on(base)
    between = stopped_import(core, base, monkeypatch, "中間的.txt")
    assert consent(core, base)["in_use"] == [between]


def test_a_file_that_knowledge_has_not_read_yet_is_in_the_list(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, base = server
    sid = stopped_import(core, base, monkeypatch, "剛寫好的.txt", at="still_wanted")
    assert sid not in core.library._active_ids()
    assert consent(core, base)["in_use"] == [sid]


def test_a_source_in_a_file_with_another_name_is_in_the_list(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, base = server
    sid = stopped_import(core, base, monkeypatch, "舊的.txt")
    path = safe_scope_dir(core.knowledge.root, core.workspace_id) / f"bundle.workspace.{sid[14:]}.yaml"
    path.rename(path.with_name("notes.yaml"))
    core.knowledge.reload()
    assert consent(core, base)["in_use"] == [sid]


def test_a_list_that_cannot_be_read_leaves_the_earlier_consent_on(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, base = server
    first = consent(core, base)

    def broken(*_args: Any) -> Any:
        raise OSError("the folder cannot be read")

    monkeypatch.setattr(standing_grant, "in_use", broken)
    assert ask_on(base)[0] == 500
    assert core.auto_growth.grant() == first and shown(base)["on"] is True


def test_no_answer_carries_the_list(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, base = server
    sid = stopped_import(core, base, monkeypatch, "舊的.txt")
    grant = turn_on(base)
    assert core.auto_growth.grant()["in_use"] == [sid]
    url = f"{base}/v1/library/grants/{grant['id']}"
    answers = [grant, shown(base)["grant"], http("GET", url)[1]["grant"], post(url, "/revoke", {})[1]["grant"]]
    assert [answer["id"] for answer in answers] == [grant["id"]] * 4
    assert not any("in_use" in answer for answer in answers)

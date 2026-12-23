"""The standing grant at its edges: a lost region essence is listed, an undated grant takes no backlog, and a provider
billed per use needs a limit the person gave.

Synthetic providers on a real router and a real HTTP server. No network, no keys, no paid calls.
"""

from __future__ import annotations

import json
import threading
from typing import Any

import pytest

from sai.knowledge.auto_growth import AutoGrowth
from sai.runtime import essence, standing_runs
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_claim_store_library import regions
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_sai675_standing_grant import JSON, _lead

server = ag.server  # the runtime fixture of test_auto_growth


def _region(core: Any, base: str, name: str = "工作") -> tuple[str, str]:
    [sid] = ag.import_files(base, {"a.html": "甲"})
    (region,) = regions(core.library, name)
    core.library.move_to_region(sid, region)
    return region, sid


def _press(base: str, region: str) -> dict[str, Any]:
    return post(base, "/v1/essence", {"region_id": region, "standing": True})[1]


def _row(region: str, reason: str, name: str = "工作") -> dict[str, Any]:
    return {"source_id": "", "step": "essence", "reason": reason, "region_id": region, "region_name": name}


def test_a_lost_region_essence_is_listed_by_name_until_a_later_press_is_answered(server: Any) -> None:
    core, base, router = server
    ag.turn_on(base)
    region, _sid = _region(core, base)
    qwen = router.providers["qwen"]
    qwen.errors = ["TIMEOUT"]
    assert _press(base, region)["error"] == "uncertain"
    assert ag.shown(base)["uncertain"] == [_row(region, "TIMEOUT")]

    qwen.errors = ["RATE_LIMITED"] * 10
    assert _press(base, region)["error"] == "standing_stopped"
    assert ag.shown(base)["uncertain"] == [_row(region, "TIMEOUT")], "a refused press answers nothing"

    qwen.errors = []
    router.health._routes.clear()
    _press(base, region)
    assert ag.shown(base)["uncertain"] == []


def test_a_region_essence_cut_off_by_a_stop_is_listed_and_never_sent_by_the_queue(
    server: Any, monkeypatch: Any
) -> None:
    core, base, router = server
    ag.turn_on(base)
    region, _sid = _region(core, base)
    ag.drain(core)
    auto, qwen = core.auto_growth, router.providers["qwen"]
    at_the_send: list[bytes] = []
    qwen.before = lambda: at_the_send.append(auto.file.read_bytes())
    _press(base, region)
    qwen.before = None
    calls = len(qwen.calls)

    auto.file.write_bytes(at_the_send[0])
    auto.release()
    core.auto_growth = again = AutoGrowth(core)
    monkeypatch.setattr(again, "_queue_organize", lambda: None)
    try:
        while again.run_next():
            pass
        assert ag.shown(base)["uncertain"] == [_row(region, "interrupted")]
        assert len(qwen.calls) == calls
    finally:
        again.release()


def test_a_second_press_that_sends_nothing_keeps_the_mark_of_the_one_still_waiting(
    server: Any, monkeypatch: Any
) -> None:
    core, base, router = server
    ag.turn_on(base)
    region, _sid = _region(core, base)
    during: list[str] = []

    def second_press() -> None:
        with monkeypatch.context() as patch:
            patch.setattr(essence, "respond", lambda *_args, **_kwargs: {"ok": False, "error": "not_sent"})
            standing_runs.essence(core, {"region_id": region})
        during.append(core.auto_growth.queue().items[f"essence:region:{region}"]["state"])

    router.providers["qwen"].before = second_press
    _press(base, region)
    assert during and set(during) == {"sent"}


def _press_that_sends_nothing(core: Any, region: str, monkeypatch: Any, meanwhile: Any) -> None:
    """One press whose guard lets nothing out, while `meanwhile` runs between its start and its end."""

    def respond(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        patch.undo()
        meanwhile()
        return {"ok": False, "error": "not_sent"}

    with monkeypatch.context() as patch:
        patch.setattr(essence, "respond", respond)
        standing_runs.essence(core, {"region_id": region})


def test_a_press_that_sends_nothing_keeps_the_mark_of_one_that_sent_after_it_began(
    server: Any, monkeypatch: Any
) -> None:
    core, base, router = server
    ag.turn_on(base)
    region, _sid = _region(core, base)
    ag.drain(core)
    sent, go_on = threading.Event(), threading.Event()

    def wait_for_the_answer() -> None:
        sent.set()
        assert go_on.wait(20)

    router.providers["qwen"].before = wait_for_the_answer
    other = threading.Thread(target=standing_runs.essence, args=(core, {"region_id": region}))

    def the_other_press_sends() -> None:
        other.start()
        assert sent.wait(20)

    try:
        _press_that_sends_nothing(core, region, monkeypatch, the_other_press_sends)
        state = core.auto_growth.queue().items[f"essence:region:{region}"]["state"]
    finally:
        go_on.set()
        other.join(20)
    assert state == "sent"


@pytest.mark.parametrize(("errors", "listed"), [(["TIMEOUT"], True), ([], False)])
def test_a_press_that_sends_nothing_keeps_the_outcome_another_press_wrote_meanwhile(
    server: Any, monkeypatch: Any, errors: list[str], listed: bool
) -> None:
    core, base, router = server
    ag.turn_on(base)
    region, _sid = _region(core, base)
    qwen = router.providers["qwen"]
    if not listed:
        qwen.errors = ["TIMEOUT"]
        _press(base, region)
        router.health._routes.clear()

    def the_other_press_ends() -> None:
        qwen.errors = list(errors)
        standing_runs.essence(core, {"region_id": region})

    _press_that_sends_nothing(core, region, monkeypatch, the_other_press_ends)
    assert ag.shown(base)["uncertain"] == ([_row(region, "TIMEOUT")] if listed else [])


def _restart(core: Any, monkeypatch: Any, rows: bytes) -> AutoGrowth:
    """Sai stopped when the queue file held `rows`, then started again."""
    core.auto_growth.file.write_bytes(rows)
    core.auto_growth.release()
    core.auto_growth = again = AutoGrowth(core)
    monkeypatch.setattr(again, "_queue_organize", lambda: None)
    while again.run_next():
        pass
    return again


@pytest.mark.parametrize("between", [[], ["TIMEOUT"]])
def test_a_press_still_waiting_when_sai_stops_is_listed_although_another_press_was_answered(
    server: Any, monkeypatch: Any, between: list[str]
) -> None:
    """`between`: how a press ended after the waiting one was sent and before the answered one."""
    core, base, router = server
    ag.turn_on(base)
    region, _sid = _region(core, base)
    ag.drain(core)
    auto, qwen = core.auto_growth, router.providers["qwen"]
    sent, go_on = threading.Event(), threading.Event()

    def wait_for_the_answer() -> None:
        qwen.before = None
        sent.set()
        assert go_on.wait(20)

    qwen.before = wait_for_the_answer
    waiting = threading.Thread(target=standing_runs.essence, args=(core, {"region_id": region}))
    waiting.start()
    try:
        assert sent.wait(20)
        if between:
            qwen.errors = list(between)
            _press(base, region)
            router.health._routes.clear()
        qwen.errors = []
        _press(base, region)
        at_the_stop = auto.file.read_bytes()
        assert ag.shown(base)["uncertain"] == [], "while Sai runs the answered press is the outcome"
    finally:
        go_on.set()
        waiting.join(20)
    assert auto.queue().items[f"essence:region:{region}"]["state"] == "done"
    after_both = auto.file.read_bytes()

    calls = len(qwen.calls)
    again = _restart(core, monkeypatch, at_the_stop)
    try:
        assert ag.shown(base)["uncertain"] == [_row(region, "interrupted")]
        again = _restart(core, monkeypatch, after_both)
        assert ag.shown(base)["uncertain"] == [], "both presses were answered"
        assert len(qwen.calls) == calls, "nothing is sent again"
    finally:
        again.release()


def test_an_answered_essence_stored_before_rows_named_the_waiting_sends_still_loads(
    server: Any, monkeypatch: Any
) -> None:
    core, base, _router = server
    grant = ag.turn_on(base)
    region, _sid = _region(core, base)
    ag.drain(core)
    auto = core.auto_growth
    item = {"id": f"essence:region:{region}", "step": "essence", "source_id": "", "origin": "person"}
    auto._write("item", {**item, "state": "skipped", "reason": "not_sent"})
    auto._write("send", {"id": "send_old", "item": item["id"], "grant_id": grant["id"], "tokens": 10})
    auto._write("item", {**item, "state": "done", "reason": None})
    again = _restart(core, monkeypatch, auto.file.read_bytes())
    try:
        assert again.queue().items[item["id"]]["state"] == "done"
        assert ag.shown(base)["uncertain"] == []
    finally:
        again.release()


def test_a_deleted_region_leaves_the_list(server: Any) -> None:
    core, base, router = server
    ag.turn_on(base)
    region, _sid = _region(core, base)
    router.providers["qwen"].errors = ["TIMEOUT"]
    _press(base, region)
    assert core.domain_candidates.reject(region, workspace_id=core.workspace_id)
    assert ag.shown(base)["uncertain"] == []


def test_an_uncertain_essence_stored_without_its_region_still_loads(server: Any) -> None:
    core, base, _router = server
    ag.turn_on(base)
    old = {"id": "essence:0123456789ab", "step": "essence", "source_id": "", "state": "uncertain", "reason": "TIMEOUT"}
    core.auto_growth._write("item", {**old, "origin": "person"})
    body = ag.shown(base)
    assert body["counts"]["uncertain"] == 1 and body["uncertain"] == []


def test_a_grant_without_a_time_takes_no_source_queued_before_it(server: Any) -> None:
    core, base, _router = server
    grant = ag.turn_on(base)
    [sid] = ag.import_files(base, {"a.html": "甲"})
    auto = core.auto_growth
    assert [row["id"] for row in auto._organize_rows(grant)] == [sid]
    undated = {**grant, "id": "grant_undated", "at": None, "authorization": {}}
    assert auto._organize_rows(undated) == []


def test_a_provider_billed_per_use_gets_no_limit_the_person_did_not_give(server: Any, monkeypatch: Any) -> None:
    core, base, router = server
    _lead(router, monkeypatch, "openai")
    shown = ag.shown(base)["preview"]
    assert shown["provider"] == "openai" and shown["pay_per_use"] is True
    first_run = {"auto_organize": True, "provider": "openai", "egress_host": shown["egress_host"]}

    def start(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        return http("POST", f"{base}/v1/first-run", json.dumps(body).encode(), JSON)

    assert start(first_run) == (400, {"ok": False, "error": "max_tokens_required"})
    assert ag.ask_on(base) == (400, {"ok": False, "error": "max_tokens_required"})
    assert core.auto_growth.grant() is None and core.router.settings.first_run_done(core.workspace_id) is False

    assert start({**first_run, "max_tokens": 50_000})[0] == 200
    assert core.auto_growth.grant()["max_tokens"] == 50_000

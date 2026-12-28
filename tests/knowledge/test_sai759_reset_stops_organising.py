"""A reset or a restore replaces files only after the organise thread has ended, and the old job does not go on after it.

Synthetic providers on the real router. No network, no keys, no paid calls.
"""

from __future__ import annotations

import contextlib
import functools
import math
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge import library_reorg
from sai.knowledge.job_rows import WORLD_RESET
from sai.knowledge.library_jobs import (
    FAILED,
    FILE_UNREADABLE,
    NO_MODEL_YET,
    PENDING,
    RUNNING,
    SUCCEEDED,
    WAITING_APPROVAL,
)
from sai.runtime import world_reset
from sai.runtime.cognition_worker import Workers
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_sai229_chain_refusals import _new_job, _unplaced
from tests.knowledge.test_sai736_paid_batch_once import _record
from tests.knowledge.test_sai738_missed_pickup import _refined, _unreadable, _until
from tests.knowledge.test_sai785_paid_answer_waits import _Disk

server = ag.server  # the runtime fixture of test_auto_growth

Action = Callable[[], Any]


def _threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name == "library-jobs" and t.is_alive()]


def _files(core: Any) -> dict[Path, bytes]:
    """Every file a reset replaces, and the files of the organise jobs."""
    stores = [store.file_path() for store in core.world_reset._stores() if hasattr(store, "file_path")]
    jobs = core.library_jobs
    every = [*stores, jobs.jobs_file, jobs.grants_file, core.library_reorg.file]
    return {path: path.read_bytes() for path in every if path.exists()}


@pytest.fixture
def live(server: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Any]:
    service = server[0].world_reset
    monkeypatch.setattr(service, "_snapshot_root", tmp_path / "snapshots")
    for store in (
        service.personal_context,
        service.domain_signals,
        service.domain_candidates,
        service.domain_placements,
    ):
        monkeypatch.setattr(store, "_persist", True)  # a reset works on files only
        monkeypatch.setattr(store, "_persist_dir", tmp_path / "world")
    core, router, region, ids = _refined(server, monkeypatch, "甲乙")
    ag.turn_off(server[1], core.auto_growth.grant())
    yield core, router, region, ids
    core.workers.stop()


@pytest.fixture(params=["reset", "restore"])
def swap(request: Any, live: Any) -> Action:
    service = live[0].world_reset
    if request.param == "reset":
        return lambda: service.reset(actor="test", confirm=world_reset.RESET_CONFIRM_VALUE)
    taken = service.snapshot(actor="test").snapshot_id
    return lambda: service.restore(snapshot_id=taken, actor="test")


def _replaced(monkeypatch: pytest.MonkeyPatch, then: Action = lambda: None) -> list[int]:
    """How many organise threads were alive as each file was replaced."""
    alive: list[int] = []
    real = world_reset._atomic_replace

    def replace(path: Path, text: str) -> None:
        alive.append(len(_threads()))
        then()
        real(path, text)

    monkeypatch.setattr(world_reset, "_atomic_replace", replace)
    return alive


def _hold(monkeypatch: pytest.MonkeyPatch, owner: Any, name: str) -> tuple[threading.Event, threading.Event]:
    """The next call of owner.name waits: (it has begun, let it go on)."""
    begun, go_on, real = threading.Event(), threading.Event(), getattr(owner, name)

    @functools.wraps(real)  # the router reads the signature
    def held(*args: Any, **kwargs: Any) -> Any:
        begun.set()
        assert go_on.wait(20)
        return real(*args, **kwargs)

    monkeypatch.setattr(owner, name, held)
    return begun, go_on


@pytest.mark.parametrize("busy", ["the model answers", "a source is placed"])
def test_files_are_replaced_only_after_the_organise_thread_ended(
    live: Any, swap: Action, monkeypatch: pytest.MonkeyPatch, busy: str
) -> None:
    core, router, region, _ids = live
    sent, jobs = _record(router, region), core.library_jobs
    owner = (router.providers["qwen"], "generate_request") if "model" in busy else (
        core.domain_placements, "record_or_reinforce")  # fmt: skip
    begun, go_on = _hold(monkeypatch, *owner)
    alive = _replaced(monkeypatch)
    job = _new_job(core)
    core.workers.start()
    assert begun.wait(20)

    swapping = threading.Thread(target=swap)
    swapping.start()
    swapping.join(1)
    early = list(alive)
    go_on.set()
    swapping.join(30)
    after, requests = _files(core), len(sent)

    assert early == [] and alive and set(alive) == {0}
    core.workers.start()
    assert not _until_changed(core, after, sent, requests), "the old job wrote or sent something after the swap"
    left = jobs.get(job["id"])
    assert left["state"] == SUCCEEDED or (left["state"], left["reason"]) == (WAITING_APPROVAL, WORLD_RESET)


def _until_changed(core: Any, before: dict[Path, bytes], sent: list[Any], requests: int) -> bool:
    end = threading.Event()
    for _ in range(15):
        if _files(core) != before or len(sent) != requests:
            return True
        end.wait(0.1)
    return False


@pytest.mark.parametrize("waits_for", [FILE_UNREADABLE, NO_MODEL_YET])
def test_a_job_that_waits_stops_and_does_not_go_on_after_the_swap(
    live: Any, swap: Action, monkeypatch: pytest.MonkeyPatch, waits_for: str
) -> None:
    core, router, region, ids = live
    sent, jobs, alive = _record(router, region), core.library_jobs, _replaced(monkeypatch)
    job = _new_job(core)
    chain = jobs.get_grant(job["grant_id"])["chain"]
    with _unreadable(core, *(ids if waits_for == FILE_UNREADABLE else [])):
        if waits_for == NO_MODEL_YET:
            jobs._unattended.add(job["id"])
            for model in chain:
                router.health.record_failure("qwen", model, code="RATE_LIMITED", retry_after_s=300)
        core.workers.start()
        assert _until(lambda: jobs.get(job["id"])["reason"] == waits_for) and _threads()
        swap()
    router.health.clear()
    after = _files(core)
    core.workers.start()

    assert alive and set(alive) == {0} and not _until_changed(core, after, sent, 0)
    left = jobs.get(job["id"])
    assert (left["state"], left["reason"]) == (WAITING_APPROVAL, WORLD_RESET)

    jobs.retry(job["id"])  # the person goes on with it
    assert _until(lambda: jobs.process(job["id"])["state"] == SUCCEEDED) and len(sent) == 2


def test_a_saved_answer_of_a_stopped_job_is_not_written_after_the_swap(
    live: Any, swap: Action, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, ids = live
    jobs, files = core.library_jobs, contextlib.ExitStack()

    def lost() -> None:
        files.enter_context(_unreadable(core, *ids))

    sent = _record(router, region, lost)
    job = _new_job(core)
    jobs.process(job["id"])
    assert [b["status"] for b in jobs.get(job["id"])["batches"]].count("answered") == 1 and len(sent) == 1
    jobs._save(jobs.get(job["id"]), state=WAITING_APPROVAL, reason="grant_expired")
    core.workers.start()
    swap()
    files.close()
    after = _files(core)
    jobs._looks.clear()  # the time to look has come
    core.workers.start()

    assert not _until_changed(core, after, sent, 1)
    left = jobs.get(job["id"])
    assert (left["state"], left["reason"]) == (WAITING_APPROVAL, WORLD_RESET)

    jobs.retry(job["id"])  # the person goes on with it
    assert _until(lambda: jobs.process(job["id"])["state"] == SUCCEEDED)
    assert sorted(sid for batch in sent for sid in batch) == sorted(ids), "no source is paid for twice"


@pytest.mark.parametrize("room", [True, False])
def test_a_paid_answer_whose_row_was_refused_is_kept_and_not_written_by_the_swap(
    live: Any, swap: Action, monkeypatch: pytest.MonkeyPatch, room: bool
) -> None:
    core, router, region, _ids = live
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", 2)
    jobs, alive = core.library_jobs, _replaced(monkeypatch)
    disk = _Disk(jobs, monkeypatch)
    sent = _record(router, region, lambda: setattr(disk, "left", math.inf))
    job = _new_job(core)
    core.workers.start()
    assert _until(lambda: disk.refused >= 2)
    if room:
        disk.left = 0
        swap()
        after = _files(core)
        core.workers.start()
        assert set(alive) == {0} and not _until_changed(core, after, sent, 1)
        left = jobs.get(job["id"])
        assert (left["state"], left["reason"]) == (WAITING_APPROVAL, WORLD_RESET)
        jobs.retry(job["id"])  # the person goes on with it
        jobs.start()
    else:
        with pytest.raises(world_reset.WorldResetError, match="could not be stopped"):
            swap()
        assert alive == []
        disk.left = 0

    assert _until(lambda: jobs.get(job["id"])["state"] == SUCCEEDED) and len(sent) == 1


def test_nothing_is_replaced_when_the_organise_thread_does_not_stop_in_time(
    live: Any, swap: Action, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, _ids = live
    monkeypatch.setattr(world_reset, "WORKER_STOP_TIMEOUT_S", 0.3)
    sent, jobs, alive = _record(router, region), core.library_jobs, _replaced(monkeypatch)
    begun, go_on = _hold(monkeypatch, router.providers["qwen"], "generate_request")
    job = _new_job(core)
    core.workers.start()
    assert begun.wait(20)
    before = _files(core)

    with pytest.raises(world_reset.WorldResetError, match="did not stop within"):
        swap()

    assert alive == [] and _files(core) == before
    go_on.set()
    assert _until(lambda: jobs.get(job["id"])["state"] == SUCCEEDED), "the job goes on, because nothing was replaced"
    assert len(sent) == 2 and _unplaced(core) == [] and len(_threads()) <= 1


def test_the_organise_page_starts_no_thread_during_the_swap(
    server: Any, live: Any, swap: Action, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, _ids = live
    sent, jobs = _record(router, region), core.library_jobs
    core.workers.start()

    def page() -> None:
        assert ag.http("GET", f"{server[1]}/v1/library/jobs")[0] == 200

    alive = _replaced(monkeypatch, page)
    _new_job(core)
    jobs.wake()
    swap()
    assert len(alive) > 1 and set(alive) == {0} and len(sent) <= 2


def test_a_stop_between_two_batches_goes_on_after_a_start(live: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region, ids = live
    jobs = core.library_jobs
    sent = _record(router, region, lambda: jobs._stopping.set())
    job = _new_job(core)
    jobs.start()
    assert _until(lambda: not _threads())
    left = jobs.get(job["id"])
    assert left["state"] == PENDING and [b["status"] for b in left["batches"]] == ["done", "pending"]

    jobs.start()

    assert _until(lambda: jobs.get(job["id"])["state"] == SUCCEEDED)
    assert sorted(sid for batch in sent for sid in batch) == sorted(ids) and _unplaced(core) == []


def test_no_naming_request_leaves_during_a_stop(live: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, _region, _ids = live
    jobs, job = core.library_jobs, _new_job(core)
    assert job["naming"]["status"] == "pending"
    asked: list[Any] = []
    monkeypatch.setattr(router.providers["qwen"], "generate_request", lambda *a, **_k: asked.append(a))
    jobs._stopping.set()

    left = jobs.process(job["id"])

    assert asked == [] and left["state"] == PENDING and left["naming"]["status"] == "pending"


def test_a_stop_leaves_the_next_job_as_it_is(live: Any) -> None:
    core, router, region, _ids = live
    jobs = core.library_jobs
    _record(router, region, lambda: jobs._stopping.set())
    job = _new_job(core)
    jobs._append(jobs.jobs_file, {**job, "id": "ljob_next"})
    rows = {row["id"]: row for row in jobs.list()}
    jobs.start()
    assert _until(lambda: not _threads())

    assert [row["id"] for row in jobs.list() if row == rows[row["id"]]] in ([job["id"]], ["ljob_next"])


def test_a_stop_reaches_every_worker_before_it_waits_for_the_first(live: Any) -> None:
    core, router, region, _ids = live
    begun, stopping = threading.Event(), threading.Event()

    class Slow:
        def stop(self, *, timeout: float) -> bool:
            stopping.set()
            time.sleep(min(timeout, 1.5))
            return True

    def first() -> None:
        begun.set()
        assert stopping.wait(20)

    sent = _record(router, region, first)
    _new_job(core)
    core.library_jobs.start()
    assert begun.wait(20)

    assert Workers(Slow(), core.library_jobs).stop(timeout=10)
    assert len(sent) == 1


def test_a_run_whose_end_could_not_be_saved_is_left_to_the_person(live: Any) -> None:
    core, router, region, ids = live
    jobs, files = core.library_jobs, contextlib.ExitStack()
    sent = _record(router, region, lambda: files.enter_context(_unreadable(core, *ids)))
    job = _new_job(core)
    with files:
        jobs.process(job["id"])
    jobs._save(jobs.get(job["id"]), state=RUNNING)
    jobs._broken.add(job["id"])

    jobs.leave_to_the_person()

    left = jobs.get(job["id"])
    assert (left["state"], left["reason"]) == (FAILED, WORLD_RESET) and len(sent) == 1


def test_a_job_that_a_stop_interrupted_waits_for_a_model_without_a_person(
    live: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, _ids = live
    jobs = core.library_jobs
    _record(router, region, lambda: jobs._stopping.set())
    job = _new_job(core)
    jobs.process(job["id"])
    jobs._stopping.clear()
    for model in jobs.get_grant(job["grant_id"])["chain"]:
        router.health.record_failure("qwen", model, code="QUOTA_EXHAUSTED")

    left = jobs.process(job["id"])

    assert (left["state"], left["reason"]) == (PENDING, NO_MODEL_YET)


def test_nothing_is_replaced_when_the_old_jobs_cannot_be_stopped(
    live: Any, swap: Action, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, alive = live[0], _replaced(monkeypatch)
    _new_job(core)
    before = _files(core)

    def full(*_a: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(core.library_jobs, "_append", full)

    with pytest.raises(world_reset.WorldResetError, match="could not be stopped"):
        swap()

    assert alive == [] and _files(core) == before

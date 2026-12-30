"""SAI-789: the letter, the self portrait and the questions about claims read what came later from the order in which it
was written. Each test turns the clock back one hour between two steps."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sai import changes
from sai.knowledge import claims, library_jobs
from sai.runtime import cognition_job, conversation, letter
from sai.runtime.cognition_job import PHASE_SUCCEEDED, CognitionJobStore
from tests.knowledge import test_library_jobs as lib
from tests.knowledge.test_contradictions import _two, model_opposes
from tests.test_self_portrait import make_core, messages_read, reply_citing, run, say, stores

__all__ = ["stores"]

WS = "workspace.local-default"
NOON = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
SENT, BACK = NOON + timedelta(minutes=1), NOON - timedelta(hours=1)
NEXT = NOON + timedelta(days=1)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Any:
    def turn(at: datetime) -> None:
        for module, name in ((changes, "_now"), (claims, "_now"), (cognition_job, "_utcnow")):
            monkeypatch.setattr(module, name, lambda: at.isoformat(timespec="seconds"))
        monkeypatch.setattr(conversation, "datetime", SimpleNamespace(now=lambda _zone: at))
        monkeypatch.setattr(library_jobs, "_now", lambda: at)

    turn(NOON)
    return turn


def change(name: str) -> str:
    row = changes.record_change(changes.SOURCE_PLACED, subject_kind="source", subject_id=name, summary=name)
    assert row is not None
    return str(row["id"])


def write(now: datetime, tally: Any = lambda *_: {}) -> dict[str, Any]:
    def writer(_system: str, prompt: str) -> tuple[str, str, dict[str, Any]]:
        ref = next(r["id"] for r in changes.ChangeLogStore().query(tenant_id=WS)["changes"] if r["id"] in prompt)
        body = {"paragraphs": [[{"text": "放好了一份。", "refs": [ref]}]], "insight": None, "questions": []}
        return json.dumps(body, ensure_ascii=False), "", {}

    told = letter.today_letter(tenant_id=WS, offset_minutes=0, writer=writer, context=[], tally=tally, now=now)
    assert told["status"] == "written"
    return told


def forget(change_id: str) -> None:
    path = changes.ChangeLogStore().path
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text("".join(line for line in lines if change_id not in line), encoding="utf-8")


# The letter


def test_the_numbers_of_the_letter_have_what_was_done_after_the_clock_went_back(tmp_path: Path, clock: Any) -> None:
    library, store, _ids, x, _y = _two(tmp_path)
    router = lib.FakeRouter()
    jobs, reorg, _service, ids = lib._setup(tmp_path / "jobs", router)
    router.reply = lib._reply(ids)
    chat = CognitionJobStore(persist_dir=tmp_path / "chat")
    core = SimpleNamespace(library=library, cognition_jobs=chat, library_jobs=jobs, workspace_id=WS)

    def talk(run_id: str) -> None:
        job = chat.enqueue(
            run_id=run_id, thread_id="t", workspace_id=WS, universe_id="u", user_text="q", assistant_text="a"
        )
        chat.update_phase(job.id, "growth", status=PHASE_SUCCEEDED)
        chat.mark_succeeded(job.id)

    def numbers(now: datetime) -> tuple[int, int]:
        change(now.isoformat())
        told = write(now, letter.store_tally(core))
        return told["contradictions"], told["background_jobs"]

    talk("first")
    assert numbers(SENT) == (0, 1)
    clock(BACK)
    talk("second")
    assert jobs.process(lib._job(jobs, reorg)[1]["id"])["state"] == library_jobs.SUCCEEDED
    assert model_opposes(library, store, x.region_ids[0]) == 2
    assert numbers(NEXT) == (1, 2)
    assert numbers(NEXT + timedelta(days=1)) == (0, 0)


def test_the_list_beside_the_letter_has_the_change_made_after_the_clock_went_back(clock: Any) -> None:
    first = change("FIRST")
    assert [row["id"] for row in write(SENT)["changes"]] == [first]
    clock(BACK)
    back = change("BACK")
    assert [row["id"] for row in write(NEXT)["changes"]] == [back]


@pytest.mark.parametrize("told_before", [True, False], ids=["an older change is left", "no change is left"])
def test_a_letter_whose_last_change_is_missing_does_not_lose_the_next(clock: Any, told_before: bool) -> None:
    if told_before:
        change("OLDER")
    last = change("LAST")
    write(SENT)
    clock(BACK)
    change("BACK")
    forget(last)
    assert write(NEXT)["total"] == 1


def test_a_letter_from_before_the_places_were_kept_still_loads_and_ends_by_its_time(clock: Any) -> None:
    chat = CognitionJobStore(persist=False)
    empty = SimpleNamespace(list=lambda **_: [], jobs_file=Path("none"))
    core = SimpleNamespace(cognition_jobs=chat, library_jobs=empty, library=None, workspace_id=WS)
    first = change("FIRST")
    write(SENT)
    path = letter.LetterStore().path
    row = json.loads(path.read_text(encoding="utf-8"))
    kept = {k: v for k, v in row.items() if k not in ("last_change_id", "change_ids", "tally_marks")}
    path.write_text(json.dumps(kept) + "\n", encoding="utf-8")
    assert [r["id"] for r in write(SENT)["changes"]] == [first]
    clock(NOON + timedelta(hours=1))
    job = chat.enqueue(run_id="r", thread_id="t", workspace_id=WS, universe_id="u", user_text="q", assistant_text="a")
    chat.update_phase(job.id, "growth", status=PHASE_SUCCEEDED)
    chat.mark_succeeded(job.id)
    later = change("LATER")
    told = write(NEXT, letter.store_tally(core))
    assert ([r["id"] for r in told["changes"]], told["background_jobs"]) == ([later], 1)


# The self portrait


def test_the_portrait_reads_what_was_said_after_the_clock_went_back(stores: Any, clock: Any) -> None:
    thread, _first = say(stores, "新訊息01")
    core, stub = make_core(stores, reply_citing("新訊息01"))
    run(core)
    clock(BACK)
    say(stores, "新訊息02", thread=thread)
    stub.reply = reply_citing("新訊息02")
    run(core)
    assert messages_read(stub.prompts[-1]) == ["02"]
    say(stores, "新訊息03", thread=thread)
    stub.reply = reply_citing("新訊息03")
    run(core)
    assert messages_read(stub.prompts[-1]) == ["03"]


def test_a_portrait_whose_last_chat_was_deleted_goes_on_from_the_same_place(stores: Any, clock: Any) -> None:
    say(stores, "新訊息01")
    gone, _message = say(stores, "新訊息02")
    core, stub = make_core(stores, reply_citing("新訊息02"))
    run(core)
    core.delete_thread(gone.id)
    clock(BACK)
    say(stores, "新訊息03")
    stub.reply = reply_citing("新訊息03")
    run(core)
    assert messages_read(stub.prompts[-1]) == ["03"]


# The questions about claims


def test_a_decision_made_after_the_clock_went_back_ends_the_question(tmp_path: Path, clock: Any) -> None:
    library, store, _ids, x, _y = _two(tmp_path)
    assert model_opposes(library, store, x.region_ids[0]) == 2
    (asked,) = [c for c in store.list() if c.question]
    clock(BACK)
    store.act(asked.id, "confirm", asked.version)
    assert [c.id for c in store.list() if c.question] == []


def test_two_claims_read_as_opposite_after_a_decision_are_asked_about(tmp_path: Path, clock: Any) -> None:
    library, store, _ids, x, _y = _two(tmp_path)
    store.act(x.id, "confirm", x.version)
    clock(BACK)
    assert model_opposes(library, store, x.region_ids[0]) == 2
    assert len([c for c in store.list() if c.question]) == 1

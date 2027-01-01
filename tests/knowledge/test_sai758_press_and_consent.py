"""A press or a retry goes on with a job: what leaves, to whom, under which consent, and how often the job looks again.

Synthetic providers on the real router. No network, no keys, no paid calls.
"""

from __future__ import annotations

import json
import random
import time
from collections.abc import Callable
from contextlib import ExitStack
from functools import partial
from typing import Any

import pytest

from sai.knowledge import job_loop, library_reorg
from sai.knowledge.job_rows import (
    CANCELLED,
    FILE_UNREADABLE,
    NO_MODEL_YET,
    PENDING,
    RUNNING,
    SUCCEEDED,
    WAITING_APPROVAL,
)
from sai.knowledge.library_reorg import ReorgError
from sai.models.schema import ModelRequest, ModelResponse
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_lib_grant_chain_001 import CHAIN
from tests.knowledge.test_sai229_chain_refusals import _new_job, _unplaced, _wait_is_over
from tests.knowledge.test_sai736_paid_batch_once import NOT_JSON, NOTHING_FITS, _drain, _record
from tests.knowledge.test_sai738_missed_pickup import _refined, _unreadable
from tests.knowledge.test_sai758_organise_tail import DAY, LOCAL, _batch_of, _job_view, _offer, _wait_for_a_model

server = ag.server  # the runtime fixture of test_auto_growth


@pytest.fixture
def pressed_only(server: Any, monkeypatch: pytest.MonkeyPatch) -> Callable[[str, int], Any]:
    """Sources that only a person organises: (core, router, region, ids). `size`: the sources of a batch."""

    def start(titles: str, size: int = 1) -> Any:
        core, router, region, ids = _refined(server, monkeypatch, titles)
        ag.turn_off(server[1], core.auto_growth.grant())
        _batch_of(size, monkeypatch)
        return core, router, region, ids

    return start


def _stopped(core: Any) -> dict[str, Any]:
    """A job whose provider was gone before its first request. Its own grant can still pay for a retry."""
    return core.library_jobs._save(_new_job(core), state=WAITING_APPROVAL, reason="provider_unavailable", naming=None)


def _limited(router: Any) -> None:
    for model in CHAIN:
        router.health.record_failure("qwen", model, code="RATE_LIMITED", retry_after_s=300)


def _prompts(router: Any, provider: str, answer: Callable[[], str] = lambda: NOTHING_FITS) -> list[str]:
    """Every prompt this provider gets, word for word."""
    prompts: list[str] = []

    def respond(req: ModelRequest, model: str | None = None) -> ModelResponse:
        prompts.append(req.prompt)
        return ModelResponse(text=answer(), provider=provider, model=model or "other-1", status="ok")

    router.providers[provider].generate_request = respond
    return prompts


def _titles(core: Any) -> dict[str, str]:
    return {s["id"]: s["title"] for s in core.library.list_sources()}


def _named_in(prompt: str, titles: dict[str, str]) -> set[str]:
    """The sources whose title or id this prompt holds. The naming request writes a title before the start of its text."""
    quoted = {sid: json.dumps(title, ensure_ascii=False)[:-1] for sid, title in titles.items()}
    return {sid for sid, title in quoted.items() if any(x in prompt for x in (f'{title}"', f"{title} | ", sid))}


# 1: a job that waits never runs again at once


def _suggest_first_of(router: Any, region: Any, first: str) -> list[list[str]]:
    new = {"proposals": [{"source_id": first, "new_region": "旅行", "region_name": "旅行"}]}
    return _record(router, region, json.dumps(new))


LOOK_IS_WRONG = "the look always says the job can go on"


@pytest.mark.parametrize("page_open", [False, True])
@pytest.mark.parametrize("batch", ["one has a suggestion", "all hidden", LOOK_IS_WRONG])
def test_a_waiting_job_runs_a_few_times_an_hour_whatever_its_batch_holds(
    server: Any, monkeypatch: pytest.MonkeyPatch, batch: str, page_open: bool
) -> None:
    core, router, region, [a, b] = _refined(server, monkeypatch, "甲乙")
    _batch_of(2, monkeypatch)
    jobs = core.library_jobs
    job = _stopped(core)
    if batch == "one has a suggestion":
        _suggest_first_of(router, region, a)
        _drain(core)
        assert [p["source_id"] for p in core.library_reorg.pending()] == [a]
    hidden = [b] if batch == "one has a suggestion" else [a, b]
    clock = [1000.0]
    monkeypatch.setattr(job_loop.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(job_loop.threading.Thread, "start", lambda _self: None)
    with _unreadable(core, *hidden):
        jobs.retry(job["id"])
        runs, size = 0, jobs.jobs_file.stat().st_size
        while clock[0] < 1000 + 3600:
            row = jobs.get(job["id"])
            if batch == LOOK_IS_WRONG:
                monkeypatch.setattr(jobs, "_hidden", lambda _ids: set())
            if row["state"] == PENDING and not jobs._waits(row):
                runs += 1
                monkeypatch.setattr(jobs, "_hidden", type(jobs)._hidden.__get__(jobs))
                jobs.process(job["id"])
            if page_open:
                jobs.start()
            clock[0] += 0.8
        rows = jobs.jobs_file.stat().st_size - size
        print(f"WAIT, {batch}, page open {page_open}: {runs} runs and {rows} bytes in an hour")
        assert (jobs.get(job["id"])["state"], jobs.get(job["id"])["reason"]) == (PENDING, FILE_UNREADABLE)
        assert runs <= (3600 / job_loop.MODEL_WAIT_S if page_open else 20)
        if batch != LOOK_IS_WRONG:
            assert runs == 1 and rows < 5_000
    clock[0] += 300
    assert not jobs._waits(jobs.get(job["id"])), "the file is back"


# 2: a request names only what its consent names


def test_a_waiting_job_tells_the_new_service_nothing_of_the_older_consent(
    server: Any, monkeypatch: pytest.MonkeyPatch, pressed_only: Any
) -> None:
    core, router, region, ids = pressed_only("甲乙丙")
    jobs = core.library_jobs
    sent = _record(router, region)
    monkeypatch.setattr(core.library_reorg, "read_names", lambda _text: (["行星觀測"], None))
    job = _new_job(core)
    real = jobs._run_batch

    def stop_after_first(row: Any, i: int) -> Any:
        out = real(row, i)
        jobs._unattended.add(job["id"])  # as after a restart
        _limited(router)
        return out

    with monkeypatch.context() as patch:
        patch.setattr(jobs, "_run_batch", stop_after_first)
        waits = jobs.process(job["id"])
    [[first]] = sent[-1:]
    assert waits["reason"] == NO_MODEL_YET and waits["naming"]["names"] == ["行星觀測"]
    titles, prompts = _titles(core), _prompts(router, LOCAL)
    monkeypatch.setattr(core.library_reorg, "read_names", lambda _text: (["地理"], None))
    view = _offer(server[1])
    assert view["provider"] == LOCAL and set(view["source_ids"]) == {*ids} - {first}

    pressed = _new_job(core)
    assert pressed["id"] == job["id"] and jobs.process(job["id"])["state"] == SUCCEEDED

    assert len(prompts) == 3, "one request for the names and one for each source"
    for prompt in prompts:
        assert first not in _named_in(prompt, titles) and "行星觀測" not in prompt
    assert _named_in(prompts[0], titles) == set(view["source_ids"])


@pytest.mark.parametrize("asked_by", ["organise", "retry with a new consent"])
def test_a_stopped_job_tells_the_new_service_only_what_the_new_consent_names(
    server: Any, monkeypatch: pytest.MonkeyPatch, pressed_only: Any, asked_by: str
) -> None:
    core, router, region, _ids = pressed_only("甲乙")
    jobs, job = core.library_jobs, _stopped(core)
    done, left = job["batches"]
    jobs._save(job, batches=[{**done, "status": "done", "calls": 1, "missing": [], "skipped": []}, left])
    [first], [second] = done["source_ids"], left["source_ids"]
    core.library.move_to_region(first, region.id)
    titles, prompts = _titles(core), _prompts(router, LOCAL)
    _limited(router)

    if asked_by == "organise":
        pressed = _new_job(core)
    else:
        view = jobs.preview()
        consent = {k: view[k] for k in ("purpose", "provider", "egress_host", "scope", "chain", "asked_times")}
        jobs._save(jobs.get(job["id"]), inputs={**job["inputs"], "scope": view["scope"]})
        pressed = jobs.retry(job["id"], grant_id=jobs.grant(consent=consent)["id"])

    assert pressed["id"] == job["id"] and jobs.process(job["id"])["state"] == SUCCEEDED
    assert [_named_in(prompt, titles) for prompt in prompts] == [{second}]


def test_a_source_changed_after_the_consent_does_not_go_out(pressed_only: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, _region, [a, b] = pressed_only("甲乙", 2)
    titles, prompts, job = _titles(core), _prompts(router, "qwen"), _new_job(core)
    before = core.library.content_hash
    monkeypatch.setattr(core.library, "content_hash", lambda sid: "new-text" if sid == b else before(sid))

    core.library_jobs.process(job["id"])

    assert {sid for prompt in prompts for sid in _named_in(prompt, titles)} == {a}


# 3: the two buttons take the same path


@pytest.mark.parametrize("button", ["organise", "retry"])
@pytest.mark.parametrize("service", ["qwen", LOCAL])
def test_both_buttons_send_the_unreadable_part_of_a_stopped_job_later(
    server: Any, pressed_only: Any, button: str, service: str
) -> None:
    core, router, region, [a, b] = pressed_only("甲乙", 2)
    jobs, job = core.library_jobs, _stopped(core)
    if button == "organise" and service == LOCAL:
        _limited(router)
    elif service == LOCAL:
        pytest.skip("a retry stays with the service of its own grant")
    sent: list[list[str]] = []

    def answer(req: ModelRequest, model: str | None = None) -> ModelResponse:
        sent.append([sid for sid in (a, b) if sid in req.prompt])
        placed = {"proposals": [{"source_id": sid, "region_id": region.id} for sid in sent[-1]]}
        return ModelResponse(text=json.dumps(placed), provider=service, model=model or "other-1", status="ok")

    router.providers[service].generate_request = answer
    with _unreadable(core, b):
        view = _offer(server[1])
        assert (view["count"], view.get("unread"), view["busy"], view["batches"]) == (2, 1, 0, 2)
        pressed = _new_job(core) if button == "organise" else jobs.retry(job["id"])
        waits = jobs.process(job["id"])
        assert pressed["id"] == job["id"] and (waits["state"], waits["reason"]) == (PENDING, FILE_UNREADABLE)
        assert sent == [[a]]

    done = jobs.process(job["id"])

    assert done["state"] == SUCCEEDED and sent == [[a], [b]] and _unplaced(core) == []
    assert all(batch["skipped"] == [] for batch in done["batches"])
    grant = jobs.get_grant(done["grant_id"])
    assert grant["provider"] == service and grant["used_calls"] == 2


@pytest.mark.parametrize("how", ["file", "turned off"])
def test_a_source_lost_during_the_run_says_the_true_reason(server: Any, pressed_only: Any, how: str) -> None:
    core, router, region, ids = pressed_only("甲乙", 2)
    with ExitStack() as files:

        def unusable() -> str:
            if how == "file":
                files.enter_context(_unreadable(core, ids[0]))
            else:
                core.library.set_off([ids[0]], True)
            return NOT_JSON

        _record(router, region, unusable)
        done = core.library_jobs.process(_new_job(core)["id"])
        [batch] = _job_view(server[1], done)["batches"]
    assert batch["skipped"] == [ids[0]] and batch.get("unread") == ([ids[0]] if how == "file" else [])


def test_a_source_the_standing_run_has_out_leaves_the_stopped_job(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, _router, _region, [a, b] = _refined(server, monkeypatch, "甲乙")
    _batch_of(2, monkeypatch)
    jobs, job = core.library_jobs, _stopped(core)
    monkeypatch.setattr(jobs, "_standing_out", lambda: {a})

    assert [x["source_ids"] for x in jobs.retry(job["id"])["batches"]] == [[b]]


# 4: a source that is new beside a job that waits for a model


def test_a_press_with_a_new_source_moves_the_waiting_job_too(
    server: Any, monkeypatch: pytest.MonkeyPatch, pressed_only: Any
) -> None:
    core, router, region, [old] = pressed_only("甲")
    waits, to_qwen = _wait_for_a_model(core, router), _record(router, region)
    [new] = ag.import_files(server[1], {"new.html": "新"})
    titles, prompts = _titles(core), _prompts(router, LOCAL)
    jobs, view = core.library_jobs, _offer(server[1])
    assert (view["provider"], view["source_ids"], view["held"]) == (LOCAL, [old, new], [])
    assert (view["batches"], view["count"]) == (2, 2)

    pressed = _new_job(core)

    assert (pressed["id"], pressed["provider"]) == (waits["id"], LOCAL) and len(jobs.list()) == 1
    done = jobs.process(pressed["id"])
    assert done["state"] == SUCCEEDED and [b["source_ids"] for b in done["batches"]] == [[old], [new]]
    assert to_qwen == [] and _named_in(prompts[0], titles) == {old, new}
    assert jobs.get_grant(pressed["grant_id"])["used_calls"] <= view["max_calls"]


def test_a_press_moves_every_job_that_waits_for_a_model(server: Any, pressed_only: Any) -> None:
    core, router, _region, [a, b] = pressed_only("甲乙")
    jobs, job = core.library_jobs, _new_job(core)
    source = {s["id"]: s for s in job["inputs"]["sources"]}
    for sid, name in ((a, job["id"]), (b, "ljob_second")):
        [batch] = [x for x in job["batches"] if x["source_ids"] == [sid]]
        inputs = {**job["inputs"], "sources": [source[sid]]}
        jobs._append(jobs.jobs_file, {**job, "id": name, "naming": None, "batches": [batch], "inputs": inputs})
    jobs.recover()
    _limited(router)
    assert {jobs.process(j["id"])["reason"] for j in jobs.list()} == {NO_MODEL_YET}
    prompts = _prompts(router, LOCAL)
    view = _offer(server[1])
    assert (sorted(view["source_ids"]), view["held"]) == (sorted([a, b]), [])

    pressed = _new_job(core)

    assert {(j["provider"], j["grant_id"], j["reason"]) for j in jobs.list()} == {(LOCAL, pressed["grant_id"], None)}
    assert {jobs.process(j["id"])["state"] for j in jobs.list()} == {SUCCEEDED}
    assert len(prompts) >= 2 and jobs.get_grant(pressed["grant_id"])["used_calls"] == len(prompts)


# 5: 再試一次 on the source page


def test_a_pressed_try_does_not_wait_for_the_longer_rest_and_counts_once(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base, router = server
    ag.turn_on(base)
    [sid, other] = ag.import_files(base, {"a.html": "甲", "b.html": "乙"})
    auto = core.auto_growth
    clock = [time.time()]
    router.health._clock = lambda: clock[0]
    monkeypatch.setattr("sai.knowledge.auto_growth.time.time", lambda: clock[0])
    left: list[str] = []

    def refused(req: ModelRequest, model: str | None = None) -> ModelResponse:
        left.append(req.prompt)
        return ModelResponse(
            text="", provider="qwen", model=model or "", status="error", error_code="RATE_LIMITED", error="429"
        )

    router.providers["qwen"].generate_request = refused
    items = auto.queue().items
    for step in ("growth", "refine"):
        auto._set(items[f"{step}:{sid}"], "failed", "unusable_answer")
    for _ in range(6):
        for model in CHAIN:
            router.health.record_failure("qwen", model, code="RATE_LIMITED")
    clock[0] += 301
    assert not auto.run_next() and left == [], "the queue rests"

    view = auto.retry(sid)
    assert (view["growth"]["state"], view["growth"]["reason"]) == ("pending", None)
    assert auto.run_next()

    assert left and "甲" in left[0] and "乙" not in left[0], "the source of the press goes first"
    waits = auto.queue().items[f"growth:{sid}"]
    assert waits["state"] == "pending" and other not in str(waits)
    times = len(left)
    for _ in range(int(DAY / 300)):
        clock[0] += 300
        while auto.run_next():
            pass
    print(f"PRESSED TRY: {times} at once, {len(left)} in the day after it")
    assert len(left) <= 100 + 3 * len(CHAIN), "one press is one try, then the queue rests as before"


# 6: the consent counts what may have been billed, each source once


@pytest.mark.parametrize("cancelled", [False, True])
@pytest.mark.parametrize("code", ["QUOTA_EXHAUSTED", "RATE_LIMITED", "TIMEOUT"])
def test_the_consent_counts_only_what_may_have_been_billed(
    server: Any, pressed_only: Any, code: str, cancelled: bool
) -> None:
    core, router, _region, [sid] = pressed_only("甲")
    router.providers["qwen"].errors = [code] * len(CHAIN)
    jobs = core.library_jobs
    done = jobs.process(_new_job(core)["id"])
    assert done["batches"][0]["calls"] >= 1
    if cancelled:
        assert jobs.cancel(done["id"])["state"] == CANCELLED or done["state"] != WAITING_APPROVAL
    router.health.clear()

    view = _offer(server[1])

    assert view["source_ids"] == [sid]
    assert (view["asked_before"], view["resend_batches"]) == ((0, 1) if code == "TIMEOUT" else (0, 0))


def test_the_queue_asks_about_a_source_whose_only_request_was_refused(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    router.providers["qwen"].errors = ["QUOTA_EXHAUSTED"] * len(CHAIN)
    jobs = core.library_jobs
    jobs.cancel(jobs.process(_new_job(core)["id"])["id"])
    sent = _record(router, region)
    _wait_is_over(core, router)
    _drain(core)

    assert sent == [[sid]] and _unplaced(core) == []


# 10: the row of the part that was set aside


def test_the_part_set_aside_from_a_paid_batch_is_counted_as_paid(
    server: Any, monkeypatch: pytest.MonkeyPatch, pressed_only: Any
) -> None:
    core, router, _region, [a, b] = pressed_only("甲乙", 2)
    router.providers["qwen"].errors = ["TIMEOUT"]
    jobs = core.library_jobs
    lost = jobs.process(_new_job(core)["id"])
    assert (lost["batches"][0]["status"], lost["batches"][0]["calls"]) == ("failed", 1)
    router.health.clear()
    with _unreadable(core, b):
        jobs.retry(lost["id"])
        monkeypatch.setattr(jobs, "_all_refused", lambda *_a: [{"error_code": "RATE_LIMITED", "skipped_known": True}])
        stopped = jobs.process(lost["id"])
    assert [x["source_ids"] for x in stopped["batches"]] == [[a], [b]]
    assert jobs.retry_offer(stopped)["resend_batches"] == 2, "both were in the request that got no answer"
    assert _offer(server[1])["resend_batches"] == 2


@pytest.mark.parametrize(("paid", "size", "last"), [(False, 3, [2]), (True, 3, [1, 1]), (False, 1, [1, 1])])
def test_parts_set_aside_share_a_batch_only_when_their_past_is_the_same_and_they_fit(
    monkeypatch: pytest.MonkeyPatch, pressed_only: Any, paid: bool, size: int, last: list[int]
) -> None:
    core, router, region, _ids = pressed_only("甲乙丙丁", 2)
    _record(router, region)
    jobs, job = core.library_jobs, _new_job(core)
    first, second = job["batches"]
    hidden = [first["source_ids"][0], second["source_ids"][0]]
    past = {**first, "calls": 1, "refused": False} if paid else first
    job = jobs._save(job, naming=None, batches=[past, second], inputs={**job["inputs"], "batch_size": size})
    with _unreadable(core, *hidden):
        waits = jobs.process(job["id"])
    assert [len(b["source_ids"]) for b in waits["batches"][2:]] == last
    assert sorted(sid for b in waits["batches"][2:] for sid in b["source_ids"]) == sorted(hidden)


# Generated histories


class _Service:
    """One provider that answers at random and writes down every request with what the person had agreed to."""

    def __init__(self, world: _World, name: str) -> None:
        self.world, self.name = world, name
        world.router.providers[name].generate_request = self.generate

    def generate(self, req: ModelRequest, model: str | None = None) -> ModelResponse:
        w = self.world
        named = _named_in(req.prompt, w.titles)
        allowed = w.consented(self.name)
        if named - allowed:
            w.bad.append(f"{self.name} got {w.short(named - allowed)} without consent")
        if named & w.away:
            w.bad.append(f"sent {w.short(named & w.away)}, which the person took away")
        naming = "TITLES:\n" in req.prompt and "CATALOGUE:" not in req.prompt
        lines = [] if naming else req.prompt.split("CATALOGUE:\n", 1)[1].splitlines()
        ids = [json.loads(line)["id"] for line in lines if line.startswith("{")]
        kind = w.random.choice(["place", "none", "none", "part", "prose", "timeout", "limit", "crash"])
        w.log.append(f"  -> {self.name[:4]} {'names' if naming else w.short(ids)} {kind}")
        for sid in ids:
            press, run, before = w.paid.get(sid, (-1, -1, ""))
            # An answer that cannot be read is asked for a second time inside one run, as the consent says.
            if press == w.press and (run, before) != (w.run_no, "prose"):
                w.bad.append(f"sent {w.short([sid])} again although nobody pressed")
        if kind != "limit":
            w.paid.update(dict.fromkeys(ids, (w.press, w.run_no, kind)))
            w.answered = {**w.answered, **{sid: kind not in ("prose", "timeout", "crash") for sid in ids}}
            w.billed += [ids] if ids else []
        if kind == "crash":
            raise _Crash
        code = {"timeout": "TIMEOUT", "limit": "RATE_LIMITED"}.get(kind)
        if code:
            return ModelResponse(
                text="", provider=self.name, model=model or "", status="error", error_code=code, error=code
            )
        if naming:
            return ModelResponse(text='{"regions": ["旅行"]}', provider=self.name, model=model or "m", status="ok")
        rows = [
            {"source_id": sid, "region_id": w.region.id}
            if kind == "place"
            else {"source_id": sid, "new_region": "旅行", "region_name": "旅行"}
            for sid in (ids if kind == "place" else ids[:1] if kind == "part" else [])
        ]
        text = "prose" if kind == "prose" else json.dumps({"proposals": rows})
        return ModelResponse(text=text, provider=self.name, model=model or "m", status="ok")


class _Crash(BaseException):
    """Sai stops while the request is out."""


class _World:
    def __init__(self, server: Any, patch: pytest.MonkeyPatch, seed: int) -> None:
        self.random = random.Random(seed)
        self.core, self.router, self.region, self.ids = _refined(server, patch, "甲乙丙丁戊")
        self.base = server[1]
        self.jobs, self.reorg = self.core.library_jobs, self.core.library_reorg
        _batch_of(self.random.choice([1, 2, 2, 3]), patch)
        self.standing = self.random.random() < 0.4
        if not self.standing:
            ag.turn_off(self.base, self.core.auto_growth.grant())
        self.titles = _titles(self.core)
        self.names = dict(zip(self.ids, "ABCDE", strict=True))
        self.log: list[str] = []
        self.bad: list[str] = []
        self.away: set[str] = set()
        self.press = 0
        self.run_no = 0
        self.paid: dict[str, tuple[int, int, str]] = {}
        self.answered: dict[str, bool] = {}
        self.billed: list[list[str]] = []
        self.clock = [time.monotonic()]
        self.runs: list[float] = []
        self.files = ExitStack()
        self.hidden: set[str] = set()
        patch.setattr(job_loop.time, "monotonic", lambda: self.clock[0])
        patch.setattr(job_loop.threading.Thread, "start", lambda _self: None)
        self.real_hash = self.core.library.content_hash
        self.changed: set[str] = set()
        patch.setattr(self.core.library, "content_hash", self.content_hash)
        for name in ("qwen", LOCAL):
            _Service(self, name)

    def content_hash(self, sid: str) -> Any:
        found = self.real_hash(sid)
        return f"{found}-new" if sid in self.changed and found else found

    def short(self, ids: Any) -> str:
        return "".join(sorted(self.names[sid] for sid in ids))

    def consented(self, provider: str) -> set[str]:
        """The sources the person last agreed to send to this service with a grant that some job still has."""
        in_force = {job["grant_id"] for job in self.jobs.list() if job["state"] == RUNNING}
        grants = [g for g in map(self.jobs.get_grant, in_force) if g and g["provider"] == provider]
        named = {s["id"] for g in grants for s in g["sources"]}
        return named if in_force or not (self.standing and provider == "qwen") else set(self.ids)

    def run(self) -> None:
        for job in reversed(self.jobs._jobs()):
            if job["state"] != PENDING or self.jobs._waits(job):
                continue
            self.runs.append(self.clock[0])
            self.run_no += 1
            try:
                out = self.jobs.process(job["id"])
            except _Crash:
                self.jobs._unattended.clear()
                self.jobs._looks = {}
                self.jobs.recover()
                self.log.append("  crash and restart")
                continue
            self.log.append(
                f"  run {out['state']} {out['reason']} "
                + " ".join(f"{b['status']}:{self.short(b['source_ids'])}" for b in out["batches"])
            )
            grant = self.jobs.get_grant(out["grant_id"])
            if grant["used_calls"] > grant["max_calls"]:
                self.bad.append("overdrawn")
            if out["state"] == PENDING and not self.jobs._waits(out):
                self.bad.append(f"runs again at once: {out['reason']}")

    def announced(self, asked: int, resend: int, sends: set[str], act: Callable[[], Any]) -> None:
        """What the screen said before the press, against what the press then sent of what was billed before."""
        before, had_result, start = set(self.paid), dict(self.answered), len(self.billed)
        self.press += 1
        try:
            act()
        except ReorgError as exc:
            self.log.append(f"  {exc.code}")
            return
        self.run()
        # A retry inside one request is part of one send. A batch counts once however many of its sources are sent.
        again = [set(ids) & before for ids in self.billed[start:]]
        known = {sid for ids in again for sid in ids if had_result[sid]}
        lost = {sid for ids in again for sid in ids if not had_result[sid]}
        if len(known) > asked:
            self.bad.append(f"said {asked} asked before, sent {self.short(known)}")
        # A lost source that a later run of its batch left out is named in the other line.
        if len(known | lost) > asked and not resend:
            self.bad.append(f"did not say that {self.short(lost)} may be paid for")
        if asked > len(before & sends):
            self.bad.append(f"said {asked} asked before, only {self.short(before & sends)} were billed")
        if resend and not any(not had_result[sid] for sid in before & sends):
            self.bad.append(f"said {resend} batches may be paid for, none was")

    def step(self, op: str) -> None:
        jobs = self.jobs
        if op == "press":
            view = jobs.preview()
            if view["source_ids"] and view["provider"] and not self.busy():
                resend = jobs.resend_batches(view["source_ids"])
                self.log.append(
                    f"  consent {self.short(view['source_ids'])} to {view['provider']}, asked {view['asked_before']}, "
                    f"resend {resend}, unread {view['unread']}, busy {view['busy']}"
                )
                self.announced(view["asked_before"], resend, set(view["source_ids"]), lambda: _new_job(self.core))
        elif op == "retry":
            for job in jobs.list():
                offer = jobs.retry_offer(job)
                if offer["retryable"]:
                    sends = {sid for b in job["batches"] if b["status"] != "done" for sid in b["source_ids"]}
                    self.log.append(f"  offer {offer}")
                    self.announced(
                        offer["asked_before"], offer["resend_batches"], sends, partial(jobs.retry, job["id"])
                    )
                    return
        elif op == "restart":
            for job in jobs.list():
                if job["state"] == PENDING:
                    jobs._save(job, state=RUNNING)
            jobs.recover()
        elif op == "switch":  # the first service has no quota: the next consent is for the other one
            _limited(self.router)
        elif op == "back":
            self.router.health.clear()
        elif op in ("hide", "show"):
            self.files.close()
            self.hidden = set(self.random.sample(self.ids, self.random.choice([1, 1, 2]))) if op == "hide" else set()
            if self.hidden:
                self.files.enter_context(_unreadable(self.core, *self.hidden))
        elif op == "take away" and len(self.away) < 2 and not self.hidden:
            sid = self.random.choice(self.ids)
            if self.random.random() < 0.5:
                self.core.library.set_off([sid], True)
            else:
                self.core.library.withdraw(sid, reason="reclassified_personal")
            self.away.add(sid)
        elif op == "change" and len(self.changed) < 2:
            self.changed.add(self.random.choice(self.ids))
        elif op == "cancel" and jobs.list():
            jobs.cancel(jobs.list()[0]["id"])
        elif op == "standing" and self.standing and not self.hidden:
            _wait_is_over(self.core, self.router)
            self.run_no += 1
            try:
                _drain(self.core)
            except _Crash:
                self.log.append("  crash of the standing run")
                self.core.auto_growth.release()
        elif op == "hour":
            start, many = self.clock[0], len(self.runs)
            while self.clock[0] < start + 3600:
                self.run()
                self.clock[0] += 5
            if len(self.runs) - many > 40:
                self.bad.append(f"{len(self.runs) - many} runs in an hour")

    def every_source_is_named(self) -> None:
        """The screen counts each source of 未歸屬 that has no suggestion: in this press, or left out with a reason."""
        left = {row["id"] for row in self.reorg.catalogue()} | set(self.reorg.unreadable())
        view = self.jobs.preview()
        said = view["count"] + len(view["held"]) + view["later"] + view["busy"]
        if said != len(left):
            self.bad.append(f"the screen counts {said} sources, {self.short(left)} are left: {view}")

    def busy(self) -> bool:
        """The screen locks the button while a job is under way, unless it only waits for a model."""
        return any(j["state"] == PENDING and j.get("reason") != NO_MODEL_YET for j in self.jobs.list())


OPS = (
    ["press"] * 4
    + ["retry"] * 3
    + [
        "restart",
        "switch",
        "switch",
        "back",
        "hide",
        "hide",
        "show",
        "take away",
        "change",
        "cancel",
        "standing",
        "hour",
    ]
)


@pytest.mark.parametrize("seed", range(40))
def test_any_history_sends_only_what_was_consented_and_says_what_it_pays_for_again(
    server: Any, monkeypatch: pytest.MonkeyPatch, seed: int
) -> None:
    world = _World(server, monkeypatch, seed)
    with world.files:
        for _ in range(14):
            op = world.random.choice(OPS)
            world.log.append(op)
            world.step(op)
            if world.bad:
                break
        world.every_source_is_named()
    assert not world.bad, f"seed {seed}, batches of {library_reorg.BATCH_SIZE}: {world.bad}\n" + "\n".join(world.log)

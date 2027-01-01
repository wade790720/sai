"""Random states of the organise jobs and their sources, also while a request is out. In each, a consent from a new
preview is accepted at once and names what its job sends, and no consent pays for a source that left after it was read.

The expected result comes from this file's own list of the requests that left, not from the count Sai keeps.
Synthetic provider on the real router. No network, no keys, no paid calls.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from functools import partial
from typing import Any, NamedTuple

import pytest

from sai.knowledge import library_reorg
from sai.knowledge.job_rows import ANSWERED, NO_MODEL_YET, PENDING, RUNNING, SUCCEEDED, WAITING_APPROVAL
from sai.knowledge.library_reorg import ReorgError
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_auto_growth import post
from tests.knowledge.test_sai229_chain_refusals import _cut_off, _unplaced
from tests.knowledge.test_sai736_paid_batch_once import NOT_JSON, NOTHING_FITS, _record
from tests.knowledge.test_sai738_missed_pickup import _refined, _unreadable
from tests.knowledge.test_sai785_paid_answer_waits import _Stop

server = ag.server  # the runtime fixture of test_auto_growth

CONSENT = ("purpose", "provider", "egress_host", "chain", "scope", "asked_times")
STEPS = 13
# None: the model places every source.
ANSWERS: list[Callable[[], str | None]] = [
    *[lambda: NOTHING_FITS] * 3,
    lambda: NOT_JSON,
    *[_cut_off] * 2,
    lambda: None,
]


def _stop(*_args: Any, **_kwargs: Any) -> None:
    raise _Stop


class View(NamedTuple):
    """What one window read, and how many requests had left by then."""

    left: int
    preview: dict[str, Any]
    offers: dict[str, dict[str, Any]]


class Checked(NamedTuple):
    offered: bool
    refused: str | None
    sent: list[str]
    saved: set[str]
    retries_refused: list[str]
    paid_since: set[str]
    misnamed: set[str]


class Press(NamedTuple):
    """A press from a new preview: the code of a refusal, or its job, and what it named that had no answer yet."""

    refused: str | None
    job: dict[str, Any]
    named: set[str]
    left: int


class World:
    def __init__(self, server: Any, patch: pytest.MonkeyPatch, seed: int) -> None:
        self.rnd, self.base = random.Random(seed), server[1]
        self.core, router, self.region, self.ids = _refined(server, patch, "甲乙丙丁戊"[: 2 + seed % 4])
        ag.turn_off(self.base, self.core.auto_growth.grant())
        patch.setattr(library_reorg, "BATCH_SIZE", self.rnd.choice([1, 1, 2]))
        self.jobs, self.files, self.changed = self.core.library_jobs, ExitStack(), dict[str, int]()
        self.answer: Callable[[], str | None] = lambda: NOTHING_FITS
        self.sent = _record(router, self.region, *[lambda: self.answer()] * 9999)
        self.health, self.unread = router.health, set[str]()
        self.health._clock = lambda: 1e6  # a wait that ends by the real clock would change the model between two reads
        self.runs, self.while_out = list[tuple[str, int, int]](), list[tuple[str | None, set[str]]]()
        real = self.core.library.content_hash
        patch.setattr(self.core.library, "content_hash", lambda sid: f"{real(sid)}{self.changed.get(sid, '')}")
        self.patch = patch

    def read(self) -> View:
        stopped = {j["id"]: self.jobs.retry_offer(j) for j in self.jobs._jobs()}
        return View(len(self.sent), self.jobs.preview(), {k: v for k, v in stopped.items() if v["retryable"]})

    def press(self, view: View) -> dict[str, Any]:
        grant = self.jobs.grant(consent={k: view.preview[k] for k in CONSENT if k in view.preview})
        return self.jobs.create(grant["id"])

    def retry(self, view: View, job_id: str) -> dict[str, Any]:
        offer = view.offers[job_id]
        return self.jobs.retry(job_id, **{k: offer[k] for k in ("asked_times",) if k in offer})

    def run(self) -> None:
        """Every job in line runs once. A model that cannot answer, or a file, may keep one waiting."""
        for job in reversed(self.jobs._jobs()):
            if job["state"] == PENDING:
                start = len(self.sent)
                try:
                    self.jobs.process(job["id"])
                finally:
                    self.runs.append((job["id"], start, len(self.sent)))
                    self.health.clear()  # the wait after a cut-off answer is over

    def _pressed(self) -> Press | None:
        view, saved = self.read(), self._saved()
        if not view.preview["source_ids"]:
            return None
        named = set(view.preview["source_ids"]) - self.unread - saved
        try:
            return Press(None, self.press(view), named, view.left)
        except ReorgError as exc:
            return Press(exc.code, {}, named, view.left)

    def _misnamed(self, press: Press) -> set[str]:
        """The sources the press named and its jobs did not send, and those they sent and it did not name. The request
        that was out when it came may hold either. A job that stopped for a person has sent only a part."""
        if press.refused:
            return set()
        mine = [j for j in self.jobs._jobs() if press.job["id"] == j["id"] or press.job["grant_id"] == j["grant_id"]]
        ids = {j["id"] for j in mine}
        sent = {
            sid
            for job_id, start, end in self.runs
            if job_id in ids
            for batch in self.sent[max(start, press.left) : end]
            for sid in batch
        }
        if any(j["state"] == WAITING_APPROVAL for j in mine):
            return sent - press.named
        return sent ^ press.named

    def _saved(self) -> set[str]:
        return {
            sid
            for job in self.jobs._jobs()
            if job["state"] not in (SUCCEEDED, "CANCELLED")
            for b in job["batches"]
            if b["status"] == ANSWERED
            for sid in set(b["source_ids"]).difference(b.get("skipped") or ())
        }

    # One step of the walk. Each returns to a state a person can meet.

    def step(self) -> None:
        kind = self.rnd.choice(
            ["press"] * 5 + ["run"] * 3 + ["busy"] * 4 + ["crash"] * 4 + ["retry"] * 3 + ["reset"] * 2 + ["cancel", "grant_ends", "no_model"]
            + ["standing", "place", "off", "off", "on", "on", "on", "delete", "personal", "change", "hide"]
        )  # fmt: skip
        getattr(self, f"_{kind}")()

    def _one(self) -> str:
        return self.rnd.choice(self.ids)

    def _press(self) -> None:
        view = self.read()
        if view.preview["source_ids"]:
            self.press(view)

    def _run(self) -> None:
        self.answer = lambda: self.rnd.choice(ANSWERS)()
        self.run()

    def _busy(self) -> None:
        """Sources change while a request is out, and then the person presses."""
        if not any(j["state"] == PENDING for j in self.jobs._jobs()):
            self._press()
        wait, presses, failed, out = self.rnd.randrange(2), list[Press](), list[Exception](), set[str]()

        def answer() -> str | None:
            nonlocal wait
            wait -= 1
            if wait == -1:
                out.update(self.sent[-1])
                try:
                    for _ in range(self.rnd.randint(1, 3)):
                        getattr(self, f"_{self.rnd.choice(MEANWHILE)}")()
                    presses.extend(p for p in [self._pressed()] if p)
                except Exception as exc:  # the run takes it for a request that failed
                    failed.append(exc)
            return self.rnd.choice(ANSWERS)() if wait >= 0 else NOTHING_FITS

        self.answer = answer
        self.run()
        self.run()
        assert not failed, failed
        self.while_out += [(p.refused, self._misnamed(p) - out) for p in presses]

    def _crash(self) -> None:
        """Sai stops after an answer came and before it was written."""
        self.answer = lambda: self.rnd.choice([NOTHING_FITS, None])
        with self.patch.context() as p:
            p.setattr(self.core.library_reorg, "_write", _stop)
            try:
                self.run()
            except _Stop:
                self.jobs.recover()

    def _retry(self) -> None:
        view = self.read()
        if view.offers:
            try:
                self.retry(view, self.rnd.choice([*view.offers]))
            except ReorgError as exc:
                assert exc.code == "sources_held"

    def _cancel(self) -> None:
        if waiting := [j["id"] for j in self.jobs._jobs() if j["state"] in (PENDING, WAITING_APPROVAL)]:
            self.jobs.cancel(self.rnd.choice(waiting))

    def _reset(self) -> None:
        self.jobs.leave_to_the_person()

    def _grant_ends(self) -> None:
        if jobs := self.jobs._jobs():
            self.jobs.revoke(self.rnd.choice(jobs)["grant_id"])

    def _no_model(self) -> None:
        if waiting := [j for j in self.jobs._jobs() if j["state"] == PENDING]:
            self.jobs._save(self.rnd.choice(waiting), reason=NO_MODEL_YET)

    def _standing(self) -> None:
        free = [sid for sid in self.ids if sid not in self.jobs.in_flight()]
        if free:
            asked = self.rnd.sample(free, min(len(free), 2))
            self.core.library_reorg.mark_asked(asked)
            self.sent.append(asked)

    def _place(self) -> None:
        if left := _unplaced(self.core):
            self.core.library.move_to_region(self.rnd.choice(left), self.region.id)

    def _off(self) -> None:
        post(self.base, f"/v1/library/sources/{self._one()}/deactivate", {})

    def _on(self) -> None:
        post(self.base, f"/v1/knowledge/{self._one().removeprefix('source.ingest.')}/activate", {})

    def _delete(self) -> None:
        if self.rnd.random() < 0.2:
            post(self.base, f"/v1/library/sources/{self._one()}/delete", {"confirm": True})

    def _personal(self) -> None:
        if self.rnd.random() < 0.2:
            n = self.rnd.randrange(len(self.ids))
            cid = self.ids[n].removeprefix("source.ingest.").partition("-")[0]
            post(self.base, f"/v1/collections/{cid}/confirm", {"routes": {f"{n}.html": "personal"}})

    def _change(self) -> None:
        sid = self._one()
        self.changed[sid] = self.changed.get(sid, 0) + 1

    def _hide(self) -> None:
        self.files.close()
        self.unread = set(self.rnd.sample(self.ids, 2) if self.rnd.random() < 0.6 else ())
        if self.unread:
            self.files.enter_context(_unreadable(self.core, *self.unread))

    # What is asked of each state. Nothing of it stays.

    @contextmanager
    def _undone(self) -> Iterator[None]:
        folder, count = self.core.library.file.parent, len(self.sent)
        runs = len(self.runs)
        rows = {p: p.read_bytes() if p.exists() else None for p in map(folder.joinpath, FILES)}
        looks, alone = dict(self.jobs._looks), set(self.jobs._unattended)
        self.answer = lambda: NOTHING_FITS
        with self.patch.context() as p:
            p.setattr(self.core.library_reorg, "place_unplaced", list)
            p.setattr(self.jobs, "on_finish", None)
            yield
        for path, data in rows.items():
            path.unlink(missing_ok=True) if data is None else path.write_bytes(data)
        del self.sent[count:], self.runs[runs:]
        self.jobs._parsed.clear()
        self.jobs._looks, self.jobs._unattended = looks, alone

    def _sends(self, press: Callable[[], Any]) -> tuple[str | None, list[str]]:
        before = len(self.sent)
        try:
            press()
        except ReorgError as exc:
            return exc.code, []
        self.run()
        return None, [sid for ids in self.sent[before:] for sid in ids]

    def check(self, older: list[View]) -> Checked:
        now, refused, sent, saved = self.read(), None, list[str](), self._saved()
        misnamed = set[str]()
        offered = bool(now.preview["source_ids"])
        if offered:
            with self._undone():
                fresh = self._pressed()
                assert fresh
                self.run()
                refused, misnamed = fresh.refused, self._misnamed(fresh)
                sent = [sid for ids in self.sent[now.left :] for sid in ids]
        for code, names in self.while_out:
            refused, misnamed = refused or code, misnamed | names
        self.while_out.clear()
        retries, paid = [], set[str]()
        for job_id in now.offers:
            with self._undone():
                code, _ids = self._sends(partial(self.retry, now, job_id))
                retries += [code] if code not in (None, "sources_held") else []
        waiting = [j["id"] for j in self.jobs._jobs() if j["state"] in (PENDING, RUNNING)]
        for view in [] if waiting else older:
            since = {sid for ids in self.sent[view.left :] for sid in ids}
            again: list[Callable[[], Any]] = [partial(self.retry, view, job_id) for job_id in view.offers]
            if view.preview["source_ids"]:
                again.append(partial(self.press, view))
            for press in again if since else []:
                with self._undone():
                    paid |= since.intersection(self._sends(press)[1])
        return Checked(offered, refused, sent, saved, retries, paid, misnamed)


MEANWHILE = ["on", "on", "on", "off", "off", "place", "change", "personal", "press", "hide", "standing", "cancel"]
FILES = ("jobs.jsonl", "grants.jsonl", "proposals.jsonl")


def walk(server: Any, patch: pytest.MonkeyPatch, seed: int) -> list[Checked]:
    world, out = World(server, patch, seed), []
    with world.files:
        views = [world.read()]
        for _ in range(STEPS):
            world.step()
            out.append(world.check(views[-6:]))
            views.append(world.read())
    return out


# Each walk finds a fault this code had: 15 a source named for a job that leaves it out, 22 an older retry that paid
# again, 140 a new consent refused for a source that left the line.
@pytest.mark.parametrize("seed", [15, 22, 140])
def test_a_fresh_consent_is_always_accepted_and_no_consent_pays_twice(
    server: Any, monkeypatch: pytest.MonkeyPatch, seed: int
) -> None:
    for n, seen in enumerate(walk(server, monkeypatch, seed)):
        assert (seen.refused, seen.retries_refused) == (None, []), f"state {n}"
        assert len(seen.sent) == len(set(seen.sent)) and seen.saved.isdisjoint(seen.sent), f"state {n}"
        assert (seen.paid_since, seen.misnamed) == (set(), set()), f"state {n}"

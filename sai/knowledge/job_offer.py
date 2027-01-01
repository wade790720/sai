"""What a press or a retry of an organise job would send, and what of it a person would pay for again."""

from __future__ import annotations

import threading
from collections.abc import Collection
from typing import Any

from sai.knowledge.job_rows import (
    ANSWERED,
    BATCH_DONE,
    BATCH_FAILED,
    FAILED,
    PARTIAL,
    PENDING,
    REORG_JOB_VERSION,
    RUNNING,
    SENT,
    WAITING_APPROVAL,
    holds,
    owes_an_answer,
    sources_of,
    waits_for_model,
)


class _Offers:
    """The part of LibraryJobs that the consent screen reads. It sends and writes nothing.

    A press and a retry go on with a stopped job the same way: with all of its sources that are left, those whose
    file cannot be read now included. The consent names each of them, because a request holds only what its grant names.
    """

    _lock: threading.RLock
    library: Any
    reorg: Any
    get_grant: Any
    grant_problem: Any
    _covered_rows: Any
    _jobs: Any
    auto_growth: Any
    job_sources: Any
    _with_saved_answers: Any
    _asked: Any

    def preview(self) -> dict[str, Any]:
        """The organise preview the consent is made from: what one press sends, and to which provider.

        A press takes the sources never asked first, together with every job that waits for a model, which then moves
        to the service of this consent. With neither it goes on with a stopped job, and with no job at all it asks
        again about the sources that a model gave no suggestion for. So such a source is not paid for again on every
        press. `held` names each source left to another job.

        `asked_times` counts the requests that left before with any source of this press. Once it grew, an older consent
        no longer covers the press (`_asked_since`). A press that joins the job under way names only what that
        job still works on, and it pays nothing, so its count is 0.

        `asked_before` counts the sources of this press that a model answered about without a suggestion, and
        `resend_batches` (the route) the batches that may be paid for and have no result. `unread` counts those whose
        file cannot be read now: the same job sends them later. `later` counts the sources asked before that this press
        leaves for a press after everything else was asked once. `busy` counts the other 未歸屬 sources no press can
        send now: a standing request has them out, or their file cannot be read. `over` counts the other sources
        behind the limit of one run that no job of `held` has: a later press takes them. `saved_job` is the
        stopped job a press goes on with when nothing of it is left to send: only its saved answers are written."""
        return self._offer()[0]

    def _offer(self) -> tuple[dict[str, Any], list[list[str]]]:
        """The preview, and the sources of each request it plans."""
        route = self.reorg.route()  # it can wait for the model check, so not under the lock
        with self._lock:
            out = self._standing_out()
            rows = self.reorg.in_line()
            ids, hidden = [sid for sid in rows if sid not in out], set(self.reorg.unreadable())
            run = self.reorg.one_run(ids)
            held, holders = self._held(set(ids))
            again = self.reorg.unanswered().difference(held)
            jobs, groups, senders = self._run_of([sid for sid in run if sid not in again], hidden)
            joins = not groups and any(sid in held for sid in run)
            if joins:
                groups = self._joined(run, jobs)
            elif not groups:
                groups = self.reorg.batches(run)
            parts = [p for g in groups for p in ([s for s in g if s not in hidden], [s for s in g if s in hidden]) if p]
            taken = {sid for part in parts for sid in part}
            by_id = {job["id"]: job for job in holders}
            waiting = [
                sid for sid in ids if sid in held and sid not in taken and (joins or by_id[held[sid]] not in jobs)
            ]
            left = set(ids).difference(taken, waiting)
            later = left & again if taken.isdisjoint(again) else set()
            offers = {
                job_id: {"job_state": self.as_shown(by_id[job_id])["state"], **self.retry_offer(by_id[job_id])}
                for job_id in {held[sid] for sid in waiting}
            }
            view = {
                **self.reorg.preview(groups, split=len(parts) - len(groups), jobs=senders, route=route),
                "saved_job": next((job["id"] for job in jobs if joins and self._only_writes(job)), None),
                "held": [{"source_id": sid, "job_id": held[sid], **offers[held[sid]]} for sid in waiting],
                **({"asked_times": 0} if joins else {}),
                "asked_before": 0 if joins else len(self._asked_before(taken)),
                "unread": len(taken & hidden),
                "later": len(later),
                "over": len(left - later),
                "busy": len(rows) - len(ids) + len(hidden - taken),
            }
            return view, parts

    def _standing_out(self) -> set[str]:
        out: set[str] = self.auto_growth.queue().out() if self.auto_growth is not None else set()
        return out

    def in_flight(self) -> set[str]:
        """The sources nobody else may send now: a waiting or running job holds them, or a standing organise request
        with them is out. A press and the standing run both ask here, under `_lock`, before they take a source."""
        return {*self.job_sources(), *self._standing_out()}

    def _held(self, wanted: set[str]) -> tuple[dict[str, str], list[dict[str, Any]]]:
        held: dict[str, str] = {}
        holders = []
        for job in self._jobs():
            mine = holds(job) & wanted
            if mine:
                holders.append(job)
            held.update({sid: job["id"] for sid in mine if sid not in held})
        return held, holders

    def _run_of(
        self, source_ids: list[str], hidden: Collection[str] = ()
    ) -> tuple[list[dict[str, Any]], list[list[str]], int]:
        """The jobs a press over these sources goes on with, the sources of each batch it sends (first what is left
        of those jobs, with their sources of `hidden`, then the ones no job holds), and how many jobs send them."""
        held, holders = self._held(set(source_ids))
        fresh = [sid for sid in source_ids if sid not in held]
        jobs, reach = self._resumed(holders, fresh), {*source_ids, *hidden}
        left = [batches for job in jobs if (batches := self._to_send(job, reach))]
        return jobs, [ids for batches in left for ids in batches] + self.reorg.batches(fresh), max(len(left), 1)

    def _joined(self, run: list[str], saved: list[dict[str, Any]]) -> list[list[str]]:
        """The sources of a press that sends nothing: those that the `saved` jobs only write, else those the job under
        way still sends or writes, by the rule of its run (`_covered_rows`). A source that came back after the consent
        or after the request of its batch, or that changed since, stays in the batch and is not among them."""
        out = []
        for job in map(self._with_saved_answers, saved or [self._press_joins(self._held(set(run))[1])]):
            asked = [
                (b["status"] == ANSWERED, self._asked(b) if b["status"] in (SENT, ANSWERED) else b["source_ids"])
                for b in job["batches"]
                if b["status"] == ANSWERED or not (saved or b["status"] in (BATCH_DONE, BATCH_FAILED))
            ]
            here = {
                kind: {r["id"] for r in self._covered_rows(job, ids, answered=kind)[0]}
                for kind in (True, False)
                if (ids := [sid for answered, batch in asked if answered is kind for sid in batch])
            }
            out += [[sid for sid in run if sid in ids and sid in here[kind]] for kind, ids in asked if ids]
        return [ids for ids in out if ids]

    @staticmethod
    def _asked_since(seen: Any, now: int) -> bool:
        """`seen`: the `asked_times` the person read. A larger one now means that another window or the standing run sent
        these sources since, so sending them again needs a new consent. One that names no number saw none."""
        return now > (seen if isinstance(seen, int) else 0)

    def _outdated(self, grant: dict[str, Any], jobs: list[dict[str, Any]], fresh: Collection[Any] = ()) -> bool:
        """Whether a source of this grant was sent after its consent was read. Asked under `_lock`, right before these
        `jobs` go on, or one starts with the `fresh` sources. A press that sends nothing, by the rule of the preview
        (`_to_send`), is never too old: it only writes saved answers."""
        named = {s["id"] for s in grant["sources"]}
        may = named & self._sendable()
        if may.isdisjoint(s["id"] for s in fresh) and not any(self._to_send(job, may) for job in jobs):
            return False
        return self._asked_since(grant.get("asked_times"), self.reorg.times_asked(named))

    def _sendable(self) -> set[str]:
        """The sources a request may hold now or once their file can be read. One that the person placed, turned off,
        deleted or called Personal is not among them, nor one that a standing request has out."""
        return {*self.reorg.in_line(), *self.reorg.unreadable()} - self._standing_out()

    def _to_send(self, job: dict[str, Any], sendable: Collection[str]) -> list[list[str]]:
        """The sources of each request this job still sends, when only the `sendable` ones may leave. One that
        another job under way has too leaves this job when it goes on (`_resume`). The preview and the check at the
        start both ask here, so a consent from a new preview is never refused."""
        jobs = self._jobs()
        older = jobs[[j["id"] for j in jobs].index(job["id"]) + 1 :] if waits_for_model(job) else []
        both = {j["id"] for j in older if waits_for_model(j)}
        under_way = (j for j in jobs if j["state"] in (PENDING, RUNNING) and j["id"] not in {job["id"], *both})
        may = set(sendable).difference(*map(holds, under_way))
        left = ([sid for sid in b["source_ids"] if sid in may] for b in self._unfinished(job))
        return [ids for ids in left if ids]

    def _only_writes(self, job: dict[str, Any]) -> bool:
        """Whether this stopped job has a saved answer to write and nothing to send."""
        answered = any(b["status"] == ANSWERED for b in self._with_saved_answers(job)["batches"])
        return answered and not self._to_send(job, self._sendable())

    def _unfinished(self, job: dict[str, Any]) -> list[dict[str, Any]]:
        return [b for b in self._with_saved_answers(job)["batches"] if b["status"] not in (BATCH_DONE, ANSWERED)]

    @staticmethod
    def _press_joins(holders: list[dict[str, Any]]) -> dict[str, Any]:
        return next((j for j in holders if j["state"] in (PENDING, RUNNING)), holders[0])

    def _resumed(self, holders: list[dict[str, Any]], fresh: list[Any]) -> list[dict[str, Any]]:
        """The jobs a press goes on with under its new grant. None: it starts a job, or joins one under way."""
        waiting = [job for job in holders if waits_for_model(job)]
        if waiting or fresh or not holders:
            return waiting
        job = self._press_joins(holders)
        return [] if job["state"] in (PENDING, RUNNING) else [job]

    def _hidden(self, source_ids: list[str]) -> set[str]:
        """Those of these sources that go out once their collection file can be read. One that no run would take even
        then, as it is turned off, is not among them."""
        unread = self.library.unread(self.library.workspace_id)
        hidden = {sid for sid in source_ids if unread.hides(sid)}
        return hidden - (self.library.hidden_rows().keys() - set(self.reorg.unreadable())) if hidden else hidden

    def resend_batches(self, source_ids: list[str]) -> int:
        """How many batches a press over these sources sends again although their request may already be
        paid for."""
        paid = self._without_result()
        with self._lock:
            return sum(1 for ids in self._run_of(source_ids)[1] if paid.intersection(ids))

    def _asked_before(self, source_ids: set[str]) -> set[str]:
        """Those of these sources that a model answered about without a suggestion. One whose last request had no
        result is counted with its batch in `resend_batches` instead."""
        asked: set[str] = self.reorg.unanswered() & source_ids
        return asked - self._without_result()

    def _without_result(self) -> set[str]:
        """The sources of each request that left and has had no result since, from the standing run or any job.
        The standing run never sends what a job sent, so its requests come before those of the jobs."""
        out: set[str] = self.reorg.without_result()
        for job in reversed(self._jobs()):
            for batch in self._with_saved_answers(job)["batches"]:
                if batch.get("calls") and not batch.get("refused"):
                    ids = set(batch["source_ids"]).difference(batch.get("skipped") or [])
                    out = out - ids if batch["status"] in (BATCH_DONE, ANSWERED) else out | ids
        return out

    def as_shown(self, job: dict[str, Any]) -> dict[str, Any]:
        """The row the screen reads, as if this version had saved it. An earlier one could stop with a saved answer it
        called lost or failed. Sai does not write that by itself, so such a job says to look at its list of sources."""
        shown: dict[str, Any] = self._with_saved_answers(job)
        if owes_an_answer(shown) and not owes_an_answer(job):
            shown.update(state=FAILED, reason="batches_failed")
        return shown

    def retry_offer(self, job: dict[str, Any]) -> dict[str, Any]:
        """retryable: a retry of this stopped job can still be paid by its own grant, or only writes saved answers. The
        first two counts are those of the consent, for what that retry sends. `asked_times` counts the requests with any
        source of the job, also of a done batch: without those it could stay the same when another window retried."""
        grant = self.get_grant(str(job.get("grant_id") or ""))
        spent = str(job.get("reason") or "").split(":")[0] in ("token_budget", "cost_budget", "egress_host_changed")
        if (
            job.get("v") != REORG_JOB_VERSION
            or job["state"] not in (FAILED, PARTIAL, WAITING_APPROVAL)
            or (
                (spent or self.grant_problem(grant) is not None)
                and self._unfinished(job)
                and not self._only_writes(job)
            )
        ):
            return {"retryable": False, "resend_batches": 0, "asked_before": 0, "asked_times": 0}
        paid, sends = self._without_result(), []
        for batch in self._unfinished(job):
            rows, skipped = self._covered_rows(job, batch["source_ids"])
            sends.append({row["id"] for row in rows} | self._hidden(skipped))
        every = set().union(*sends)
        return {
            "retryable": True,
            "resend_batches": sum(1 for ids in sends if ids & paid),
            "asked_before": len(self._asked_before(every)),
            "asked_times": self.reorg.times_asked(sources_of(job)) if every else 0,
        }

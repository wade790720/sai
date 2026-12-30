"""What a press or a retry of an organise job would send, and what of it a person would pay for again."""

from __future__ import annotations

import threading
from collections.abc import Collection
from typing import Any

from sai.knowledge.job_rows import (
    ANSWERED,
    BATCH_DONE,
    FAILED,
    PARTIAL,
    PENDING,
    REORG_JOB_VERSION,
    RUNNING,
    WAITING_APPROVAL,
    holds,
    owes_an_answer,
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
    _standing_out: Any
    _with_saved_answers: Any

    def preview(self) -> dict[str, Any]:
        """The organise preview the consent is made from: what one press sends, and to which provider.

        A press takes the sources never asked first, together with every job that waits for a model, which then moves
        to the service of this consent. With neither it goes on with a stopped job, and with no job at all it asks
        again about the sources that a model gave no suggestion for. So such a source is not paid for again on every
        press. `held` names each source left to another job.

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
            if not groups:
                groups = self.reorg.batches([sid for sid in run if sid in held] if joins else run)
            parts = [p for g in groups for p in ([s for s in g if s not in hidden], [s for s in g if s in hidden]) if p]
            taken = {sid for part in parts for sid in part}
            by_id = {job["id"]: job for job in holders}
            waiting = [sid for sid in ids if sid in held and sid not in taken and by_id[held[sid]] not in jobs]
            left = set(ids).difference(taken, waiting)
            later = left & again if taken.isdisjoint(again) else set()
            offers = {
                job_id: {"job_state": self.as_shown(by_id[job_id])["state"], **self.retry_offer(by_id[job_id])}
                for job_id in {held[sid] for sid in waiting}
            }
            view = {
                **self.reorg.preview(groups, split=len(parts) - len(groups), jobs=senders, route=route),
                "saved_job": next((job["id"] for job in jobs if joins and not self._unfinished(job)), None),
                "held": [{"source_id": sid, "job_id": held[sid], **offers[held[sid]]} for sid in waiting],
                "asked_before": 0 if joins else len(self._asked_before(taken)),
                "unread": len(taken & hidden),
                "later": len(later),
                "over": len(left - later),
                "busy": len(rows) - len(ids) + len(hidden - taken),
            }
            return view, parts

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
        left = [[[sid for sid in b["source_ids"] if sid in reach] for b in self._unfinished(job)] for job in jobs]
        # The first job also takes the sources that no job holds.
        senders = sum(1 for n, batches in enumerate(left) if any(batches) or (fresh and n == 0))
        return jobs, [ids for batches in left for ids in batches if ids] + self.reorg.batches(fresh), max(senders, 1)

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
        two counts are those of the consent, for what that retry sends."""
        grant = self.get_grant(str(job.get("grant_id") or ""))
        spent = str(job.get("reason") or "").split(":")[0] in ("token_budget", "cost_budget", "egress_host_changed")
        if (
            job.get("v") != REORG_JOB_VERSION
            or job["state"] not in (FAILED, PARTIAL, WAITING_APPROVAL)
            or ((spent or self.grant_problem(grant) is not None) and self._unfinished(job))
        ):
            return {"retryable": False, "resend_batches": 0, "asked_before": 0}
        paid, sends = self._without_result(), []
        for batch in self._unfinished(job):
            rows, skipped = self._covered_rows(job, batch["source_ids"])
            sends.append({row["id"] for row in rows} | self._hidden(skipped))
        return {
            "retryable": True,
            "resend_batches": sum(1 for ids in sends if ids & paid),
            "asked_before": len(self._asked_before(set().union(*sends))),
        }

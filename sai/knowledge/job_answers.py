"""Writing the suggestions of an organise batch from its saved answer."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from sai.knowledge.job_rows import ANSWERED, BATCH_DONE, BATCH_FAILED, PENDING, owes_an_answer
from sai.knowledge.library_reorg import parse
from sai.models.provider_chain import NOT_JSON

_log = logging.getLogger(__name__)

LOCAL_RETRIES = 3


class _Answers:
    """The part of LibraryJobs that writes what a model answered. It sends nothing and needs no grant.

    An answer is saved before it is written, so a stop between the two loses nothing. A source whose file cannot be
    read then keeps its place in an `answered` batch until it can be, and so does an answer that cannot be written."""

    reorg: Any
    _batch: Callable[..., dict[str, Any]]
    _covered_rows: Any
    _hidden: Callable[[list[str]], set[str]]
    _lock: threading.RLock
    _look_later: Callable[[str], None]
    _looks: dict[str, tuple[int, float]]
    _place: Callable[[], Any]
    _save: Callable[..., dict[str, Any]]
    get: Callable[[str], Any]

    @staticmethod
    def _asked_with(job: dict[str, Any]) -> dict[str, Any]:
        """What a request of this job is made with now, stored with its answer: a press can give the job another
        service, consent and names before the answer is written."""
        return {
            "provider": job["provider"],
            "scope": job["inputs"]["scope"],
            "planned": (job.get("naming") or {}).get("names"),
        }

    def _with_saved_answers(self, job: dict[str, Any]) -> dict[str, Any]:
        """The job as if this version had saved its answers. An earlier one stored no `asked_with`, and could leave a
        batch with a saved answer in another state than `answered`, from which it was sent and paid for again."""
        answers, batches = (job.get("checkpoint") or {}).get("answers") or {}, []
        for i, batch in enumerate(job.get("batches") or []):
            if batch["status"] == ANSWERED:
                batch = {"asked_with": self._asked_with(job), **batch}
            elif batch["status"] != BATCH_DONE and parse(answers.get(str(i), "")) is not None:
                batch = {"asked_with": self._asked_with(job), **batch, "status": ANSWERED, "reason": None}
            batches.append(batch)
        return {**job, "batches": batches}

    @staticmethod
    def _asked(batch: dict[str, Any]) -> list[str]:
        """The sources the answer of this batch is about."""
        return [sid for sid in batch["source_ids"] if sid not in (batch.get("skipped") or ())]

    def _answer_waits(self, batch: dict[str, Any]) -> bool:
        """Whether nothing of a saved answer can be written before a file can be read."""
        ids = self._asked(batch)
        return bool(ids) and self._hidden(ids) == set(ids)

    def _write_answers(self, job: dict[str, Any]) -> dict[str, Any]:
        """Writes what can be written of each saved answer."""
        job = self._with_saved_answers(job)
        for i, batch in enumerate(job["batches"]):
            if batch["status"] == ANSWERED and not self._answer_waits(batch):
                unread = self._hidden(self._asked(batch))
                rows, out = self._covered_rows(job, self._asked(batch), answered=True)
                job = self._write_batch(job, i, rows, [*(batch.get("skipped") or []), *out], unread)
        return job

    def _write_owed(self, job_id: str) -> dict[str, Any]:
        """Writes the saved answers of a job that waits for a person. It sends nothing, and the job then waits as
        before for what is left. The lock keeps a press and a cancel out until the rows are saved."""
        with self._lock:
            job: dict[str, Any] = self.get(job_id)
            if not owes_an_answer(job):
                return job
            self._look_later(job_id)
            job = self._write_answers(job)
            if all(b["status"] == BATCH_DONE for b in job["batches"]):
                job = self._save(job, state=PENDING, reason=None)  # nothing is left to send: the next run ends it
                self._looks.pop(job_id, None)
        self._place()
        return job

    def _write_batch(
        self, job: dict[str, Any], i: int, rows: list[dict[str, Any]], skipped: list[str], unread: set[str]
    ) -> dict[str, Any]:
        """Writes the answer for `rows`. The sources that only an unreadable file keeps out move to a last batch with
        the same answer. `unread`: those whose file could not be read before this. When this computer cannot write
        the answer, the batch stays `answered` for a later look."""
        batch, answers = job["batches"][i], (job.get("checkpoint") or {}).get("answers", {})
        parsed = parse(answers.get(str(i), ""))
        if parsed is None:
            return self._batch(job, i, status=BATCH_FAILED, reason=NOT_JSON)
        asked_with = batch["asked_with"]
        for attempt in range(1, LOCAL_RETRIES + 1):
            try:
                result = self.reorg._write(parsed, rows, model=batch.get("model") or "", job_id=job["id"], **asked_with)
                break
            except OSError:
                if attempt == LOCAL_RETRIES:
                    _log.exception("library job %s: a saved answer could not be written", job["id"])
                    return job
        got = {p["source_id"] for p in result["proposals"]}
        # Asked before and after the write, because a file can be lost, or come back, in between.
        late = (unread | self._hidden(self._asked(batch))) - got
        if late:
            later = {
                **batch,
                "source_ids": [sid for sid in batch["source_ids"] if sid in late],
                "skipped": [],
            }
            batches = [*job["batches"], later]
            batches[i] = {**batch, "source_ids": [sid for sid in batch["source_ids"] if sid not in late]}
            saved = {**answers, str(len(batches) - 1): answers[str(i)]}
            job = {**job, "batches": batches, "checkpoint": {**job["checkpoint"], "answers": saved}}
        return self._batch(
            job,
            i,
            status=BATCH_DONE,
            proposals=len(result["proposals"]),
            counts=result["counts"],
            missing=[r["id"] for r in rows if r["id"] not in got | late],
            skipped=[sid for sid in skipped if sid not in late],
        )

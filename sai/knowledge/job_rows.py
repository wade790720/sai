"""The rows of jobs.jsonl and grants.jsonl: a whole row, a patch row that is laid over the latest row of its id, and
the sources an organise job row covers and holds."""

from __future__ import annotations

import logging
from typing import Any

from sai.knowledge.library_reorg import PURPOSE

_log = logging.getLogger(__name__)

ROW_PATCH_VERSION = 1
PENDING, RUNNING, WAITING_APPROVAL = "PENDING", "RUNNING", "WAITING_APPROVAL"
SUCCEEDED, PARTIAL, FAILED, CANCELLED = "SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED"
TERMINAL = frozenset({SUCCEEDED, FAILED, CANCELLED})
NOT_SENT, SENT, ANSWERED, AMBIGUOUS = "not_sent", "sent", "answered", "ambiguous"
BATCH_PENDING, BATCH_DONE, BATCH_FAILED = "pending", "done", "failed"
#: Version of an organise job row. A row without `v` (one provider call, before SAI-408) still loads; it is
#: never run or retried again (outdated_job): the Owner starts a new run.
REORG_JOB_VERSION = 2
#: A PENDING job whose remaining batches have a source in a collection file that cannot be read, or that has
#: a saved answer this computer could not write yet. It goes on by itself.
FILE_UNREADABLE = "file_unreadable"
#: A PENDING job that goes on by itself once its provider, or one model of its grant, can answer.
NO_MODEL_YET = "waits_for_model"
#: Reason of a stopped job: a reset or a restore of the personal files began, so only a person goes on with it.
WORLD_RESET = "world_reset"


def _stat(path: Any) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def _lay(latest: dict[str, dict[str, Any]], row: Any) -> None:
    if not isinstance(row, dict) or not row.get("id"):
        return
    key = str(row["id"])
    if row.get("type") == "renewed":  # ADR-134 points 3 and 6, any purpose: expiry only; a revoke stays
        if key in latest:
            latest[key] = {**latest[key], **{k: row[k] for k in ("expires_at", "period_started_at", "at") if k in row}}
        return
    if "patch" not in row:
        latest[key] = row
        return
    if row["patch"] != ROW_PATCH_VERSION:
        _log.warning("skipped a %s row of unknown patch version %r", key, row["patch"])
        return
    base = latest.get(key)
    if base is None:
        return
    merged = {**base, **{k: v for k, v in row.items() if k not in ("patch", "answers")}}
    if row.get("answers"):
        checkpoint = base.get("checkpoint") or {}
        merged["checkpoint"] = {**checkpoint, "answers": {**(checkpoint.get("answers") or {}), **row["answers"]}}
    latest[key] = merged


def _patch(stored: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    old = (stored.get("checkpoint") or {}).get("answers") or {}
    answers = {k: v for k, v in ((row.get("checkpoint") or {}).get("answers") or {}).items() if old.get(k) != v}
    changed = {k: v for k, v in row.items() if k != "checkpoint" and stored.get(k) != v}
    return {"patch": ROW_PATCH_VERSION, "id": row["id"], **changed, **({"answers": answers} if answers else {})}


def sources_of(job: dict[str, Any], *, sent_only: bool = False) -> set[str]:
    if job.get("kind") != PURPOSE or job.get("v") != REORG_JOB_VERSION:
        return set()
    if sent_only:
        return {
            sid
            for b in job["batches"]
            if b.get("calls") or b["status"] in (BATCH_DONE, ANSWERED)
            for sid in b["source_ids"]
        }
    return {s["id"] for s in job["inputs"]["sources"]} | {sid for b in job["batches"] for sid in b["source_ids"]}


def waits_for_model(job: dict[str, Any]) -> bool:
    """Whether a press can still change where this job goes: nothing of it is out, and it only waits for a model."""
    return bool(job["state"] == PENDING and job.get("reason") == NO_MODEL_YET)


def owes_an_answer(job: dict[str, Any]) -> bool:
    """Whether a job that stopped for a person has a saved answer. Writing it needs no person, so Sai still does, but
    not after a cancel, and not after a reset or a restore began: a job from before it writes nothing by itself."""
    if job.get("cancel_requested_at") or job.get("reason") == WORLD_RESET:
        return False
    stopped = job["state"] in (WAITING_APPROVAL, PARTIAL, FAILED)
    return stopped and any(b["status"] == ANSWERED for b in job.get("batches") or [])


def holds(job: dict[str, Any]) -> set[str]:
    if job.get("kind") != PURPOSE or job.get("v") != REORG_JOB_VERSION or job["state"] in (SUCCEEDED, CANCELLED):
        return set()
    if job["state"] in (PENDING, RUNNING) and not waits_for_model(job):
        return {s["id"] for s in job["inputs"]["sources"]}
    return {sid for b in job["batches"] if b["status"] != BATCH_DONE for sid in b["source_ids"]}

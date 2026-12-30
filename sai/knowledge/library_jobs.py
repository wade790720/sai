"""LIBRARY-JOBS-001 (WS-B). Durable Library jobs that run under an Owner grant.

Two append-only files sit next to shelves.jsonl; the latest row per id wins:

- grants.jsonl: what one job may send, to whom, and for how long.
- jobs.jsonl: each job's state, checkpoints and provider call.

A save or a charge appends a patch row (`patch`: ROW_PATCH_VERSION): only the fields that changed, laid
over the row before it, and only the new answers, added to `checkpoint.answers`. A row without `patch` is
whole, as every row written before SAI-620 is.

Rules that make a job safe to leave running:

- A grant names purpose, Workspace, the exact source versions, the scope hash, provider, model, egress host, call
  and token budget, an optional money budget, expiry (at most 24 hours) and the Owner record. Only an Owner route
  creates one. Document text, a model reply or an API key never does.
- Every budget and grant check runs before the provider call. The grant's use and then the batch's mark
  are written as the request leaves (`_Counted`), so a request whose use cannot be written stays here unmarked.
- A request that was sent and has no recorded answer is ambiguous after a restart. It is never sent again
  automatically; only an Owner retry does that, and a retry uses another call from the grant.
- A revoked or expired grant stops the job before any later provider call. A job grant that a standing grant gave
  (`standing_grant_id`, SAI-679) reads as revoked once the standing grant is (ADR-134).
- Cancel is checked before each phase and before the call; an answer that
  arrives after a cancel is thrown away.

An organise job (library_reorg, version 2) is a run of batches. Each batch is a few sources, one model call plus
at most RETRIES_PER_BATCH billable retries, and a result: suggestions for its sources, or a recorded reason. The
grant covers the whole run: batches x (1 + RETRIES_PER_BATCH) calls, as the consent screen says. A batch that fails
leaves the others' suggestions in place.

A run of more than one batch with a free region slot starts with one naming call over all its sources (`naming`
on the job row). The grant counts it. Its names are stored, and the batches choose only from them. A naming call
that fails or has no recorded answer is never sent again in that job: the batches then name regions themselves, and
`naming.reason` says why.
"""

from __future__ import annotations

import builtins
import copy
import json
import logging
import math
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.knowledge import auto_growth, retrieval_grant
from sai.knowledge.job_answers import _Answers
from sai.knowledge.job_loop import _JobLoop
from sai.knowledge.job_offer import _Offers
from sai.knowledge.job_requests import (
    _Counted,
    _NotPaid,
    budget_problem,
    estimate_tokens,
    grant_models,
    grant_problem,
)
from sai.knowledge.job_rows import (
    AMBIGUOUS,
    ANSWERED,
    BATCH_DONE,
    BATCH_FAILED,
    BATCH_PENDING,
    CANCELLED,
    FAILED,
    FILE_UNREADABLE,
    NO_MODEL_YET,
    PARTIAL,
    PENDING,
    REORG_JOB_VERSION,
    ROW_PATCH_VERSION,
    RUNNING,
    SENT,
    SUCCEEDED,
    TERMINAL,
    WAITING_APPROVAL,
    _lay,
    _patch,
    _stat,
    holds,
    owes_an_answer,
    sources_of,
)
from sai.knowledge.library_reorg import (
    HEAD_CHARS,
    NAMING_PURPOSE,
    PIPELINE_VERSION,
    PURPOSE,
    RETRIES_PER_BATCH,
    ReorgError,
    consented_models,
    parse,
)
from sai.knowledge.requests_in_use import RowsInUse, TakenAway
from sai.models.egress import egress_host
from sai.models.provider_chain import (
    CHAIN_USED_UP,
    NOT_JSON,
    PROVIDER_REFUSED,
    order_models_for_library_walk,
    skipped_attempt,
    used_up,
    walk,
    walk_json,
)

_log = logging.getLogger(__name__)

TIMED_OUT, NO_FREE_QUOTA = "timed_out", "no_free_quota"
#: A file on this computer could not be read while a request was built, so that request did not leave.
READ_FAILED = "read_failed"

MAX_TTL_HOURS = 24
PROMPT_SLACK = 2_000


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(when: datetime | None = None) -> str:
    return (when or _now()).isoformat()


class LibraryJobs(_JobLoop, _Offers, _Answers):
    def __init__(self, reorg: Any) -> None:
        self.reorg = reorg
        self.library = reorg.library
        base = self.library.file.parent
        self.grants_file = base / "grants.jsonl"
        self.jobs_file = base / "jobs.jsonl"
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._wake = threading.Event()
        self._stopping = threading.Event()
        self._unattended: set[str] = set()
        self._looks: dict[str, tuple[int, float]] = {}
        self._broken: set[str] = set()
        self._unsaved: dict[str, dict[str, Any]] = {}
        self.retrieval: Any = None
        self.auto_growth: Any = None
        self.on_finish: Any = None
        self.retrieval_use_file = base / "retrieval_use.json"
        self._retrieval_seen: Any = ()
        self._retrieval_row: dict[str, Any] | None = None
        self._retrieval_used: dict[str, Any] | None = None
        self._parsed: dict[Any, tuple[tuple[int, int] | None, dict[str, dict[str, Any]]]] = {}

    def _latest(self, path: Any) -> dict[str, dict[str, Any]]:
        seen = _stat(path)
        parsed = self._parsed.get(path)
        if parsed is not None and parsed[0] == seen:
            return parsed[1]
        rows, _stats = read_jsonl_safe(path)
        latest: dict[str, dict[str, Any]] = {}
        for row in rows:
            _lay(latest, row)
        self._parsed[path] = (seen, latest)
        return latest

    def _append(self, path: Any, row: dict[str, Any]) -> dict[str, Any]:
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(row, ensure_ascii=False)
        before = _stat(path)
        repaired = append_jsonl_line(path, line)
        after, parsed = _stat(path), self._parsed.get(path)
        if (
            parsed is not None
            and parsed[0] == before
            and not repaired
            and after is not None
            and after[1] == (before[1] if before else 0) + len(line.encode("utf-8")) + 1
        ):
            latest = dict(parsed[1])
            _lay(latest, json.loads(line))
            self._parsed[path] = (after, latest)
        return row

    def _mine(self, row: dict[str, Any] | None) -> dict[str, Any] | None:
        return row if row and row.get("workspace_id") == self.library.workspace_id else None

    @staticmethod
    def _check_budgets(*budgets: Any) -> None:
        for budget in budgets:
            if budget is not None and (isinstance(budget, bool) or not isinstance(budget, (int, float))
                                       or not math.isfinite(budget) or budget <= 0):
                raise ReorgError("budget_invalid")

    def grant(
        self,
        *,
        consent: Any,
        max_calls: int | None = None,
        max_tokens: int | None = None,
        ttl_hours: float | None = None,
        max_cost_usd: float | None = None,
        price_per_mtok_usd: float | None = None,
    ) -> dict[str, Any]:
        """An Owner grant for one reorganize job, from the preview the Owner saw.

        Called only from the Owner route. It never widens: one purpose, one source set, one provider and its listed
        model chain (ADR-087), at most 24 hours.
        """
        if isinstance(consent, dict) and consent.get("purpose") == retrieval_grant.RETRIEVAL:
            return retrieval_grant.give(
                self,
                consent,
                max_tokens=max_tokens,
                ttl_hours=ttl_hours,
                max_cost_usd=max_cost_usd,
                price_per_mtok_usd=price_per_mtok_usd,
            )
        if isinstance(consent, dict) and consent.get("purpose") == auto_growth.PURPOSE and self.auto_growth is not None:
            return self.auto_growth.turn_on(consent, max_tokens=max_tokens, ttl_hours=ttl_hours,
                                            max_cost_usd=max_cost_usd, price_per_mtok_usd=price_per_mtok_usd)
        if not isinstance(consent, dict) or consent.get("purpose") != PURPOSE:
            raise ReorgError("consent_required")
        self._check_budgets(max_calls, max_tokens, ttl_hours, max_cost_usd, price_per_mtok_usd)
        preview, parts = self._offer()
        if not preview.get("provider"):
            raise ReorgError("no_model")
        if not preview["source_ids"]:
            raise ReorgError("sources_busy", 409) if preview["busy"] else ReorgError("nothing_to_organize")
        if any(consent.get(k) != preview[k] for k in ("provider", "egress_host", "scope")):
            raise ReorgError("consent_mismatch", 409)
        # ADR-087: the grant covers this provider, any model in the chain the preview listed.
        # A consent that names only one model keeps that meaning.
        models = consented_models(consent, preview.get("model"), preview.get("chain") or [])
        if models is None:
            raise ReorgError("consent_mismatch", 409)
        if max_cost_usd is not None and not price_per_mtok_usd:
            raise ReorgError("price_required")
        hours = min(max(float(ttl_hours or MAX_TTL_HOURS), 0.01), MAX_TTL_HOURS)
        unread = self._unread_hashes(preview["source_ids"])
        sources = [
            {"id": sid, "content_hash": unread[sid] if sid in unread else self.library.content_hash(sid)}
            for sid in preview["source_ids"]
        ]
        plan_calls = int(preview["max_calls"])
        if max_tokens is None:
            titles = self.reorg.run_titles(preview["source_ids"])
            # A source whose file cannot be read now counts with the longest title and text a row can hold.
            longest = {"title": "x" * 200, "head": "x" * HEAD_CHARS, "region_id": None}
            per_call = PROMPT_SLACK + max(
                estimate_tokens(
                    self.reorg.build_request(
                        [*self.reorg.catalogue(ids), *({"id": sid, **longest} for sid in ids if sid in unread)], titles
                    )
                )
                for ids in parts
            )
            max_tokens = (plan_calls - preview["naming_calls"]) * per_call
            if preview["naming_calls"]:
                names = self.reorg.naming_request(self.reorg.catalogue(preview["source_ids"]))
                max_tokens += preview["naming_calls"] * (PROMPT_SLACK + estimate_tokens(names))
        row = {
            "id": f"grant_{uuid4().hex[:12]}",
            "purpose": PURPOSE,
            "workspace_id": self.library.workspace_id,
            "sources": sources,
            "scope": preview["scope"],
            "provider": preview["provider"],
            "model": models[0] if len(models) == 1 else None,
            "chain": models,
            "egress_host": preview["egress_host"],
            "max_calls": min(int(max_calls or plan_calls), plan_calls),
            "max_tokens": max(int(max_tokens), 1),
            "plan": {"batch_size": preview["batch_size"], "batches": preview["batches"],
                     "retries_per_batch": preview["retries_per_batch"], "naming_calls": preview["naming_calls"]},
            "max_cost_usd": max_cost_usd,
            "price_per_mtok_usd": price_per_mtok_usd,
            "expires_at": _iso(_now() + timedelta(hours=hours)),
            "revoked_at": None,
            "used_calls": 0,
            "used_tokens_est": 0,
            "authorization": {"actor": "owner", "via": "POST /v1/library/grants", "at": _iso(),
                              "preview": {"count": preview["count"], "head_chars": preview["head_chars"]}},
            "at": _iso(),
        }  # fmt: skip
        with self._lock:
            return self._append(self.grants_file, row)

    def retrieval_preview(self) -> dict[str, Any]:
        return retrieval_grant.preview(self)

    def retrieval_may_install(self) -> bool:
        return retrieval_grant.may_install(self)

    def retrieval_permit(self, tokens: int) -> str | None:
        return retrieval_grant.permit(self, tokens)

    def get_grant(self, grant_id: str) -> dict[str, Any] | None:
        row = self._mine(self._latest(self.grants_file).get(grant_id))
        if row is None or row.get("purpose") == auto_growth.PURPOSE or row.get("type") == "renewed":
            from sai.knowledge.standing_grant import fold_file

            folded = self._mine(fold_file(self.grants_file).get(grant_id))
            if folded is not None:
                return copy.deepcopy(folded)
        standing = self.get_grant(row["standing_grant_id"]) if row and row.get("standing_grant_id") else None
        if row is not None and standing is not None and standing.get("revoked_at") and not row.get("revoked_at"):
            row = {**row, "revoked_at": standing["revoked_at"]}
        return copy.deepcopy(row)

    def revoke(self, grant_id: str) -> dict[str, Any]:
        with self._lock:
            grant = self.get_grant(grant_id)
            if grant is None:
                raise ReorgError("not_found", 404)
            if grant.get("revoked_at"):
                return grant
            return self._append(self.grants_file, {**grant, "revoked_at": _iso(), "at": _iso()})

    @staticmethod
    def grant_problem(grant: dict[str, Any] | None, *, paid: bool = False) -> str | None:
        return grant_problem(grant, now=_now(), paid=paid)

    def create(self, grant_id: str) -> dict[str, Any]:
        grant = self.get_grant(grant_id)
        if grant is None:
            raise ReorgError("not_found", 404)
        if grant.get("purpose", PURPOSE) != PURPOSE:
            raise ReorgError("grant_wrong_purpose", 409)
        problem = self.grant_problem(grant)
        if problem:
            raise ReorgError(problem, 409)
        plan = grant.get("plan") or {}
        if not plan:
            raise ReorgError("outdated_grant", 409)
        with self._lock:
            out = self._standing_out()
            wanted = [s for s in grant["sources"] if s["id"] not in out]
            held, holders = self._held({s["id"] for s in wanted})
            sources = [s for s in wanted if s["id"] not in held]
            if jobs := self._resumed(holders, sources):
                for job in reversed(jobs[1:]):
                    self._go_on(job, grant)
                return self._go_on(jobs[0], grant, sources)
            if not sources:
                if not holders:
                    raise ReorgError("sources_busy", 409)
                return copy.deepcopy(self._press_joins(holders))
            ids = [s["id"] for s in sources]
            size = plan["batch_size"]
            return self._append(self.jobs_file, {
                "v": REORG_JOB_VERSION,
                "id": f"ljob_{uuid4().hex[:12]}",
                "workspace_id": self.library.workspace_id,
                "kind": PURPOSE,
                "grant_id": grant_id,
                "inputs": {"sources": sources, "scope": grant["scope"], **plan, "batches": math.ceil(len(ids) / size),
                           "held_by_jobs": held},
                "pipeline_version": PIPELINE_VERSION,
                "state": PENDING,
                "reason": None,
                "provider": grant["provider"],
                "batches": [{"source_ids": ids[i:i + size], "status": BATCH_PENDING, "reason": None, "calls": 0}
                            for i in range(0, len(ids), size)],
                **({"naming": {"status": BATCH_PENDING}} if plan.get("naming_calls") and len(ids) > size else {}),
                "checkpoint": {"answers": {}},
                "cancel_requested_at": None,
                "result": None,
                "created_at": _iso(),
                "at": _iso(),
            })

    def _unread_hashes(self, source_ids: builtins.list[str]) -> dict[str, str | None]:
        """The content hash of each of these sources whose file cannot be read now, from the job that holds it. The
        source leaves only if its content is still the same once the file can be read."""
        hidden, out = self._hidden(source_ids), {}
        for job in reversed(self._jobs()):
            out.update({s["id"]: s.get("content_hash") for s in job["inputs"]["sources"] if s["id"] in hidden})
        return out

    def _go_on(
        self, job: dict[str, Any], grant: dict[str, Any], more: builtins.list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        """A press goes on with this job under its new grant, and with the sources `more` in new batches behind it.

        The planned region names came from the titles the older consent named, so they are asked for again when this
        one names other sources: a name can tell what a title said, and the new sources may need others."""
        job = self._with_saved_answers(job)
        ids, plan = [s["id"] for s in more or []], grant.get("plan") or {}
        size = int(plan.get("batch_size") or 1)
        left = {sid for batch in self._unfinished(job) for sid in batch["source_ids"]}
        kept = {s["id"]: s for s in job["inputs"]["sources"] if s["id"] not in left}
        kept |= {s["id"]: s for s in grant["sources"] if s["id"] in left or s["id"] in ids}
        fresh = [
            {"source_ids": ids[i : i + size], "status": BATCH_PENDING, "reason": None, "calls": 0}
            for i in range(0, len(ids), size)
        ]
        names: dict[str, Any] = {}
        if set((job.get("naming") or {}).get("source_ids") or ()) != {s["id"] for s in grant["sources"]}:
            names = {"naming": {"status": BATCH_PENDING} if plan.get("naming_calls") else None}
        return self._resume(
            {
                **job,
                **names,
                "grant_id": grant["id"],
                "provider": grant["provider"],
                "batches": [*job["batches"], *fresh],
                "inputs": {**job["inputs"], **plan, "scope": grant["scope"], "sources": [*kept.values()]},
            }
        )

    def _standing_out(self) -> set[str]:
        return self.auto_growth.queue().out() if self.auto_growth is not None else set()

    def job_sources(self, *, other_than: str | None = None) -> set[str]:
        """The sources of every organise job that waits to run or runs, without the job `other_than`."""
        return {
            sid
            for job in self._jobs()
            if job["state"] in (PENDING, RUNNING) and job["id"] != other_than
            for sid in holds(job)
        }

    def working(self) -> bool:
        """Whether an organise job runs or is about to. One that waits for a file or a model does not count."""
        return any(
            job["state"] in (PENDING, RUNNING)
            and job.get("reason") not in (FILE_UNREADABLE, NO_MODEL_YET)
            and holds(job)
            for job in self._jobs()
        )

    def in_flight(self) -> set[str]:
        """The sources nobody else may send now: a waiting or running job holds them, or a standing organise request
        with them is out. A press and the standing run both ask here, under `_lock`, before they take a source."""
        return self.job_sources() | self._standing_out()

    def get(self, job_id: str) -> dict[str, Any] | None:
        return copy.deepcopy(self._mine(self._latest(self.jobs_file).get(job_id)))

    def _jobs(self) -> list[dict[str, Any]]:
        rows = [r for r in self._latest(self.jobs_file).values() if self._mine(r)]
        rows.sort(key=lambda r: r.get("created_at") or "", reverse=True)
        return rows

    def list(self, limit: int = 20) -> list[dict[str, Any]]:
        return copy.deepcopy(self._jobs()[:limit])

    def _save(self, job: dict[str, Any], **changes: Any) -> dict[str, Any]:
        with self._lock:
            row = {**job, **changes, "at": _iso()}
            stored = self._latest(self.jobs_file).get(job["id"])
            if stored and stored.get("cancel_requested_at") and "cancel_requested_at" not in changes:
                row["cancel_requested_at"] = stored["cancel_requested_at"]
            self._append(self.jobs_file, _patch(stored, row) if stored else row)
        ended = changes.get("state") in (SUCCEEDED, PARTIAL, FAILED) and (stored or {}).get("state") != changes["state"]
        if ended and self.on_finish is not None and row.get("kind") == PURPOSE:
            self.on_finish(row)
        return copy.deepcopy(row)

    def _save_answer(self, job: dict[str, Any]) -> dict[str, Any]:
        """Saves a row with an answer that was just paid for. When that fails, `_end_broken_runs` tries again."""
        try:
            return self._save(job)
        except Exception:
            self._unsaved[job["id"]] = job
            raise

    def cancel(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self.get(job_id)
            if job is None:
                raise ReorgError("not_found", 404)
            if job["state"] in TERMINAL:
                return job
            if job["state"] == RUNNING:
                return self._save(job, cancel_requested_at=_iso())
            return self._save(job, cancel_requested_at=_iso(), state=CANCELLED, reason="cancelled")

    def retry(self, job_id: str, grant_id: str | None = None) -> dict[str, Any]:
        """Owner retry of a FAILED, waiting or PARTIAL job. A resend uses another call from a grant.

        `grant_id` attaches a new Owner grant, for example when the old one is used up or
        expired. It must cover the same sources (same scope).
        """
        with self._lock:
            job, grant = self.get(job_id), None
            if job is None:
                raise ReorgError("not_found", 404)
            if job["state"] not in (FAILED, PARTIAL, WAITING_APPROVAL):
                raise ReorgError("not_retryable", 409)
            if job.get("v") != REORG_JOB_VERSION:
                raise ReorgError("outdated_job", 409)
            if grant_id is not None:
                grant = self.get_grant(grant_id)
                if grant is None:
                    raise ReorgError("not_found", 404)
                if grant.get("purpose", PURPOSE) != PURPOSE:
                    raise ReorgError("grant_wrong_purpose", 409)
                if grant["scope"] != job["inputs"]["scope"]:
                    raise ReorgError("consent_mismatch", 409)
            mine, newer = holds(job), True
            for other in self._jobs():
                if other["id"] == job["id"]:
                    newer = False
                elif (newer or other["state"] in (PENDING, RUNNING)) and sources_of(
                    other, sent_only=other["state"] == CANCELLED
                ) & mine:
                    raise ReorgError("sources_held", 409)
            return self._go_on(job, grant) if grant is not None else self._resume(job)

    def _resume(self, job: dict[str, Any]) -> dict[str, Any]:
        """Back in line at once. A source that another job or a standing request has out leaves this job."""
        self._unattended.discard(job["id"])
        self._looks.pop(job["id"], None)
        busy = self.job_sources(other_than=job["id"]) | self._standing_out()
        again = {"status": BATCH_PENDING, "reason": None}
        batches = [
            b
            if b["status"] in (BATCH_DONE, ANSWERED)
            else {**b, **again, "source_ids": [sid for sid in b["source_ids"] if sid not in busy]}
            for b in job["batches"]
        ]
        inputs = {**job["inputs"], "sources": [s for s in job["inputs"]["sources"] if s["id"] not in busy]}
        return self._save(job, state=PENDING, reason=None, batches=batches, inputs=inputs, cancel_requested_at=None)

    def recover(self) -> builtins.list[str]:
        """After a restart: a RUNNING job resumes, unless its request was sent and has no answer. It and a job that
        waited go on without a person, so they also wait for a model that cannot answer yet."""
        changed = []
        with self._lock:
            for job in self._jobs():
                if job["state"] == PENDING:
                    self._unattended.add(job["id"])
                if job["state"] != RUNNING:
                    continue
                job = self._with_saved_answers(job)
                sent = [i for i, b in enumerate(job["batches"]) if b["status"] == SENT]
                if sent:
                    self._lost(job, sent[0])
                else:
                    self._save(job, state=PENDING, reason="resumed_after_restart")
                    self._unattended.add(job["id"])
                changed.append(job["id"])
        return changed

    def _stop_if_cancelled(self, job: dict[str, Any]) -> dict[str, Any] | None:
        fresh = self.get(job["id"]) or job
        if fresh.get("cancel_requested_at"):
            return self._save({**job, "cancel_requested_at": fresh["cancel_requested_at"]},
                              state=CANCELLED, reason="cancelled")
        return None

    def _wait_unattended(self, job: dict[str, Any], reason: str) -> dict[str, Any]:
        """Back to PENDING, unless a person cancelled while the run was busy. The next look comes later than now."""
        with self._lock:
            self._look_later(job["id"])
            return self._stop_if_cancelled(job) or self._save(job, state=PENDING, reason=reason)

    def _wait(self, job: dict[str, Any], reason: str, state: str = WAITING_APPROVAL) -> dict[str, Any]:
        """Stopped for a person, unless a person cancelled while the run was busy."""
        with self._lock:
            return self._stop_if_cancelled(job) or self._save(job, state=state, reason=reason)

    def _lost(
        self, job: dict[str, Any], i: int, reason: str = "request_sent_no_answer: it may have been charged"
    ) -> dict[str, Any]:
        """The request of batch i left and its answer never came."""
        batches = [*job["batches"]]
        batches[i] = {**batches[i], "status": AMBIGUOUS, "reason": "ambiguous"}
        return self._wait({**job, "batches": batches}, f"{reason}; not resent", PARTIAL)

    def _batch(self, job: dict[str, Any], i: int, **values: Any) -> dict[str, Any]:
        if values.get("status") == BATCH_DONE:  # the screen names the reason of each skipped source
            values["unread"] = sorted(self._hidden(values["skipped"]))
        batches = list(job["batches"])
        batches[i] = {**batches[i], **values}
        return self._save(job, batches=batches)

    def process(self, job_id: str) -> dict[str, Any]:
        """Run one job from its last checkpoint. Never sends a request twice on its own. A job that waits for a person
        only has its saved answers written."""
        if owes_an_answer(self.get(job_id) or {"state": None}):
            return self._write_owed(job_id)
        with self._lock:  # a press can give a waiting job another grant, so nothing comes between the read and the save
            job = self.get(job_id)
            if job is None:
                raise ReorgError("not_found", 404)
            if job["state"] != PENDING:
                return job
            if job.get("cancel_requested_at"):
                return self._save(job, state=CANCELLED, reason="cancelled")
            job = self._save(job, state=RUNNING, reason=None)
        if job.get("v") != REORG_JOB_VERSION:
            return self._save(job, state=FAILED, reason="outdated_job")
        job = self._write_answers(job)
        if (stopped := self._stop_if_cancelled(job)) is not None:
            return stopped
        if (job.get("naming") or {}).get("status") in (BATCH_PENDING, SENT) and not self._stopping.is_set():
            job = self._name_regions(job)
        for i in range(len(job["batches"])):
            status = job["batches"][i]["status"]
            if status in (BATCH_DONE, BATCH_FAILED, ANSWERED):
                continue
            if status in (SENT, AMBIGUOUS):
                return self._lost(job, i)
            if (stopped := self._stop_if_cancelled(job)) is not None:
                return stopped
            if self._stopping.is_set():
                self._unattended.add(job["id"])
                return self._save(job, state=PENDING, reason="stopped_before_the_next_request")
            job, stop = self._run_batch(job, i)
            if stop is not None:
                return stop
        left = {b["status"] for b in job["batches"]}
        if left & {BATCH_PENDING, ANSWERED}:
            self._place()
            # A saved answer needs no grant, so its job stays in line until the file can be read.
            if ANSWERED not in left and (problem := self.grant_problem(self.get_grant(job["grant_id"]))):
                return self._wait(job, problem)
            self._unattended.add(job["id"])
            return self._wait_unattended(job, FILE_UNREADABLE)
        return self._finish(job)

    def _place(self) -> int | None:
        try:
            return len(self.reorg.place_unplaced())
        except Exception:
            _log.exception("organise: placing the 未歸屬 sources failed")
            return None

    def _finish(self, job: dict[str, Any]) -> dict[str, Any]:
        done = [b for b in job["batches"] if b["status"] == BATCH_DONE]
        counts: dict[str, int] = {}
        for b in done:
            for key, value in (b.get("counts") or {}).items():
                counts[key] = counts.get(key, 0) + int(value)
        result = {"proposals": sum(int(b.get("proposals") or 0) for b in done), "counts": counts,
                  "batches_done": len(done), "batches_failed": len(job["batches"]) - len(done)}
        if (placed := self._place()) is not None:
            result["placed"] = placed
        state = SUCCEEDED if len(done) == len(job["batches"]) else PARTIAL if done else FAILED
        return self._save(job, state=state, reason=None if state == SUCCEEDED else "batches_failed", result=result)

    def _covered_rows(
        self, job: dict[str, Any], ids: builtins.list[str], *, answered: bool = False
    ) -> tuple[builtins.list[dict[str, Any]], builtins.list[str]]:
        """The rows of these sources that go out now, and the sources left out. A source with a suggestion that another
        run was paid for is in neither, unless the batch is `answered` and has only to be written."""
        if not answered:
            suggested = {p["source_id"] for p in self.reorg.pending()}
            ids = [sid for sid in ids if sid not in suggested]
        may = set(self._consented(job, answered=answered))
        rows = [r for r in self.reorg.catalogue(ids) if r["id"] in may]
        sent = {r["id"] for r in rows}
        return rows, [sid for sid in ids if sid not in sent]

    def _consented(self, job: dict[str, Any], *, answered: bool = False) -> builtins.list[str]:
        """The sources of the run whose text or title a request may hold: the grant in force names them, and their
        content is the one it names. A press can give the job a grant for another service and fewer sources, so
        `inputs` alone does not say it. It does for an `answered` batch, which only has to be written."""
        inputs = {s["id"]: s.get("content_hash") for s in job["inputs"]["sources"]}
        grant = {} if answered else self.get_grant(job["grant_id"]) or {}
        named = inputs if answered else {s["id"]: s.get("content_hash") for s in grant.get("sources") or []}
        return [sid for sid in inputs if sid in named and self.library.content_hash(sid) == named[sid]]

    def _held_back(self, rows: builtins.list[dict[str, Any]], skipped: builtins.list[str]) -> bool:
        """Whether nothing of a batch (its `_covered_rows`) can go out before a file can be read. The run and the wait
        both ask here."""
        return not rows and bool(skipped) and self._hidden(skipped) == set(skipped)

    def _usable_grant(self, job: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
        grant = self.get_grant(job["grant_id"])
        problem = self.grant_problem(grant)
        if problem or grant is None:
            return grant, problem
        router, provider = self.reorg.router, grant["provider"]
        eligible = router.eligible_providers() if router is not None else []
        if provider not in (eligible or []):
            return grant, "provider_unavailable"
        return grant, "egress_host_changed" if egress_host(router, provider) != grant["egress_host"] else None

    def _all_refused(self, provider: str, models: builtins.list[str]) -> builtins.list[dict[str, Any]]:
        """The attempts row of each model when none may be called now, else []."""
        router = self.reorg.router
        refused = [(m, router.route_refusal(provider, m)) for m in models] if hasattr(router, "route_refusal") else []
        return [skipped_attempt(router, provider, m, c) for m, c in refused] if all(c for _m, c in refused) else []

    def _name_regions(self, job: dict[str, Any]) -> dict[str, Any]:
        def end(**values: Any) -> dict[str, Any]:
            return self._save(job, naming={**job["naming"], "status": BATCH_FAILED, **values})

        if job["naming"]["status"] == SENT:
            return end(reason=AMBIGUOUS)
        with self._lock:
            grant, problem = self._usable_grant(job)
            if problem or grant is None or self._all_refused(grant["provider"], grant_models(grant)):
                return job
            waiting = [b for b in job["batches"] if b["status"] == BATCH_PENDING]
            rows, skipped = self._covered_rows(job, [sid for b in waiting for sid in b["source_ids"]])
            if not rows and self._hidden(skipped):
                return job
            request = self.reorg.naming_request(rows)
            tokens = estimate_tokens(request)
            if not rows or not self.reorg.free_slots() or not (grant.get("plan") or {}).get("naming_calls"):
                return end(reason="not_needed")
            if int(grant["max_calls"]) - int(grant["used_calls"]) <= len(waiting):
                return end(reason="calls_used_up")
            titles = self.reorg.run_titles(self._consented(job))
            to_send = [[r for r in rows if r["id"] in b["source_ids"]] for b in waiting]
            batch_tokens = sum(estimate_tokens(self.reorg.build_request(batch_rows, titles)) + PROMPT_SLACK
                               for batch_rows in to_send if batch_rows)
            if problem := budget_problem(grant, tokens + batch_tokens):
                return end(reason=problem)
            known = self.reorg.known_names()

        def count() -> Callable[[], None]:
            nonlocal job
            before = job["naming"]
            with self._lock:
                self._charge(job, tokens)
                job = self._save(job, naming={"status": SENT, "sent_at": _iso(), "tokens_est": tokens, "known": known})

            def take_back() -> None:
                nonlocal job
                with self._lock:
                    job = self._save(job, naming=before)
                    self._charge(job, -tokens, calls=-1)

            return take_back

        counted = _Counted(self.reorg.router, count)
        clock = time.perf_counter()
        try:
            asking = RowsInUse(counted, self.library, rows, self.reorg.naming_request)
            response, attempts, stop = walk(
                asking,
                request,
                provider=grant["provider"],
                models=grant_models(grant),
                task_type=NAMING_PURPOSE,
                before=lambda _model: self.grant_problem(self.get_grant(job["grant_id"]), paid=True),
            )
        except TakenAway:
            return end(reason="not_needed")
        except Exception as exc:
            if not counted.out:
                _log.exception("organise: the naming request was not built")
                return end(reason=READ_FAILED)
            return end(reason=f"request_outcome_unknown: {type(exc).__name__}")
        seen = {"seconds": round(time.perf_counter() - clock, 1), "attempts": attempts,
                "model": getattr(response, "model", None)}
        if stop:
            return end(reason=stop, **seen)
        if getattr(response, "status", "ok") != "ok":
            return end(reason=str(getattr(response, "error_code", None) or "provider_error"), **seen)
        if getattr(response, "provider", grant["provider"]) != grant["provider"]:
            return end(reason="provider_mismatch", **seen)
        names, problem = self.reorg.read_names(getattr(response, "text", "") or "")
        if problem:
            return end(reason=problem, **seen)
        named = {"status": BATCH_DONE, "names": names, "source_ids": [row["id"] for row in asking.rows]}
        return self._save_answer({**job, "naming": {**job["naming"], **named, **seen}})

    def _set_aside(
        self, job: dict[str, Any], i: int, batch: dict[str, Any], out: builtins.list[str]
    ) -> tuple[dict[str, Any], builtins.list[str]]:
        """Moves the sources of batch i that only an unreadable file keeps out to a last batch, which waits for the
        file. `batch`: the row before this request. Returns the job, not saved yet because an answer may be in hand,
        and the rest of `out`, the sources left out."""
        hidden = self._hidden(out)
        if not hidden:
            return job, out
        batches = [*job["batches"]]
        batches[i] = {**batches[i], "source_ids": [sid for sid in batches[i]["source_ids"] if sid not in hidden]}
        later: dict[str, Any] = {
            "source_ids": [sid for sid in out if sid in hidden],
            "status": BATCH_PENDING,
            "reason": None,
            "calls": batch.get("calls") or 0,
            "refused": bool(batch.get("refused")),
            "set_aside": True,
        }
        last = batches[-1]
        same = last.get("set_aside") and all(last[k] == later[k] for k in ("status", "calls", "refused"))
        if i < len(batches) - 1 and same:
            ids = [*last["source_ids"], *later["source_ids"]]
            if len(ids) <= int(job["inputs"].get("batch_size") or 0):
                later = {**last, "source_ids": ids}
                batches.pop()
        return {**job, "batches": [*batches, later]}, [sid for sid in out if sid not in hidden]

    def _run_batch(self, job: dict[str, Any], i: int) -> tuple[dict[str, Any], dict[str, Any] | None]:
        batch = job["batches"][i]
        rows, skipped = self._covered_rows(job, batch["source_ids"])
        if self._held_back(rows, skipped):
            return job, None  # still pending: `process` waits for the file
        job, skipped = self._set_aside(job, i, batch, skipped)
        batch = job["batches"][i]
        if not rows:
            return self._batch(job, i, status=BATCH_DONE, skipped=skipped, proposals=0, missing=[]), None
        called = [a for a in batch.get("attempts") or [] if not a.get("skipped_known")]
        router = self.reorg.router
        with self._lock:
            if job["id"] in self._unattended and self._no_model_yet(job):
                return job, self._wait_unattended(job, NO_MODEL_YET)
            grant, problem = self._usable_grant(job)
            if problem:
                return job, self._wait(job, problem)
            assert grant is not None  # a missing grant is a problem
            provider, models = grant["provider"], grant_models(grant)
            if skipped_models := self._all_refused(provider, models):
                codes = [row["error_code"] for row in skipped_models]
                reason = (
                    TIMED_OUT
                    if "TIMEOUT" in codes
                    else NO_FREE_QUOTA
                    if set(codes) == {"QUOTA_EXHAUSTED"}
                    else "provider_unavailable"
                )
                job = self._batch(
                    job,
                    i,
                    status=BATCH_FAILED,
                    reason=reason,
                    error_code=codes[0],
                    attempts=[*called, *skipped_models],
                )
                return job, (None if reason == TIMED_OUT else self._wait(job, reason))
            naming = job.get("naming") or {}
            run = self._consented(job)
            named = naming.get("source_ids") or run  # a job from before the field
            try:
                stale = bool(naming.get("names")) and bool(
                    self.reorg.names_changed(naming["known"], naming["names"]) or self.library.taken_away(named)
                )
            except Exception:
                return self._not_built(job, i, batch.get("calls") or 0), None
            if stale:
                naming = {**naming, "status": BATCH_FAILED, "reason": "names_changed", "names": None}
                job = self._save(job, naming=naming)
            names = naming.get("names")

            def build(asked: list[dict[str, Any]]) -> Any:
                # The planned names came from the titles of all of `named`, so none is shown once one of them left.
                shown = [] if names and self.library.taken_away(named) else names
                return self.reorg.build_request(asked, self.reorg.run_titles(run), shown)

            request = build(rows)
            tokens = estimate_tokens(request)
            problem = budget_problem(grant, tokens)
            if problem:
                return job, self._wait(job, problem)

        left: set[str] = set()  # the sources of the request that left

        def count() -> Callable[[], None]:
            nonlocal job
            first, request_id = not counted.calls, f"req_{uuid4().hex[:12]}"
            with self._lock:
                if first:
                    g = self.get_grant(job["grant_id"])
                    if problem := self.grant_problem(g) or budget_problem(g, tokens):
                        raise _NotPaid(problem)
                self._charge(job, tokens)
                if first:
                    left.update(r["id"] for r in asking.rows)
                    left_here = [*skipped, *(r["id"] for r in rows if r not in asking.rows)]
                    job = self._batch(
                        job,
                        i,
                        status=SENT,
                        request_id=request_id,
                        tokens_est=tokens,
                        sent_at=_iso(),
                        calls=1,
                        skipped=left_here,
                        refused=False,
                    )

            def take_back() -> None:
                nonlocal job
                with self._lock:
                    if first:
                        left.clear()
                        batches = [
                            {**batch, "unsent": request_id} if n == i else b for n, b in enumerate(job["batches"])
                        ]
                        job = self._save(job, batches=batches)
                    self._charge(job, -tokens, calls=-1)

            return take_back

        started: list[bool] = []

        def before(_model: str | None) -> str | None:
            if not started:
                started.append(True)
                return None
            return self.grant_problem(self.get_grant(job["grant_id"]), paid=True)

        def charge() -> str | None:
            with self._lock:
                if counted.calls >= 1 + RETRIES_PER_BATCH:
                    return "calls_used_up"
                g = self.get_grant(job["grant_id"])
                problem = self.grant_problem(g) or budget_problem(g, tokens)
                counted.due = problem is None
            return problem

        # A model that timed out earlier in this run goes last for a new batch. The request that timed out
        # is never resent (JOB-RETRY-TIMEOUT-001).
        models = order_models_for_library_walk(router, provider, models) or models
        clock = time.perf_counter()
        counted = _Counted(router, count)
        asking = RowsInUse(counted, self.library, rows, build)
        try:
            response, attempts, stop, _parsed = walk_json(
                asking,
                request,
                provider=provider,
                models=models,
                task_type=PURPOSE,
                parse_fn=parse,
                before=before,
                charge=charge,
            )
        except TakenAway:
            job, late = self._set_aside(job, i, batch, [r["id"] for r in rows if r["id"] not in left])
            skipped = [*skipped, *late, *left]
            calls = counted.calls or batch.get("calls") or 0
            return self._batch(job, i, status=BATCH_DONE, skipped=skipped, proposals=0, missing=[], calls=calls), None
        except _NotPaid as exc:
            return job, self._wait(job, str(exc))
        except Exception as exc:
            if not counted.out:
                return self._not_built(job, i, counted.calls or batch.get("calls") or 0), None
            return job, self._lost(job, i, f"request_outcome_unknown: {type(exc).__name__}")
        job, late = self._set_aside(job, i, batch, [r["id"] for r in rows if r["id"] not in left])
        skipped = [*skipped, *late, *(r["id"] for r in rows if r["id"] in left and r not in asking.rows)]
        rows = asking.rows
        seen: dict[str, Any] = {"attempts": [*called, *attempts], "skipped": skipped}
        if counted.calls:
            sent = [a for a in attempts if not a.get("skipped_known")]
            seen = {
                "calls": counted.calls,
                "refused": all(a.get("error_code") in PROVIDER_REFUSED for a in sent)
                and (not batch.get("calls") or bool(batch.get("refused"))),
                "seconds": round(time.perf_counter() - clock, 1),
                "attempts": attempts,
                "model": getattr(response, "model", None),
                "skipped": skipped,
            }
        if stop == NOT_JSON:
            return self._batch(job, i, status=BATCH_FAILED, reason=NOT_JSON, **seen), None
        if stop:
            job = self._batch(job, i, status=BATCH_FAILED, reason=stop.split(":")[0], **seen)
            return job, self._wait(job, stop)
        code = str(getattr(response, "error_code", "") or "")
        if used_up(response, attempts) or code == "QUOTA_EXHAUSTED":
            reason = NO_FREE_QUOTA if all(a.get("error_code") == "QUOTA_EXHAUSTED" for a in attempts) else CHAIN_USED_UP
            job = self._batch(job, i, status=BATCH_FAILED, reason=reason, error_code=code, **seen)
            return job, self._wait(job, reason)
        if getattr(response, "status", "ok") != "ok":
            reason = TIMED_OUT if code == "TIMEOUT" else "provider_error"
            return self._batch(job, i, status=BATCH_FAILED, reason=reason, error_code=code, **seen), None
        if getattr(response, "provider", provider) != provider:
            return self._batch(job, i, status=BATCH_FAILED, reason="provider_mismatch", **seen), None
        answers = {**(job.get("checkpoint") or {}).get("answers", {}), str(i): getattr(response, "text", "") or ""}
        batches = [*job["batches"]]
        batches[i] = {**batches[i], "status": ANSWERED, "asked_with": self._asked_with(job), **seen}
        # One row holds the answer, what it was asked with and its state, so no stop comes in between.
        checkpoint = {**job.get("checkpoint", {}), "answers": answers}
        job = self._save_answer({**job, "batches": batches, "checkpoint": checkpoint})
        if (stopped := self._stop_if_cancelled(job)) is not None:
            return job, stopped
        return self._write_batch(job, i, rows, skipped, self._hidden([r["id"] for r in rows])), None

    def _not_built(self, job: dict[str, Any], i: int, calls: int) -> dict[str, Any]:
        """Called while the read error is handled. The request did not leave."""
        _log.exception("organise: a request of job %s was not built", job["id"])
        return self._batch(job, i, status=BATCH_FAILED, reason=READ_FAILED, calls=calls)

    def _charge(self, job: dict[str, Any], tokens: int, *, calls: int = 1) -> None:
        grant = self._latest(self.grants_file)[job["grant_id"]]
        self._append(
            self.grants_file,
            {
                "patch": ROW_PATCH_VERSION,
                "id": grant["id"],
                "used_calls": int(grant["used_calls"]) + calls,
                "used_tokens_est": int(grant["used_tokens_est"]) + tokens,
                "at": _iso(),
            },
        )

__all__ = ["LibraryJobs", "estimate_tokens"]

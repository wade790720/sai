"""Runs a person starts under the standing Library grant (ADR-134 point 2): refine on the source page, organise on
the organise screen, a region's essence, and a handbook. None asks for a consent of its own. Each sends to the grant's provider
only, every request is counted against the grant's cap before it leaves, and after a request whose outcome is unknown
the run sends nothing more (ADR-085 point 6): only the person's retry sends it again.

The grant covers active sources only. A run over a source it does not cover answers standing_uncovered and sends
nothing, and the screen asks for this run's own consent instead. With the switch off, each of these keeps its own
consent for one run.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import uuid4

from sai.knowledge.auto_growth import (
    DONE,
    ESSENCE,
    FAILED,
    ORGANIZE,
    PENDING,
    REFINE,
    SENT,
    SKIPPED,
    SOURCE_GONE,
    UNCERTAIN,
    Stopped,
    _Guard,
    _over,
    route,
)
from sai.knowledge.library_reorg import ReorgError
from sai.knowledge.standing_grant import period_start
from sai.models.egress import host_moved
from sai.models.provider_chain import NOT_JSON

HANDBOOK = "handbook"
#: Reasons that stop the grant until the person acts in Settings; Settings and Today show 「自動整理已暫停」.
PAUSES = frozenset({"grant_expired", "token_budget", "cost_budget"})

_log = logging.getLogger(__name__)


class _Once(_Guard):
    """The grant's guard. It sends to the grant's provider only, and nothing more after a request whose outcome is
    unknown."""

    bound = True
    queued = False

    def active_answer_route(self, *, exclude: frozenset[str] = frozenset(), **kwargs: Any) -> Any:
        """None once the grant's provider was tried: its own refusal or empty answer is then the outcome."""
        return None if exclude else self._router.active_answer_route(exclude=exclude, **kwargs)

    def generate_request(self, request: Any, *, provider: str, **kwargs: Any) -> Any:
        if provider != self.grant["provider"]:
            self.stopped = "provider_changed"
            raise Stopped(self.stopped)
        if self.lost:
            raise Stopped("uncertain")
        return super().generate_request(request, provider=provider, **kwargs)


def is_paused(problem: dict[str, Any] | None) -> bool:
    from sai.knowledge.standing_grant import ASK

    return bool(problem and problem.get("reason") in PAUSES | ASK)


def state(auto: Any) -> dict[str, Any]:
    """{on, paused, problem, provider}: whether a person's run goes ahead under the grant without asking."""
    grant = auto.grant()
    if grant is None or grant.get("revoked_at"):
        return {"on": False, "paused": False, "problem": None, "provider": None}
    problem = auto.problem()
    return {"on": True, "paused": is_paused(problem), "problem": problem, "provider": grant["provider"]}


def _start(auto: Any, step: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """(grant, None) when the grant may send for this step now, else (None, the refusal)."""
    grant = auto.grant()
    if grant is None or grant.get("revoked_at"):
        return None, {"ok": False, "error": "standing_off"}
    problem = auto.problem(step)
    if problem:
        return None, {"ok": False, "error": "standing_stopped", **problem}
    return grant, None


def _uncovered(reason: str) -> dict[str, Any]:
    return {"ok": False, "error": "standing_uncovered", "reason": reason}


def _models(auto: Any, grant: dict[str, Any]) -> list[str]:
    live = route(auto.core.router, prefer_mock=auto.core.prefer_mock)[1]
    return list(live[REFINE] or grant["chains"][REFINE])


def refine_outcome(result: dict[str, Any], guard: Any) -> tuple[str, str | None]:
    """The queue state of one refine run, from its result and what its guard saw."""
    error = result.get("error")
    if result.get("mode") == "skipped":
        return DONE, "as_is"
    if result.get("status") == "SUCCEEDED":
        return DONE, None
    if error in ("no_text", "not_found"):
        return SKIPPED, "no_text" if error == "no_text" else "source_deleted"
    if error == "taken_away":
        return SKIPPED, "source_not_active"
    if error == "already_running":
        return PENDING, error
    if guard.lost:
        return UNCERTAIN, guard.lost
    if any(call.get("bad") or call.get("error") == NOT_JSON for call in result.get("calls") or []):
        return FAILED, "unusable_answer"
    if guard.stopped or guard.refused:
        return PENDING, guard.stopped or guard.refused
    return FAILED, "unusable_answer"


def refine(auto: Any, source_id: str, *, force: bool = False, override: bool = False) -> dict[str, Any]:
    """The source page's 整理成筆記 under the grant. The source's queue item takes the outcome, so the page and Settings
    show an uncertain send with its retry. A run the grant or the provider stopped before anything left writes no
    state and says why."""
    from sai.runtime import refine as refine_mod

    grant, refused = _start(auto, REFINE)
    if grant is None:
        return refused or {}
    gone = auto._source_check()(source_id)
    if gone:
        return _uncovered(gone)
    item = {"id": f"{REFINE}:{source_id}", "step": REFINE, "source_id": source_id, "origin": "person"}
    guard = _Once(auto, item, grant)
    provider, models = grant["provider"], _models(auto, grant)
    try:
        result = refine_mod.extract(
            auto.library,
            guard,
            source_id,
            provider=provider,
            models=models,
            force=force,
            override=override,
            window_chars=refine_mod._window_chars(auto.core.router, provider, models),
            extra_calls=0,
        )
        state_, reason = refine_outcome(result, guard)
    except Exception as exc:
        _log.exception("standing refine: %s", source_id)
        result = {"ok": False, "error": "failed"}
        state_, reason = (UNCERTAIN if guard.lost else FAILED), type(exc).__name__
    finally:
        guard.finish()
    with auto._locked():
        if state_ != PENDING:
            auto._set(item, state_, reason)
        elif reason != "already_running" and item["id"] in auto.queue().items:
            # The guard's send row marked the queued item sent; put it back so the queue refines it later.
            auto._back_in_line(item["id"])
    # Only a stop that holds for every item pauses the queue; this source's own state does not.
    if reason not in SOURCE_GONE and reason != "already_running":
        auto._pause(item, state_, reason, guard)
    if state_ == PENDING and reason != "already_running":
        return {"ok": False, "error": "standing_stopped", "reason": reason, "until": None}
    return result


def essence(core: Any, body: dict[str, Any]) -> dict[str, Any]:
    """A region's essence under the grant. It follows the Settings order, whose first usable provider is the grant's;
    the guard stops it before any other provider.

    The region has one queue item. It is on disk before a request leaves, so an essence whose outcome is unknown, a
    stop of Sai included, is in Settings until a later press is answered. Nothing sends it again but that press."""
    from sai.runtime import essence as essence_mod

    auto, library = core.auto_growth, core.library
    grant, refused = _start(auto, ESSENCE)
    if grant is None:
        return refused or {}
    raw, region_id = body.get("source_ids"), str(body.get("region_id") or "").strip()
    wanted = [str(i or "").strip() for i in raw if str(i or "").strip()] if isinstance(raw, list) else []
    if not wanted and region_id:
        wanted = essence_mod.region_members(library, region_id)
    wanted = library.one_per_document(wanted)
    check = auto._source_check()
    active = [sid for sid in wanted if check(sid) is None]
    if wanted and not active:
        return _uncovered("source_not_active")
    target = essence_mod.target_key(body) or uuid4().hex[:12]
    item = {"id": f"{ESSENCE}:{target}", "step": ESSENCE, "source_id": "", "origin": "person"}
    guard = _Once(auto, {**item, "source_ids": active}, grant)
    with auto._locked():
        if item["id"] not in auto.queue().items:
            auto._set(item, SKIPPED, "not_sent")
    try:
        result = essence_mod.respond(core, body, router=guard, only=set(active))
    finally:
        guard.finish()
        with auto._locked():
            if guard.lost:
                auto._set(item, UNCERTAIN, guard.lost, waiting=auto.queue().waiting(item["id"], guard))
            elif guard.answered:
                auto._set(item, DONE, waiting=auto.queue().waiting(item["id"], guard))
            else:
                # Another press may have written this item meanwhile. Only a refused send of this press is undone:
                # the item is still sent, and no other press waits for an answer (an open send).
                queue = auto.queue()
                now = queue.items[item["id"]]
                if now["state"] == SENT and not queue.open.get(item["id"]):
                    if now["before"] == UNCERTAIN:
                        auto._set(item, UNCERTAIN, now.get("reason"))
                    else:
                        auto._set(item, SKIPPED, guard.stopped or guard.refused or "not_sent")
    if guard.lost:
        return {**result, "ok": False, "error": "uncertain"}
    if not result.get("ok") and (guard.stopped or guard.refused):
        return {**result, "error": "standing_stopped", "reason": guard.stopped or guard.refused, "until": None}
    return result


def _outside(auto: Any, source_ids: list[str]) -> str | None:
    """Why the grant does not cover one of these sources, or None."""
    return next((reason for reason in map(auto._source_check(), source_ids) if reason), None)


def handbook_state(core: Any, source_ids: list[str]) -> tuple[dict[str, Any] | None, list[str]]:
    """(state(), the grant's models) when the grant covers a handbook of these sources, else (None, [])."""
    auto = core.auto_growth
    now = state(auto)
    if not now["on"] or _outside(auto, source_ids):
        return None, []
    return now, _models(auto, auto.grant())


def handbook(core: Any, source_ids: list[str]) -> tuple[Any, str, list[str], dict[str, Any] | None]:
    """(the router, its provider, its models, None) for one handbook under the grant, else a refusal in the last place.
    A handbook is one document from all its sources, so one source outside the grant refuses the whole run."""
    auto = core.auto_growth
    grant, refused = _start(auto, HANDBOOK)
    if grant is None:
        return None, "", [], refused
    gone = _outside(auto, source_ids)
    if gone:
        return None, "", [], _uncovered(gone)
    item = {"id": f"{HANDBOOK}:{uuid4().hex[:12]}", "step": HANDBOOK, "source_id": "", "origin": "person"}
    guard = _Once(auto, {**item, "source_ids": source_ids}, grant)
    return guard, str(grant["provider"]), _models(auto, grant), None


def end(guard: Any) -> None:
    """Closes a handbook's guard: the last answer is counted, and a request without one stays counted as uncertain."""
    if not isinstance(guard, _Once):
        return
    guard.finish()
    if guard.lost:
        with guard._auto._locked():
            guard._auto._set(guard._item, UNCERTAIN, guard.lost)


def organize_grant(core: Any, consent: dict[str, Any], **options: Any) -> dict[str, Any]:
    """A grant for one organise job, given by the standing grant instead of a consent for this run. The job's token
    limit is counted against the standing grant's cap when the job grant is written; that send row in auto_growth.jsonl,
    item organize-job:<job grant id> under the standing grant's id, records which grant gave it.

    shortcut: the job's whole token limit is counted, not what it used; settle with the job's use when a job reports
    tokens per call.
    """
    from sai.knowledge.library_reorg import PURPOSE as REORG

    auto, jobs = core.auto_growth, core.library_jobs
    grant, refused = _start(auto, ORGANIZE)
    if grant is None:
        raise ReorgError(str((refused or {}).get("error") or "standing_off"), 409)
    preview = jobs.preview()
    check = auto._source_check()
    gone = next((reason for reason in map(check, preview.get("source_ids") or []) if reason), None)
    if gone:
        raise ReorgError("standing_uncovered", 409)
    provider = preview.get("provider")
    if provider != grant["provider"] or host_moved(core.router, grant):
        raise ReorgError("provider_changed", 409)
    row: dict[str, Any] = jobs.grant(
        consent={
            "purpose": REORG,
            **{k: grant[k] for k in ("provider", "egress_host")},
            **{k: consent.get(k) for k in ("scope", "asked_times")},
        },
        **options,
    )
    with auto._locked():
        reason = _over(grant, auto.used_tokens(grant) + int(row["max_tokens"]))
        if reason is None:
            send = {"id": f"send_{uuid4().hex[:12]}", "item": f"organize-job:{row['id']}", "grant_id": grant["id"]}
            auto._write("send", {**send, "tokens": int(row["max_tokens"]), "period": period_start(grant)})
    if reason:
        jobs.revoke(row["id"])
        raise ReorgError(reason, 409)
    # The job grant stops with the standing grant: LibraryJobs.get_grant reads it as revoked then.
    with jobs._lock:
        linked: dict[str, Any] = jobs._append(jobs.grants_file, {**row, "standing_grant_id": grant["id"]})
    return linked

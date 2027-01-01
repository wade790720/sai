"""Library jobs, grants, retrieval, reorganize, proposals and auto-growth under /v1/library."""

from __future__ import annotations

from typing import Any

from sai.knowledge.job_rows import sources_of
from sai.knowledge.standing_grant import public as public_grant
from sai.runtime import retrieval_service
from sai.runtime.routes._handler import Handler


def _library_jobs_route(h: Handler, core: Any, method: str, path: str, data: dict[str, Any]) -> None:
    """LIBRARY-JOBS-001: only these Owner routes create or revoke a grant."""
    jobs = core.library_jobs
    parts = path.strip("/").split("/")
    kind, ident, action = parts[2], (parts[3] if len(parts) > 3 else ""), (parts[4] if len(parts) > 4 else "")
    if len(parts) > 5:
        h._json(404, {"ok": False, "error": "not_found"})
        return

    def public(*rows: dict[str, Any]) -> list[dict[str, Any]]:
        titles = core.library_reorg.titles({sid for job in rows for sid in sources_of(job)})
        return [
            {
                **{k: v for k, v in jobs.as_shown(job).items() if k != "checkpoint"},
                **jobs.retry_offer(job),
                "titles": {sid: titles[sid] for sid in sorted(sources_of(job)) if sid in titles},
            }
            for job in rows
        ]

    if kind == "retrieval":
        if method == "GET" and not ident:
            h._json(200, {"ok": True, **jobs.retrieval_preview()})
        elif (
            method == "POST"
            and ident == "retry"
            and not action
            and getattr(jobs.retrieval, "service", None) is not None
        ):
            if not jobs.retrieval.consented():
                h._json(409, {"ok": False, "error": "no_grant"})
                return
            jobs.retrieval.service.retry()
            retrieval_service.prepare(jobs.retrieval, core.workspace_id)
            h._json(202, {"ok": True})
        else:
            h._json(404, {"ok": False, "error": "not_found"})
        return
    if kind == "grants":
        if method == "POST" and not ident:

            def number(key: str, cast: Any) -> Any:
                value = data.get(key)
                return None if value is None else cast(value)

            try:
                options = {
                    k: v
                    for k, v in {
                        "max_calls": number("max_calls", int),
                        "max_tokens": number("max_tokens", int),
                        "ttl_hours": number("ttl_hours", float),
                        "max_cost_usd": number("max_cost_usd", float),
                        "price_per_mtok_usd": number("price_per_mtok_usd", float),
                    }.items()
                    if v is not None
                }
            except (TypeError, ValueError):
                h._json(400, {"ok": False, "error": "bad_number"})
                return
            consent = data.get("consent")
            if isinstance(consent, dict) and consent.get("standing") is True:
                from sai.runtime.standing_runs import organize_grant

                grant = organize_grant(core, consent, **options)
            else:
                grant = jobs.grant(consent=consent, **options)
            if grant["purpose"] == "library_retrieval":
                if getattr(jobs.retrieval, "service", None) is not None:
                    jobs.retrieval.service.retry()
                retrieval_service.prepare(jobs.retrieval, core.workspace_id)
            h._json(201, {"ok": True, "grant": public_grant(grant)})
        elif method == "POST" and ident and action == "revoke":
            grant = jobs.revoke(ident)
            if (
                grant["purpose"] == "library_retrieval"
                and getattr(jobs.retrieval, "service", None) is not None
                and not jobs.retrieval.consented()
            ):
                jobs.retrieval.service.cancel()
            h._json(200, {"ok": True, "grant": public_grant(grant)})
        elif method == "GET" and ident and not action:
            grant = jobs.get_grant(ident)
            h._json(
                200 if grant else 404,
                {"ok": True, "grant": public_grant(grant)} if grant else {"ok": False, "error": "not_found"},
            )
        else:
            h._json(404, {"ok": False, "error": "not_found"})
        return
    if method == "POST" and not ident:
        job = jobs.create(str(data.get("grant_id") or ""))
        jobs.wake()
        h._json(201, {"ok": True, "job": public(job)[0]})
    elif method == "GET" and not ident and not h._ui_request_allowed():
        h._json(403, {"ok": False, "error": "forbidden_origin"})
    elif method == "GET" and not ident:
        jobs.wake()
        h._json(200, {"ok": True, "jobs": public(*jobs.list())})
    elif method == "GET" and ident and not action:
        job = jobs.get(ident)
        if job is None:
            h._json(404, {"ok": False, "error": "not_found"})
        else:
            h._json(200, {"ok": True, "job": public(job)[0]})
    elif method == "POST" and ident and action == "cancel":
        h._json(200, {"ok": True, "job": public(jobs.cancel(ident))[0]})
    elif method == "POST" and ident and action == "retry":
        grant_id = data.get("grant_id")
        job = jobs.retry(ident, grant_id=str(grant_id) if grant_id else None, asked_times=data.get("asked_times"))
        jobs.wake()
        h._json(200, {"ok": True, "job": public(job)[0]})
    else:
        h._json(404, {"ok": False, "error": "not_found"})


def _library_reorg_route(h: Handler, core: Any, method: str, path: str, data: dict[str, Any]) -> None:
    """LIBRARY-REORG-001. Sai places 未歸屬 sources in existing regions; a new region waits for the Owner's group accept."""
    from sai.knowledge.library_reorg import ReorgError

    reorg = getattr(core, "library_reorg", None)
    if reorg is None:
        h._json(404, {"ok": False, "error": "not_found"})
        return
    try:
        reorg.router = getattr(core, "router", None)
        if method == "GET" and path == "/v1/library/reorganize/preview":
            preview = core.library_jobs.preview()
            h._json(200, {**preview, "resend_batches": core.library_jobs.resend_batches(preview["source_ids"])})
        elif path.startswith(("/v1/library/grants", "/v1/library/jobs", "/v1/library/retrieval")):
            _library_jobs_route(h, core, method, path, data)
        elif method == "GET" and path == "/v1/library/auto-growth":
            h._json(200, {"ok": True, **core.auto_growth.status(), "preview": core.auto_growth.preview()})
        elif method == "GET" and path == "/v1/library/auto-growth/state":
            from sai.runtime.standing_runs import state

            h._json(200, {"ok": True, **state(core.auto_growth)})
        elif method == "POST" and path == "/v1/library/auto-growth/retry":
            h._json(200, {"ok": True, "auto_growth": core.auto_growth.retry(str(data.get("source_id") or ""))})
        elif method == "POST" and path == "/v1/library/reorganize/ask-again":
            h._json(200, {"ok": True, **reorg.ask_again(str(data.get("source_id") or ""))})
        elif method == "GET" and path == "/v1/library/proposals":
            rows = reorg.pending()
            h._json(200, {"ok": True, "count": len(rows), "proposals": rows})
        elif method == "POST" and path == "/v1/library/proposals/groups/accept":
            h._json(200, {"ok": True, **reorg.accept_group(str(data.get("name") or ""))})
        else:
            h._json(404, {"ok": False, "error": "not_found"})
    except ReorgError as exc:
        h._json(exc.status, {"ok": False, "error": exc.code})

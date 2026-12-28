"""The retrieval grant (ADR-108), and its rules for Sai's server on this computer (ADR-134 point 6).

LibraryJobs holds the state; each function here takes it as `jobs`.

Text sent to a server on this computer stays on it, so its grant asks only before a download. Its grant follows an
engine change whose weights are already on disk, and it renews once a period, after its expiry too, with that period's
use back at 0. An engine whose weights must be downloaded waits for the person (problem `weights`). One consent covers
one download: the grant is marked (`weights_seen`) once the weights are on disk, and if they are deleted after that it
waits again. A host outside this computer keeps ADR-108.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from sai.knowledge.job_rows import _patch, _stat
from sai.knowledge.library_reorg import ReorgError
from sai.knowledge.standing_grant import PERIOD, RENEW_WITHIN
from sai.models.egress import host_stays_here

RETRIEVAL = "library_retrieval"
RETRIEVAL_MAX_TTL_HOURS = 24 * 30
RETRIEVAL_DEFAULT_TOKENS = 20_000_000
RETRIEVAL_GRANT_VERSION = 2


def loopback(jobs: Any, grant: dict[str, Any]) -> bool:
    """The grant and the current engine are Sai's server on this computer: only then does the runtime have a service."""
    embedder, service = getattr(jobs.retrieval, "embedder", None), getattr(jobs.retrieval, "service", None)
    return embedder is not None and service is not None and grant["egress_host"] == embedder.host == service.engine.host


def refresh(jobs: Any, grant: dict[str, Any] | None) -> dict[str, Any] | None:
    """The grant after the rows this point adds, written under the caller's grant lock."""
    from sai.knowledge import library_jobs as lj

    if grant is None or not loopback(jobs, grant):
        return grant
    embedder, now, added = jobs.retrieval.embedder, lj._now(), False
    engine = {"provider": embedder.name, "models": [embedder.embedding_model, embedder.rerank_model]}
    on_disk = {**grant, **engine, "weights_seen": True}
    if on_disk != grant and jobs.retrieval.service.has_weights():
        jobs._append(jobs.grants_file, _patch(grant, {**on_disk, "at": lj._iso(now)}))
        added = True
    # Renewed whatever the engine, so a grant whose engine still needs weights says weights, not grant_expired.
    expires = datetime.fromisoformat(grant["expires_at"])
    if expires - now <= RENEW_WITHIN:
        until = lj._iso(max(expires, now) + PERIOD)
        row = {"id": grant["id"], "type": "renewed", "purpose": RETRIEVAL, "workspace_id": grant["workspace_id"]}
        jobs._append(
            jobs.grants_file, {**row, "expires_at": until, "period_started_at": lj._iso(now), "at": lj._iso(now)}
        )
        write_use(jobs, {"v": 1, "grant_id": grant["id"], "used_calls": 0, "used_tokens_est": 0, "at": lj._iso(now)})
        added = True
    return jobs._latest(jobs.grants_file)[grant["id"]] if added else grant


def write_use(jobs: Any, row: dict[str, Any]) -> None:
    """Replace retrieval_use.json with this row; the grant file does not grow with use."""
    jobs.retrieval_use_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = jobs.retrieval_use_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(row), encoding="utf-8")
    os.replace(tmp, jobs.retrieval_use_file)
    jobs._retrieval_used = row


def preview(jobs: Any) -> dict[str, Any]:
    """What a retrieval grant would allow: which service gets the library's passages
    (for embedding) and each question with its candidate passages (for ranking)."""
    embedder = getattr(jobs.retrieval, "embedder", None)
    if embedder is None:
        raise ReorgError("not_available", 404)
    scope = jobs.retrieval.status(jobs.library.workspace_id)
    grant = current(jobs)
    service = getattr(jobs.retrieval, "service", None)
    setup = service.setup() if grant and service is not None else None
    problem = _problem(jobs, grant)
    if problem is None and setup and setup["state"] == "absent" and not may_install(jobs):
        problem = "download"
    return {
        "purpose": RETRIEVAL,
        "provider": embedder.name,
        "models": [embedder.embedding_model, embedder.rerank_model],
        "egress_host": embedder.host,
        "local": host_stays_here(embedder.name, embedder.host),
        "scope": {"passages": scope["passages"], "chars": scope["chars"]},
        "index": {"rows": scope["rows"], "pending": scope["pending"]},
        "grant": grant,
        "fallback": _fallback(jobs),
        "download": service.download if service is not None else None,
        "setup": setup,
        "problem": problem,
    }


def may_install(jobs: Any) -> bool:
    """The consent text of the current grant named what an install downloads now. Older grants have no `download`."""
    grant, service = current(jobs), getattr(jobs.retrieval, "service", None)
    return grant is not None and service is not None and grant.get("download") == service.download


def _fallback(jobs: Any) -> str | None:
    notice = getattr(jobs.retrieval, "fallback_notice", None)
    found = notice() if callable(notice) else None
    return found if isinstance(found, str) else None


def _problem(jobs: Any, grant: dict[str, Any] | None) -> str | None:
    if grant is None:
        row = jobs._retrieval_row
        problem: str | None = jobs.grant_problem(row, paid=True) if row is not None else None
        return problem
    problem = _usable(jobs, grant)
    if problem:
        return problem
    used = int(grant.get("used_tokens_est") or 0)
    if used >= int(grant["max_tokens"]):
        return "token_budget"
    if (
        grant.get("max_cost_usd") is not None
        and grant.get("price_per_mtok_usd")
        and used / 1_000_000 * float(grant["price_per_mtok_usd"]) >= float(grant["max_cost_usd"])
    ):
        return "cost_budget"
    return None


def _usable(jobs: Any, grant: dict[str, Any]) -> str | None:
    problem: str | None = jobs.grant_problem(grant, paid=True)
    if problem:
        return problem
    embedder = getattr(jobs.retrieval, "embedder", None)
    if (
        embedder is None
        or embedder.name != grant["provider"]
        or embedder.host != grant["egress_host"]
        or [embedder.embedding_model, embedder.rerank_model] != grant["models"]
    ):
        return "weights" if loopback(jobs, grant) else "engine_changed"
    if grant.get("weights_seen") and loopback(jobs, grant) and not jobs.retrieval.service.has_weights():
        return "weights"
    return None


def current(jobs: Any) -> dict[str, Any] | None:
    with jobs._lock:
        seen = _stat(jobs.grants_file)
        if seen != jobs._retrieval_seen:
            mine = [
                g
                for g in jobs._latest(jobs.grants_file).values()
                if jobs._mine(g) and g.get("purpose") == RETRIEVAL and not g.get("revoked_at")
            ]
            jobs._retrieval_row = max(mine, key=lambda g: g["authorization"]["at"], default=None)
            jobs._retrieval_seen = seen
        jobs._retrieval_row = refresh(jobs, jobs._retrieval_row)
        grant = jobs._retrieval_row
        if grant is None or jobs.grant_problem(grant, paid=True):
            return None
        used = jobs._retrieval_used
        if used is None or used.get("grant_id") != grant["id"]:
            try:
                used = json.loads(jobs.retrieval_use_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                used = None
            if not (isinstance(used, dict) and used.get("v") == 1 and used.get("grant_id") == grant["id"]):
                used = {
                    "v": 1,
                    "grant_id": grant["id"],
                    "used_calls": int(grant.get("used_calls") or 0),
                    "used_tokens_est": int(grant.get("used_tokens_est") or 0),
                }
            jobs._retrieval_used = used
        return {**grant, "used_calls": used["used_calls"], "used_tokens_est": used["used_tokens_est"]}


def give(
    jobs: Any,
    consent: dict[str, Any],
    *,
    max_tokens: int | None,
    ttl_hours: float | None,
    max_cost_usd: float | None,
    price_per_mtok_usd: float | None,
) -> dict[str, Any]:
    from sai.knowledge import library_jobs as lj

    jobs._check_budgets(max_tokens, ttl_hours, max_cost_usd, price_per_mtok_usd)
    shown = preview(jobs)
    same_engine = all(consent.get(k) == shown[k] for k in ("provider", "models", "egress_host"))
    if not same_engine or consent.get("download") not in (None, shown["download"]):
        raise ReorgError("consent_mismatch", 409)
    if max_cost_usd is not None and not price_per_mtok_usd:
        raise ReorgError("price_required")
    hours = min(max(float(ttl_hours or RETRIEVAL_MAX_TTL_HOURS), 0.01), RETRIEVAL_MAX_TTL_HOURS)
    row = {
        "id": f"grant_{uuid4().hex[:12]}",
        "v": RETRIEVAL_GRANT_VERSION,
        "purpose": RETRIEVAL,
        "workspace_id": jobs.library.workspace_id,
        "provider": shown["provider"],
        "models": shown["models"],
        "egress_host": shown["egress_host"],
        "download": consent.get("download"),
        "max_tokens": max(int(max_tokens or RETRIEVAL_DEFAULT_TOKENS), 1),
        "max_cost_usd": max_cost_usd,
        "price_per_mtok_usd": price_per_mtok_usd,
        "expires_at": lj._iso(lj._now() + timedelta(hours=hours)),
        "revoked_at": None,
        "authorization": {
            "actor": "owner",
            "via": "POST /v1/library/grants",
            "at": lj._iso(),
            "preview": shown["scope"],
        },
        "at": lj._iso(),
    }
    with jobs._lock:
        for old in jobs._latest(jobs.grants_file).values():
            if jobs._mine(old) and old.get("purpose") == RETRIEVAL and not old.get("revoked_at"):
                jobs._append(jobs.grants_file, {**old, "revoked_at": lj._iso(), "at": lj._iso()})
        jobs._append(jobs.grants_file, row)
    return row


def permit(jobs: Any, tokens: int) -> str | None:
    """None when retrieval may send `tokens` (an estimate: one per character) now, else why not.
    The use is written before the request, like every other grant: to retrieval_use.json,
    which is replaced each time, so the grant file does not grow with use. With 0 tokens it
    is a check only: nothing is sent, so nothing is written."""
    from sai.knowledge import library_jobs as lj

    with jobs._lock:
        grant = current(jobs)
        if grant is None:
            return "no_grant"
        problem = _usable(jobs, grant)
        if problem or not tokens:
            return problem
        used = int(grant.get("used_tokens_est") or 0) + int(tokens)
        if used > int(grant["max_tokens"]):
            return "token_budget"
        if (
            grant.get("max_cost_usd") is not None
            and grant.get("price_per_mtok_usd")
            and used / 1_000_000 * float(grant["price_per_mtok_usd"]) > float(grant["max_cost_usd"])
        ):
            return "cost_budget"
        row = {"v": 1, "grant_id": grant["id"], "used_calls": int(grant["used_calls"]) + 1}
        write_use(jobs, {**row, "used_tokens_est": used, "at": lj._iso()})
        return None

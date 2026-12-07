"""LIBRARY-JOBS-001 (WS-B). Durable Library jobs that run under an Owner grant.

Two append-only files sit next to shelves.jsonl; the latest row per id wins:

- grants.jsonl: what one job may send, to whom, and for how long.
- jobs.jsonl: each job's state, phases, checkpoints and provider call.

Rules that make a job safe to leave running:

- A grant names purpose, Workspace, the exact source versions, the scope hash,
  provider, model, egress host, call and token budget, an optional money
  budget, expiry (at most 24 hours) and the Owner record. Only an Owner route
  creates one. Document text, a model reply or an API key never does.
- Every budget and grant check runs before the provider call. The grant's use
  is written before the request is sent.
- A request that was sent and has no recorded answer is ambiguous after a
  restart. It is never sent again automatically; only an Owner retry does that,
  and a retry uses another call from the grant.
- A revoked or expired grant stops the job before any later provider call.
- Cancel is checked before each phase and before the call; an answer that
  arrives after a cancel is thrown away.

An organise job (library_reorg, version 2) is a run of batches. Each batch is a
few sources, one model call plus at most RETRIES_PER_BATCH billable retries,
and a result: suggestions for its sources, or a recorded reason. The grant
covers the whole run: batches x (1 + RETRIES_PER_BATCH) calls, as the consent
screen says. A batch that fails leaves the others' suggestions in place.

A run of more than one batch with a free region slot starts with one naming
call over all its sources (`naming` on the job row). The grant counts it. Its
names are stored, and the batches choose only from them. A naming call that
fails or has no recorded answer is never sent again in that job: the batches
then name regions themselves, and `naming.reason` says why.
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import urlparse
from uuid import uuid4

from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.knowledge import activate_growth
from sai.knowledge.library_reorg import (
    NAMING_PURPOSE, PIPELINE_VERSION, PURPOSE, RETRIES_PER_BATCH, ReorgError, consented_models, parse,
)
from sai.models.provider_chain import CHAIN_USED_UP, NOT_JSON, order_models_for_library_walk, used_up, walk, walk_json

PENDING, RUNNING, WAITING_APPROVAL = "PENDING", "RUNNING", "WAITING_APPROVAL"
SUCCEEDED, PARTIAL, FAILED, CANCELLED = "SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED"
TERMINAL = frozenset({SUCCEEDED, FAILED, CANCELLED})
NOT_SENT, SENT, ANSWERED, AMBIGUOUS = "not_sent", "sent", "answered", "ambiguous"
BATCH_PENDING, BATCH_DONE, BATCH_FAILED = "pending", "done", "failed"
#: Version of an organise job row. A row without `v` (one provider call, before SAI-408) still loads; it is
#: never run or retried again (outdated_job): the Owner starts a new run.
REORG_JOB_VERSION = 2
TIMED_OUT, NO_FREE_QUOTA = "timed_out", "no_free_quota"

DOMAIN_REPORT = "domain_report"

RETRIEVAL = "library_retrieval"
RETRIEVAL_MAX_TTL_HOURS = 24 * 30
RETRIEVAL_DEFAULT_TOKENS = 20_000_000
RETRIEVAL_GRANT_VERSION = 2

MAX_TTL_HOURS = 24
LOCAL_RETRIES = 3
PROMPT_SLACK = 2_000


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(when: Optional[datetime] = None) -> str:
    return (when or _now()).isoformat()


def egress_host(router: Any, provider: str) -> str:
    """The host a provider's requests go to. A local provider sends nothing out."""
    if provider == "mock":
        return "local"
    p = (getattr(router, "providers", None) or {}).get(provider)
    base = getattr(p, "base_url", None)
    if not base and provider == "anthropic":
        from sai.models.providers.anthropic import ANTHROPIC_API_URL

        base = ANTHROPIC_API_URL
    return (urlparse(str(base)).hostname or "unknown") if base else "unknown"


def estimate_tokens(request: Any) -> int:
    """An upper bound: one token per character in, plus the whole answer allowance."""
    return len(request.system or "") + len(request.prompt or "") + int(request.max_tokens or 0)


def grant_models(grant: dict[str, Any]) -> list[str]:
    """ADR-087: the models a grant covers. A grant written before ADR-087 names one model and keeps it."""
    if "chain" in grant:
        return list(grant.get("chain") or [])
    return [grant["model"]] if grant.get("model") else []


class LibraryJobs:
    """Grants and jobs of one Workspace's library."""

    def __init__(self, reorg: Any) -> None:
        self.reorg = reorg
        self.library = reorg.library
        base = self.library.file.parent
        self.grants_file = base / "grants.jsonl"
        self.jobs_file = base / "jobs.jsonl"
        self._lock = threading.RLock()
        self._thread: Optional[threading.Thread] = None
        self._wake = threading.Event()
        self.domain_reports: Any = None
        self.retrieval: Any = None
        self.on_finish: Any = None
        self.retrieval_use_file = base / "retrieval_use.json"
        self._retrieval_seen: Any = ()
        self._retrieval_row: Optional[dict[str, Any]] = None
        self._retrieval_used: Optional[dict[str, Any]] = None

    @staticmethod
    def _latest(path: Any) -> dict[str, dict[str, Any]]:
        rows, _stats = read_jsonl_safe(path)
        latest: dict[str, dict[str, Any]] = {}
        for row in rows:
            if isinstance(row, dict) and row.get("id"):
                latest[str(row["id"])] = row
        return latest

    def _append(self, path: Any, row: dict[str, Any]) -> dict[str, Any]:
        path.parent.mkdir(parents=True, exist_ok=True)
        append_jsonl_line(path, json.dumps(row, ensure_ascii=False))
        return row

    def _mine(self, row: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
        return row if row and row.get("workspace_id") == self.library.workspace_id else None

    @staticmethod
    def _check_budgets(*budgets: Any) -> None:
        for budget in budgets:
            # A NaN cap or a negative price would pass every later comparison.
            if budget is not None and (isinstance(budget, bool) or not isinstance(budget, (int, float))
                                       or not math.isfinite(budget) or budget <= 0):
                raise ReorgError("budget_invalid")

    def grant(self, *, consent: Any, max_calls: Optional[int] = None, max_tokens: Optional[int] = None,
              ttl_hours: Optional[float] = None, max_cost_usd: Optional[float] = None,
              price_per_mtok_usd: Optional[float] = None) -> dict[str, Any]:
        """An Owner grant for one reorganize job, from the preview the Owner saw.

        Called only from the Owner route. It never widens: one purpose, one
        source set, one provider and its listed model chain (ADR-087), at most 24 hours.

        LIB-ACTIVATE-GROWTH-GRANT-001: a consent for purpose library_activate_growth takes
        its own path (_grant_activate_growth): its scope is staging run ids + content hashes.
        """
        if isinstance(consent, dict) and consent.get("purpose") == RETRIEVAL:
            return self._grant_retrieval(consent, max_tokens=max_tokens, ttl_hours=ttl_hours,
                                         max_cost_usd=max_cost_usd, price_per_mtok_usd=price_per_mtok_usd)
        if isinstance(consent, dict) and consent.get("purpose") == DOMAIN_REPORT:
            return self._grant_domain_report(consent, max_cost_usd=max_cost_usd,
                                             price_per_mtok_usd=price_per_mtok_usd, ttl_hours=ttl_hours)
        if isinstance(consent, dict) and consent.get("purpose") == activate_growth.PURPOSE:
            return self._grant_activate_growth(consent, max_calls=max_calls, max_tokens=max_tokens,
                                               ttl_hours=ttl_hours, max_cost_usd=max_cost_usd,
                                               price_per_mtok_usd=price_per_mtok_usd)
        if not isinstance(consent, dict) or consent.get("purpose") != PURPOSE:
            raise ReorgError("consent_required")
        self._check_budgets(max_calls, max_tokens, ttl_hours, max_cost_usd, price_per_mtok_usd)
        preview = self.reorg.preview()
        if not preview.get("provider"):
            raise ReorgError("no_model")
        if not preview["source_ids"]:
            raise ReorgError("nothing_to_organize")
        if consent.get("provider") != preview["provider"] or consent.get("scope") != preview["scope"]:
            raise ReorgError("consent_mismatch", 409)
        # ADR-087: the grant covers this provider, any model in the chain the preview listed.
        # A consent that names only one model keeps that meaning.
        models = consented_models(consent, preview.get("model"), preview.get("chain") or [])
        if models is None:
            raise ReorgError("consent_mismatch", 409)
        if max_cost_usd is not None and not price_per_mtok_usd:
            raise ReorgError("price_required")
        router = self.reorg.router
        hours = min(max(float(ttl_hours or MAX_TTL_HOURS), 0.01), MAX_TTL_HOURS)
        sources = []
        for sid in preview["source_ids"]:
            page = self.library.page(sid) or {}
            sources.append({"id": sid, "content_hash": page.get("content_hash")})
        plan_calls = int(preview["max_calls"])
        if max_tokens is None:
            titles = self.reorg.run_titles(preview["source_ids"])
            per_call = max(estimate_tokens(self.reorg.build_request(self.reorg.catalogue(ids), titles))
                           for ids in self.reorg.batches(preview["source_ids"])) + PROMPT_SLACK
            max_tokens = (plan_calls - preview["naming_calls"]) * per_call
            if preview["naming_calls"]:
                max_tokens += PROMPT_SLACK + estimate_tokens(
                    self.reorg.naming_request(self.reorg.catalogue(preview["source_ids"])))
        row = {
            "id": f"grant_{uuid4().hex[:12]}",
            "purpose": PURPOSE,
            "workspace_id": self.library.workspace_id,
            "sources": sources,
            "scope": preview["scope"],
            "provider": preview["provider"],
            "model": models[0] if len(models) == 1 else None,
            "chain": models,
            "egress_host": egress_host(router, preview["provider"]),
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
        }
        with self._lock:
            return self._append(self.grants_file, row)

    def _grant_activate_growth(self, consent: dict[str, Any], *, max_calls: Optional[int],
                               max_tokens: Optional[int], ttl_hours: Optional[float], max_cost_usd: Optional[float],
                               price_per_mtok_usd: Optional[float]) -> dict[str, Any]:
        """LIB-ACTIVATE-GROWTH-GRANT-001: a grant to read these staged sources once each and grow Knowledge.

        The consent names provider, scope and the exact sources ([{id: run_id, content_hash}]) from
        POST /v1/library/activate-growth/preview. Every part is checked against what
        staging holds and what the router would use now, so a stale or forged consent is
        consent_mismatch. The budget is the same shape as a reorg grant: calls (one per source),
        a token cap for the whole grant (count x TOKENS_PER_SOURCE when none is given; the Owner may
        pass a lower or higher one), an optional money cap that needs the Owner's price per million
        tokens, and the 24 hour expiry.
        """
        self._check_budgets(max_calls, max_tokens, ttl_hours, max_cost_usd, price_per_mtok_usd)
        listed = consent.get("sources")
        if not isinstance(listed, list) or not all(
                isinstance(s, dict) and isinstance(s.get("id"), str) and s.get("content_hash") for s in listed):
            raise ReorgError("consent_mismatch", 409)
        if not listed:
            raise ReorgError("nothing_to_grow")
        ids = [s["id"] for s in listed]
        if len(set(ids)) != len(ids):
            raise ReorgError("consent_mismatch", 409)
        staged = activate_growth.staged_sources(ids, staging_root=self.library.staging_root)
        if any(not self.library._staging_visible(s["id"]) for s in staged):
            raise ReorgError("staging_run_not_found")
        if sorted(({"id": s["id"], "content_hash": str(s["content_hash"])} for s in listed),
                  key=lambda s: s["id"]) != staged:
            raise ReorgError("consent_mismatch", 409)
        router = self.reorg.router
        preview = activate_growth.preview(router=router, sources=staged)
        if not preview["provider"]:
            raise ReorgError("no_model")
        if consent.get("provider") != preview["provider"] or consent.get("scope") != preview["scope"]:
            raise ReorgError("consent_mismatch", 409)
        models = consented_models(consent, preview.get("model"), preview["chain"])
        if models is None:
            raise ReorgError("consent_mismatch", 409)
        if not models:
            raise ReorgError("no_model")
        if max_cost_usd is not None and not price_per_mtok_usd:
            raise ReorgError("price_required")
        hours = min(max(float(ttl_hours or MAX_TTL_HOURS), 0.01), MAX_TTL_HOURS)
        count = len(staged)
        if max_tokens is None:
            max_tokens = count * activate_growth.TOKENS_PER_SOURCE
        row = {
            "id": f"grant_{uuid4().hex[:12]}",
            "purpose": activate_growth.PURPOSE,
            "workspace_id": self.library.workspace_id,
            "sources": staged,
            "scope": preview["scope"],
            "provider": preview["provider"],
            "model": models[0] if len(models) == 1 else None,
            "chain": models,
            "egress_host": egress_host(router, preview["provider"]),
            "max_calls": min(max(int(max_calls or count), 1), count),
            "max_tokens": max(int(max_tokens), 1),
            "max_cost_usd": max_cost_usd,
            "price_per_mtok_usd": price_per_mtok_usd,
            "expires_at": _iso(_now() + timedelta(hours=hours)),
            "revoked_at": None,
            "used_calls": 0,
            "used_tokens_est": 0,
            "used_runs": [],
            "authorization": {"actor": "owner", "via": "POST /v1/library/grants", "at": _iso(),
                              "preview": {"count": count, "run_ids": [s["id"] for s in staged]}},
            "at": _iso(),
        }
        with self._lock:
            return self._append(self.grants_file, row)

    def _grant_domain_report(self, consent: dict[str, Any], *, max_cost_usd: Optional[float],
                             price_per_mtok_usd: Optional[float], ttl_hours: Optional[float]) -> dict[str, Any]:
        if self.domain_reports is None:
            raise ReorgError("not_available", 404)
        self._check_budgets(ttl_hours, max_cost_usd, price_per_mtok_usd)
        fields = self.domain_reports.grant_fields(consent, max_cost_usd=max_cost_usd,
                                                  price_per_mtok_usd=price_per_mtok_usd)
        hours = min(max(float(ttl_hours or MAX_TTL_HOURS), 0.01), MAX_TTL_HOURS)
        row = {
            "id": f"grant_{uuid4().hex[:12]}", "purpose": DOMAIN_REPORT, "workspace_id": self.library.workspace_id,
            **fields,
            "expires_at": _iso(_now() + timedelta(hours=hours)), "revoked_at": None,
            "used_calls": 0, "used_tokens_est": 0,
            "authorization": {"actor": "owner", "via": "POST /v1/library/grants", "at": _iso(),
                              "preview": {"domain_id": fields["domain_id"], "question": fields["question"],
                                          "providers": [p["provider"] for p in fields["providers"]]}},
            "at": _iso(),
        }
        with self._lock:
            return self._append(self.grants_file, row)

    def retrieval_preview(self) -> dict[str, Any]:
        """What a retrieval grant would allow: which service gets the library's passages
        (for embedding) and each question with its candidate passages (for ranking)."""
        embedder = getattr(self.retrieval, "embedder", None)
        if embedder is None:
            raise ReorgError("not_available", 404)
        scope = self.retrieval.status(self.library.workspace_id)
        grant = self._retrieval_grant()
        return {"purpose": RETRIEVAL, "provider": embedder.name,
                "models": [embedder.embedding_model, embedder.rerank_model], "egress_host": embedder.host,
                "scope": {"passages": scope["passages"], "chars": scope["chars"]},
                "index": {"rows": scope["rows"], "pending": scope["pending"]},
                "grant": grant, "fallback": self._retrieval_fallback(),
                "problem": self._retrieval_problem(grant)}

    def _retrieval_fallback(self) -> Optional[str]:
        notice = getattr(self.retrieval, "fallback_notice", None)
        found = notice() if callable(notice) else None
        return found if isinstance(found, str) else None

    def _retrieval_problem(self, grant: Optional[dict[str, Any]]) -> Optional[str]:
        if grant is None:
            row = self._retrieval_row
            return self.grant_problem(row, paid=True) if row is not None else None
        problem = self._retrieval_usable(grant)
        if problem:
            return problem
        used = int(grant.get("used_tokens_est") or 0)
        if used >= int(grant["max_tokens"]):
            return "token_budget"
        if grant.get("max_cost_usd") is not None and grant.get("price_per_mtok_usd")                 and used / 1_000_000 * float(grant["price_per_mtok_usd"]) >= float(grant["max_cost_usd"]):
            return "cost_budget"
        return None

    def _retrieval_usable(self, grant: dict[str, Any]) -> Optional[str]:
        problem = self.grant_problem(grant, paid=True)
        if problem:
            return problem
        embedder = getattr(self.retrieval, "embedder", None)
        if (embedder is None or embedder.name != grant["provider"] or embedder.host != grant["egress_host"]
                or [embedder.embedding_model, embedder.rerank_model] != grant["models"]):
            return "engine_changed"
        return None

    def _retrieval_grant(self) -> Optional[dict[str, Any]]:
        try:
            stat = self.grants_file.stat()
            seen: Any = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            seen = None
        if seen != self._retrieval_seen:
            mine = [g for g in self._latest(self.grants_file).values()
                    if self._mine(g) and g.get("purpose") == RETRIEVAL and not g.get("revoked_at")]
            self._retrieval_row = max(mine, key=lambda g: g["authorization"]["at"], default=None)
            self._retrieval_seen = seen
        grant = self._retrieval_row
        if grant is None or self.grant_problem(grant, paid=True):
            return None
        used = self._retrieval_used
        if used is None or used.get("grant_id") != grant["id"]:
            try:
                used = json.loads(self.retrieval_use_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                used = None
            if not (isinstance(used, dict) and used.get("v") == 1 and used.get("grant_id") == grant["id"]):
                used = {"v": 1, "grant_id": grant["id"], "used_calls": int(grant.get("used_calls") or 0),
                        "used_tokens_est": int(grant.get("used_tokens_est") or 0)}
            self._retrieval_used = used
        return {**grant, "used_calls": used["used_calls"], "used_tokens_est": used["used_tokens_est"]}

    def _grant_retrieval(self, consent: dict[str, Any], *, max_tokens: Optional[int], ttl_hours: Optional[float],
                         max_cost_usd: Optional[float], price_per_mtok_usd: Optional[float]) -> dict[str, Any]:
        self._check_budgets(max_tokens, ttl_hours, max_cost_usd, price_per_mtok_usd)
        preview = self.retrieval_preview()
        if any(consent.get(k) != preview[k] for k in ("provider", "models", "egress_host")):
            raise ReorgError("consent_mismatch", 409)
        if max_cost_usd is not None and not price_per_mtok_usd:
            raise ReorgError("price_required")
        hours = min(max(float(ttl_hours or RETRIEVAL_MAX_TTL_HOURS), 0.01), RETRIEVAL_MAX_TTL_HOURS)
        row = {
            "id": f"grant_{uuid4().hex[:12]}", "v": RETRIEVAL_GRANT_VERSION, "purpose": RETRIEVAL,
            "workspace_id": self.library.workspace_id,
            "provider": preview["provider"], "models": preview["models"], "egress_host": preview["egress_host"],
            "max_tokens": max(int(max_tokens or RETRIEVAL_DEFAULT_TOKENS), 1),
            "max_cost_usd": max_cost_usd, "price_per_mtok_usd": price_per_mtok_usd,
            "expires_at": _iso(_now() + timedelta(hours=hours)), "revoked_at": None,
            "authorization": {"actor": "owner", "via": "POST /v1/library/grants", "at": _iso(),
                              "preview": preview["scope"]},
            "at": _iso(),
        }
        with self._lock:
            for old in self._latest(self.grants_file).values():
                if self._mine(old) and old.get("purpose") == RETRIEVAL and not old.get("revoked_at"):
                    self._append(self.grants_file, {**old, "revoked_at": _iso(), "at": _iso()})
            return self._append(self.grants_file, row)

    def retrieval_permit(self, tokens: int) -> Optional[str]:
        """None when retrieval may send `tokens` (an estimate: one per character) now, else why not.
        The use is written before the request, like every other grant: to retrieval_use.json,
        which is replaced each time, so the grant file does not grow with use. With 0 tokens it
        is a check only: nothing is sent, so nothing is written."""
        with self._lock:
            grant = self._retrieval_grant()
            if grant is None:
                return "no_grant"
            problem = self._retrieval_usable(grant)
            if problem or not tokens:
                return problem
            used = int(grant.get("used_tokens_est") or 0) + int(tokens)
            if used > int(grant["max_tokens"]):
                return "token_budget"
            if grant.get("max_cost_usd") is not None and grant.get("price_per_mtok_usd"):
                if used / 1_000_000 * float(grant["price_per_mtok_usd"]) > float(grant["max_cost_usd"]):
                    return "cost_budget"
            row = {"v": 1, "grant_id": grant["id"], "used_calls": int(grant["used_calls"]) + 1,
                   "used_tokens_est": used, "at": _iso()}
            self.retrieval_use_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.retrieval_use_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(row), encoding="utf-8")
            os.replace(tmp, self.retrieval_use_file)
            self._retrieval_used = row
            return None

    def activate_growth_grant(self, grant_id: Optional[str], run_id: str, *,
                              charge: bool = False) -> tuple[Optional[dict[str, Any]], Optional[str]]:
        """(grant, None) when this grant may pay for growth from this staged run, else (None, reason).

        Reasons: grant_not_found, grant_wrong_purpose, grant_revoked, grant_expired,
        grant_not_covering_run, sources_changed (staging no longer holds the covered content_hash),
        calls_used_up, engine_changed (the provider is not eligible now, its egress host moved,
        or the grant is for the plan default model and a named model is set now),
        token_budget / cost_budget (this run's estimated tokens would pass the grant's cap, AUDIT-005),
        source_deleted (the Owner deleted the run's source).
        charge=True writes the use (one call and its token estimate for this run, once) before the
        model is asked; a refused charge writes nothing.
        """
        with self._lock:
            grant = self.get_grant(str(grant_id or ""))
            if grant is None:
                return None, "grant_not_found"
            if grant.get("purpose") != activate_growth.PURPOSE:
                return None, "grant_wrong_purpose"
            problem = self.grant_problem(grant, paid=True)
            if problem:
                return None, problem
            covered = next((s for s in grant.get("sources") or [] if s.get("id") == run_id), None)
            if covered is None:
                return None, "grant_not_covering_run"
            if f"source.ingest.{run_id}" in self.library.withdrawn_ids(self.library.workspace_id):
                return None, "source_deleted"
            try:
                held = activate_growth.staged_sources([run_id], staging_root=self.library.staging_root)[0]
            except ReorgError:
                return None, "sources_changed"
            if held["content_hash"] != covered.get("content_hash"):
                return None, "sources_changed"
            router = self.reorg.router
            provider = grant["provider"]
            if router is not None and hasattr(router, "eligible_providers") and \
                    provider not in (router.eligible_providers(task_type=activate_growth.PURPOSE) or []):
                return None, "engine_changed"
            if router is not None and egress_host(router, provider) != grant["egress_host"]:
                return None, "engine_changed"
            if activate_growth.PLAN_DEFAULT in (grant.get("chain") or []) and \
                    not activate_growth.on_plan_default(router, provider):
                return None, "engine_changed"
            used = list(grant.get("used_runs") or [])
            if charge and run_id not in used:
                if len(used) >= int(grant.get("max_calls") or 0):
                    return None, "calls_used_up"
                slice_ = int(grant.get("max_tokens") or 0) // max(int(grant.get("max_calls") or 1), 1)
                tokens = activate_growth.estimate_run_tokens(run_id, staging_root=self.library.staging_root,
                                                             fallback=slice_)
                used_tokens = int(grant.get("used_tokens_est") or 0)
                if grant.get("max_tokens") is not None and tokens > int(grant["max_tokens"]) - used_tokens:
                    return None, "token_budget"
                if grant.get("max_cost_usd") is not None and grant.get("price_per_mtok_usd"):
                    cost = (used_tokens + tokens) / 1_000_000 * float(grant["price_per_mtok_usd"])
                    if cost > float(grant["max_cost_usd"]):
                        return None, "cost_budget"
                used.append(run_id)
                grant = self._append(self.grants_file, {**grant, "used_runs": used, "used_calls": len(used),
                                                        "used_tokens_est": used_tokens + tokens,
                                                        "at": _iso()})
            return grant, None

    def get_grant(self, grant_id: str) -> Optional[dict[str, Any]]:
        return self._mine(self._latest(self.grants_file).get(grant_id))

    def revoke(self, grant_id: str) -> dict[str, Any]:
        with self._lock:
            grant = self.get_grant(grant_id)
            if grant is None:
                raise ReorgError("not_found", 404)
            if grant.get("revoked_at"):
                return grant
            return self._append(self.grants_file, {**grant, "revoked_at": _iso(), "at": _iso()})

    @staticmethod
    def grant_problem(grant: Optional[dict[str, Any]], *, now: Optional[datetime] = None,
                      paid: bool = False) -> Optional[str]:
        """Why this grant cannot pay for another call now, or None.

        paid: the next model of a request this grant already paid for (ADR-087). Only
        revocation and expiry stop it; its call and tokens were counted once.
        """
        if grant is None:
            return "grant_missing"
        if grant.get("revoked_at"):
            return "grant_revoked"
        if datetime.fromisoformat(grant["expires_at"]) <= (now or _now()):
            return "grant_expired"
        if not paid and int(grant.get("used_calls") or 0) >= int(grant.get("max_calls") or 0):
            return "calls_used_up"
        return None

    def create(self, grant_id: str) -> dict[str, Any]:
        grant = self.get_grant(grant_id)
        if grant is None:
            raise ReorgError("not_found", 404)
        if grant.get("purpose") == DOMAIN_REPORT:
            return self._create_domain_report(grant)
        if grant.get("purpose", PURPOSE) != PURPOSE:
            raise ReorgError("grant_wrong_purpose", 409)
        problem = self.grant_problem(grant)
        if problem:
            raise ReorgError(problem, 409)
        plan = grant.get("plan") or {}
        if not plan:
            raise ReorgError("outdated_grant", 409)
        with self._lock:
            held, holders = {}, []
            wanted = {s["id"] for s in grant["sources"]}
            for job in self.list(limit=10_000):
                if (job.get("kind") != PURPOSE or job.get("v") != REORG_JOB_VERSION
                        or job["state"] in (SUCCEEDED, CANCELLED)):
                    continue
                if job["state"] in (PENDING, RUNNING):
                    mine = {s["id"] for s in job["inputs"]["sources"]}
                else:
                    mine = {sid for b in job["batches"] if b["status"] != BATCH_DONE
                            for sid in b["source_ids"]}
                if mine & wanted:
                    holders.append(job)
                held.update({sid: job["id"] for sid in mine & wanted if sid not in held})
            sources = [s for s in grant["sources"] if s["id"] not in held]
            if not sources:
                moving = [j for j in holders if j["state"] in (PENDING, RUNNING)]
                if moving:
                    return moving[0]
                for job in holders:
                    rest = {sid for b in job["batches"] if b["status"] != BATCH_DONE
                            for sid in b["source_ids"]}
                    if rest & wanted:
                        fresh = {s["id"]: s for s in grant["sources"]}
                        kept = [fresh.get(s["id"], s) for s in job["inputs"]["sources"]
                                if s["id"] in fresh or s["id"] not in rest]
                        have = {s["id"] for s in kept}
                        kept += [fresh[sid] for sid in sorted(rest & wanted) if sid not in have]
                        return self._resume({**job, "grant_id": grant_id, "provider": grant["provider"],
                                             "inputs": {**job["inputs"], "sources": kept}})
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

    def _create_domain_report(self, grant: dict[str, Any]) -> dict[str, Any]:
        problem = self.grant_problem(grant)
        if problem:
            raise ReorgError(problem, 409)
        with self._lock:
            for job in self.list(limit=10_000):
                if job.get("grant_id") == grant["id"] or (
                        job.get("kind") == DOMAIN_REPORT and job["state"] not in TERMINAL
                        and job["inputs"].get("domain_id") == grant["domain_id"]):
                    return job
            job = {
                "id": f"ljob_{uuid4().hex[:12]}", "workspace_id": self.library.workspace_id, "kind": DOMAIN_REPORT,
                "grant_id": grant["id"],
                "inputs": {"domain_id": grant["domain_id"], "question": grant["question"], "scope": grant["scope"]},
                "pipeline_version": "domain_report-1", "state": PENDING, "reason": None, "phases": {},
                "provider_call": {"status": NOT_SENT, "provider": grant["provider"], "model": None},
                "checkpoint": {}, "cancel_requested_at": None, "result": None,
                "created_at": _iso(), "at": _iso(),
            }
            return self._append(self.jobs_file, job)

    def get(self, job_id: str) -> Optional[dict[str, Any]]:
        return self._mine(self._latest(self.jobs_file).get(job_id))

    def list(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = [r for r in self._latest(self.jobs_file).values() if self._mine(r)]
        rows.sort(key=lambda r: r.get("created_at") or "", reverse=True)
        return rows[:limit]

    def _save(self, job: dict[str, Any], **changes: Any) -> dict[str, Any]:
        with self._lock:
            row = {**job, **changes, "at": _iso()}
            stored = self._latest(self.jobs_file).get(job["id"])
            if stored and stored.get("cancel_requested_at") and "cancel_requested_at" not in changes:
                row["cancel_requested_at"] = stored["cancel_requested_at"]
            saved = self._append(self.jobs_file, row)
        ended = changes.get("state") in (SUCCEEDED, PARTIAL, FAILED) and (stored or {}).get("state") != changes["state"]
        if ended and self.on_finish is not None and row.get("kind") == PURPOSE:
            self.on_finish(saved)
        return saved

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

    def retry(self, job_id: str, grant_id: Optional[str] = None) -> dict[str, Any]:
        """Owner retry of a FAILED, waiting or PARTIAL job. A resend uses another call from a grant.

        `grant_id` attaches a new Owner grant, for example when the old one is used up or
        expired. It must cover the same sources (same scope).
        """
        with self._lock:
            job = self.get(job_id)
            if job is None:
                raise ReorgError("not_found", 404)
            if job["state"] not in (FAILED, PARTIAL, WAITING_APPROVAL):
                raise ReorgError("not_retryable", 409)
            if job.get("kind") == DOMAIN_REPORT:
                return self._retry_domain_report(job, grant_id)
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
                job = {**job, "grant_id": grant_id}
            return self._resume(job)

    def _resume(self, job: dict[str, Any]) -> dict[str, Any]:
        batches = [b if b["status"] in (BATCH_DONE, ANSWERED)
                   else {**b, "status": BATCH_PENDING, "reason": None, "calls": 0} for b in job["batches"]]
        return self._save(job, state=PENDING, reason=None, batches=batches, cancel_requested_at=None)

    def _retry_domain_report(self, job: dict[str, Any], grant_id: Optional[str]) -> dict[str, Any]:
        if grant_id is not None:
            grant = self.get_grant(grant_id)
            if grant is None:
                raise ReorgError("not_found", 404)
            if grant.get("purpose") != DOMAIN_REPORT or grant.get("scope") != job["inputs"]["scope"]:
                raise ReorgError("consent_mismatch", 409)
            job = {**job, "grant_id": grant_id}
        cp = dict(job.get("checkpoint") or {})
        cp["steps"] = {k: v for k, v in (cp.get("steps") or {}).items() if v.get("status") == "answered"}
        return self._save(job, state=PENDING, reason=None, checkpoint=cp, cancel_requested_at=None)

    def recover(self) -> list[str]:
        """After a restart: a RUNNING job resumes, unless its request was sent and has no answer."""
        changed = []
        with self._lock:
            for job in self.list(limit=10_000):
                if job["state"] != RUNNING:
                    continue
                if job.get("kind") == DOMAIN_REPORT:
                    sent = [k for k, v in ((job.get("checkpoint") or {}).get("steps") or {}).items()
                            if v.get("status") == "sent"]
                    if sent:
                        self._save(job, state=PARTIAL, reason=f"request_sent_no_answer: step {sent[0]} "
                                                              "may have been charged; not resent")
                    else:
                        self._save(job, state=PENDING, reason="resumed_after_restart")
                    changed.append(job["id"])
                    continue
                sent = [i for i, b in enumerate(job.get("batches") or []) if b["status"] == SENT]
                if sent:
                    self._save(job, state=PARTIAL, batches=self._ambiguous(job, sent[0]),
                               reason="request_sent_no_answer: it may have been charged; not resent")
                else:
                    self._save(job, state=PENDING, reason="resumed_after_restart")
                changed.append(job["id"])
        return changed

    def _stop_if_cancelled(self, job: dict[str, Any]) -> Optional[dict[str, Any]]:
        fresh = self.get(job["id"]) or job
        if fresh.get("cancel_requested_at"):
            return self._save({**job, "cancel_requested_at": fresh["cancel_requested_at"]},
                              state=CANCELLED, reason="cancelled")
        return None

    def _wait(self, job: dict[str, Any], reason: str) -> dict[str, Any]:
        return self._save(job, state=WAITING_APPROVAL, reason=reason)

    @staticmethod
    def _ambiguous(job: dict[str, Any], i: int) -> list[dict[str, Any]]:
        return [{**b, "status": AMBIGUOUS, "reason": "ambiguous"} if n == i else b
                for n, b in enumerate(job["batches"])]

    def _batch(self, job: dict[str, Any], i: int, **values: Any) -> dict[str, Any]:
        batches = list(job["batches"])
        batches[i] = {**batches[i], **values}
        return self._save(job, batches=batches)

    def process(self, job_id: str) -> dict[str, Any]:
        """Run one job from its last checkpoint. Never sends a request twice on its own."""
        job = self.get(job_id)
        if job is None:
            raise ReorgError("not_found", 404)
        if job["state"] != PENDING:
            return job
        if job.get("cancel_requested_at"):
            return self._save(job, state=CANCELLED, reason="cancelled")
        if job.get("kind") != DOMAIN_REPORT and job.get("v") != REORG_JOB_VERSION:
            return self._save(job, state=FAILED, reason="outdated_job")
        job = self._save(job, state=RUNNING, reason=None)
        if job.get("kind") == DOMAIN_REPORT:
            if self.domain_reports is None:
                return self._save(job, state=FAILED, reason="not_available")
            return self.domain_reports.run(job)
        if (job.get("naming") or {}).get("status") in (BATCH_PENDING, SENT):
            job = self._name_regions(job)
        for i in range(len(job["batches"])):
            status = job["batches"][i]["status"]
            if status in (BATCH_DONE, BATCH_FAILED):
                continue
            if status in (SENT, AMBIGUOUS):
                return self._save(job, state=PARTIAL, batches=self._ambiguous(job, i),
                                  reason="request_sent_no_answer: it may have been charged; not resent")
            if (stopped := self._stop_if_cancelled(job)) is not None:
                return stopped
            job, stop = self._run_batch(job, i)
            if stop is not None:
                return stop
        return self._finish(job)

    def _finish(self, job: dict[str, Any]) -> dict[str, Any]:
        done = [b for b in job["batches"] if b["status"] == BATCH_DONE]
        counts: dict[str, int] = {}
        for b in done:
            for key, value in (b.get("counts") or {}).items():
                counts[key] = counts.get(key, 0) + int(value)
        result = {"proposals": sum(int(b.get("proposals") or 0) for b in done), "counts": counts,
                  "batches_done": len(done), "batches_failed": len(job["batches"]) - len(done)}
        if len(done) == len(job["batches"]):
            return self._save(job, state=SUCCEEDED, reason=None, result=result)
        return self._save(job, state=PARTIAL if done else FAILED, reason="batches_failed", result=result)

    def _covered_rows(self, job: dict[str, Any], ids: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
        granted = {s["id"]: s.get("content_hash") for s in job["inputs"]["sources"]}
        rows = [r for r in self.reorg.catalogue(ids)
                if (self.library.page(r["id"]) or {}).get("content_hash") == granted.get(r["id"])]
        sent = {r["id"] for r in rows}
        return rows, [sid for sid in ids if sid not in sent]

    def _usable_grant(self, job: dict[str, Any]) -> tuple[Optional[dict[str, Any]], Optional[str]]:
        grant = self.get_grant(job["grant_id"])
        problem = self.grant_problem(grant)
        if problem:
            return grant, problem
        router, provider = self.reorg.router, grant["provider"]
        eligible = router.eligible_providers(task_type=PURPOSE) if router is not None else []
        if provider not in (eligible or []):
            return grant, "provider_unavailable"
        return grant, "egress_host_changed" if egress_host(router, provider) != grant["egress_host"] else None

    def _all_refused(self, provider: str, models: list[str]) -> list[str]:
        router = self.reorg.router
        refused = [router.route_refusal(provider, m) for m in models] if hasattr(router, "route_refusal") else []
        return refused if refused and all(refused) else []

    def _name_regions(self, job: dict[str, Any]) -> dict[str, Any]:
        def end(**values: Any) -> dict[str, Any]:
            return self._save(job, naming={**job["naming"], "status": BATCH_FAILED, **values})

        if job["naming"]["status"] == SENT:
            return end(reason=AMBIGUOUS)
        with self._lock:
            grant, problem = self._usable_grant(job)
            if problem or self._all_refused(grant["provider"], grant_models(grant)):
                return job
            waiting = [b for b in job["batches"] if b["status"] == BATCH_PENDING]
            rows, _skipped = self._covered_rows(job, [sid for b in waiting for sid in b["source_ids"]])
            request = self.reorg.naming_request(rows)
            tokens = estimate_tokens(request)
            if not rows or not self.reorg.free_slots() or not (grant.get("plan") or {}).get("naming_calls"):
                return end(reason="not_needed")
            if int(grant["max_calls"]) - int(grant["used_calls"]) <= len(waiting):
                return end(reason="calls_used_up")
            titles = self.reorg.run_titles([s["id"] for s in job["inputs"]["sources"]])
            to_send = [[r for r in rows if r["id"] in b["source_ids"]] for b in waiting]
            batch_tokens = sum(estimate_tokens(self.reorg.build_request(batch_rows, titles)) + PROMPT_SLACK
                               for batch_rows in to_send if batch_rows)
            if problem := self._budget_problem(grant, tokens + batch_tokens):
                return end(reason=problem)
            job = self._save(job, naming={"status": SENT, "sent_at": _iso(), "tokens_est": tokens,
                                          "known": self.reorg.known_names()})
            self._charge(grant, tokens)
        clock = time.perf_counter()
        try:
            response, attempts, stop = walk(
                self.reorg.router, request, provider=grant["provider"], models=grant_models(grant),
                task_type=NAMING_PURPOSE,
                before=lambda _model: self.grant_problem(self.get_grant(job["grant_id"]), paid=True))
        except Exception as exc:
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
        return end(status=BATCH_DONE, names=names, **seen)

    def _run_batch(self, job: dict[str, Any], i: int) -> tuple[dict[str, Any], Optional[dict[str, Any]]]:
        batch = job["batches"][i]
        rows, skipped = self._covered_rows(job, batch["source_ids"])
        if batch["status"] == ANSWERED:
            return self._write_batch(job, i, rows, skipped)
        if not rows:
            return self._batch(job, i, status=BATCH_DONE, skipped=skipped, proposals=0, missing=[]), None
        router = self.reorg.router
        with self._lock:
            grant, problem = self._usable_grant(job)
            if problem:
                return job, self._wait(job, problem)
            provider, models = grant["provider"], grant_models(grant)
            if refused := self._all_refused(provider, models):
                reason = TIMED_OUT if "TIMEOUT" in refused else \
                    NO_FREE_QUOTA if "QUOTA_EXHAUSTED" in refused else "provider_unavailable"
                job = self._batch(job, i, status=BATCH_FAILED, reason=reason, error_code=refused[0], calls=0)
                return job, (None if reason == TIMED_OUT else self._wait(job, reason))
            naming = job.get("naming") or {}
            if naming.get("names") and self.reorg.names_changed(naming["known"], naming["names"]):
                naming = {**naming, "status": BATCH_FAILED, "reason": "names_changed", "names": None}
                job = self._save(job, naming=naming)
            request = self.reorg.build_request(rows, self.reorg.run_titles([s["id"] for s in job["inputs"]["sources"]]),
                                               naming.get("names"))
            tokens = estimate_tokens(request)
            problem = self._budget_problem(grant, tokens)
            if problem:
                return job, self._wait(job, problem)
            job = self._batch(job, i, status=SENT, request_id=f"req_{uuid4().hex[:12]}", tokens_est=tokens,
                              sent_at=_iso(), calls=1, skipped=skipped)
            self._charge(grant, tokens)
        calls = [1]
        started: list[bool] = []

        def before(_model: Optional[str]) -> Optional[str]:
            if not started:
                started.append(True)
                return None
            return self.grant_problem(self.get_grant(job["grant_id"]), paid=True)

        def charge() -> Optional[str]:
            with self._lock:
                if calls[0] >= 1 + RETRIES_PER_BATCH:
                    return "calls_used_up"
                g = self.get_grant(job["grant_id"])
                problem = self.grant_problem(g) or self._budget_problem(g, tokens)
                if problem:
                    return problem
                self._charge(g, tokens)
                calls[0] += 1
            return None

        # A model that timed out earlier in this run goes last for a new batch. The request that timed out
        # is never resent (JOB-RETRY-TIMEOUT-001).
        models = order_models_for_library_walk(router, provider, models) or models
        clock = time.perf_counter()
        try:
            response, attempts, stop, parsed = walk_json(
                router, request, provider=provider, models=models, task_type=PURPOSE,
                parse_fn=parse, before=before, charge=charge,
            )
        except Exception as exc:
            job = self._save(job, batches=self._ambiguous(job, i))
            return job, self._save(job, state=PARTIAL, reason=f"request_outcome_unknown: {type(exc).__name__}; not resent")
        seen = {"calls": calls[0], "seconds": round(time.perf_counter() - clock, 1), "attempts": attempts,
                "model": getattr(response, "model", None)}
        if stop == NOT_JSON:
            return self._batch(job, i, status=BATCH_FAILED, reason=NOT_JSON, **seen), None
        if stop:
            job = self._batch(job, i, status=BATCH_FAILED, reason=stop.split(":")[0], **seen)
            return job, self._wait(job, stop)
        code = str(getattr(response, "error_code", "") or "")
        if used_up(response, attempts) or code == "QUOTA_EXHAUSTED":
            reason = NO_FREE_QUOTA if any(a.get("error_code") == "QUOTA_EXHAUSTED" for a in attempts) \
                else CHAIN_USED_UP
            job = self._batch(job, i, status=BATCH_FAILED, reason=reason, error_code=code, **seen)
            return job, self._wait(job, reason)
        if getattr(response, "status", "ok") != "ok":
            reason = TIMED_OUT if code == "TIMEOUT" else "provider_error"
            return self._batch(job, i, status=BATCH_FAILED, reason=reason, error_code=code, **seen), None
        if getattr(response, "provider", provider) != provider:
            return self._batch(job, i, status=BATCH_FAILED, reason="provider_mismatch", **seen), None
        answers = {**(job.get("checkpoint") or {}).get("answers", {}), str(i): getattr(response, "text", "") or ""}
        job = self._save(job, checkpoint={**job.get("checkpoint", {}), "answers": answers})
        job = self._batch(job, i, status=ANSWERED, **seen)
        if (stopped := self._stop_if_cancelled(job)) is not None:
            return job, stopped
        return self._write_batch(job, i, rows, skipped)

    def _write_batch(self, job: dict[str, Any], i: int, rows: list[dict[str, Any]],
                     skipped: list[str]) -> tuple[dict[str, Any], Optional[dict[str, Any]]]:
        parsed = parse((job.get("checkpoint") or {}).get("answers", {}).get(str(i), ""))
        if parsed is None:
            return self._batch(job, i, status=BATCH_FAILED, reason=NOT_JSON), None
        batch = job["batches"][i]
        for attempt in range(1, LOCAL_RETRIES + 1):
            try:
                result = self.reorg._write(parsed, rows, model=batch.get("model") or "", provider=job["provider"],
                                           scope=job["inputs"]["scope"], job_id=job["id"],
                                           planned=(job.get("naming") or {}).get("names"))
                break
            except OSError:
                if attempt == LOCAL_RETRIES:
                    job = self._batch(job, i, status=BATCH_FAILED, reason="write_failed")
                    return job, None
        got = {p["source_id"] for p in result["proposals"]}
        missing = [r["id"] for r in rows if r["id"] not in got]
        return self._batch(job, i, status=BATCH_DONE, proposals=len(result["proposals"]),
                           counts=result["counts"], missing=missing, skipped=skipped), None

    def _budget_problem(self, grant: dict[str, Any], tokens: int) -> Optional[str]:
        left = int(grant["max_tokens"]) - int(grant["used_tokens_est"])
        if tokens > left:
            return f"token_budget: needs about {tokens}, {left} left"
        if grant.get("max_cost_usd") is not None:
            cost = (int(grant["used_tokens_est"]) + tokens) / 1_000_000 * float(grant["price_per_mtok_usd"])
            if cost > float(grant["max_cost_usd"]):
                return f"cost_budget: about {cost:.4f} USD"
        return None

    def _charge(self, grant: dict[str, Any], tokens: int) -> None:
        self._append(self.grants_file, {**grant, "used_calls": int(grant["used_calls"]) + 1,
                                        "used_tokens_est": int(grant["used_tokens_est"]) + tokens, "at": _iso()})

    def start(self) -> None:
        """Run PENDING jobs on one background thread. It ends after a few idle seconds."""
        with self._lock:
            self._wake.set()
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._loop, name="library-jobs", daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        import logging

        while True:
            pending = [j for j in self.list(limit=10_000) if j["state"] == PENDING]
            if not pending:
                self._wake.clear()
                if not self._wake.wait(5):
                    return
                continue
            for job in reversed(pending):
                try:
                    self.process(job["id"])
                except Exception:
                    logging.getLogger(__name__).exception("library job %s failed", job["id"])
                    current = self.get(job["id"])
                    if current and current["state"] == RUNNING:
                        self._save(current, state=FAILED, reason="internal_error")


__all__ = ["LibraryJobs", "egress_host", "estimate_tokens"]

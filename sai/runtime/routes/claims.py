"""The claim store and essence routes: /v1/claims, /v1/essence."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any
from urllib.parse import parse_qs, urlparse

from sai.errors import PersistenceError
from sai.models.provider_chain import LIBRARY_ROUTE
from sai.runtime.core import SaiCore
from sai.runtime.routes._handler import Body, Handler, Qs


def _claims_route(h: Handler, core: Any, method: str, path: str, data: dict[str, Any] | None = None) -> None:
    """ADR-112: the claim store. A read names its scope; a write carries the version the client saw.
    Personal Context claims (ctx_ ids, scope personal_context) are read-time views of that store."""
    from sai.knowledge import claims as claim_mod
    from sai.knowledge import claims_personal as personal

    qs = parse_qs(urlparse(h.path).query)
    parts = [p for p in path.split("/") if p]
    zero = {"skipped_lines": 0, "duplicate_ops": 0, "invalid_ops": 0}
    try:
        if len(parts) in (3, 4, 5, 6) and parts[2] in ("support-check", "contradiction-check"):
            kind = "support" if parts[2] == "support-check" else "contradictions"
            _claims_support_check(
                h, core, method, (qs.get("region_id") or [""])[0].strip(), data or {}, kind, parts[3:]
            )
            return
        if method == "GET" and len(parts) == 2:
            region_id = (qs.get("region_id") or [""])[0].strip()
            scope = (qs.get("scope") or [""])[0].strip()
            raw_status = (qs.get("status") or [""])[0].strip()
            review = (qs.get("review") or [""])[0].strip() or None
            if not region_id and not scope:
                raise claim_mod.ClaimError("scope_required", 400)
            every = {
                claim_mod.CANDIDATE,
                claim_mod.CONFIRMED,
                claim_mod.REJECTED,
                claim_mod.RETIRED,
                claim_mod.ARCHIVED,
            }
            statuses = (
                every
                if raw_status == "all"
                else (
                    {s.strip() for s in raw_status.split(",") if s.strip()}
                    if raw_status
                    else {claim_mod.CANDIDATE, claim_mod.CONFIRMED}
                )
            )
            if statuses - every:
                raise claim_mod.ClaimError("bad_status", 400)
            head, colon, category = scope.partition(":")
            if head == personal.PERSONAL_SCOPE:
                from sai.runtime.personal_context import PersonalContextCategory

                if colon and category.upper() not in {c.value for c in PersonalContextCategory}:
                    raise claim_mod.ClaimError("bad_scope", 400)
                rows = personal.personal_context_claims(core.personal_context, core.workspace_id, category or None)
                rows = [c for c in rows if c.status in statuses and (review is None or c.review == review)]
                integrity, hidden = zero, 0
            elif scope and scope != "library":
                raise claim_mod.ClaimError("bad_scope", 400)
            else:
                store = claim_mod.ClaimStore.for_library(core.library)
                rows, integrity = store.read(region_id=region_id or None, status=statuses, review=review)
                hidden = store.hidden(region_id) if region_id else 0
            _claims_integrity(integrity)
            h._json(
                200,
                {
                    "ok": True,
                    "claims": [claim.model_dump(mode="json") for claim in rows],
                    "count": sum(1 for claim in rows if not claim.fold_into),
                    "integrity": integrity,
                    "hidden": hidden,
                },
            )
            return
        if method == "GET" and len(parts) == 3:
            if parts[2].startswith("ctx_"):
                claim = personal.personal_context_get(core.personal_context, core.workspace_id, parts[2])
                versions, integrity = [], zero
            else:
                claim, history, integrity = claim_mod.ClaimStore.for_library(core.library).get(parts[2])
                versions = [v.model_dump(mode="json") for v in history]
            _claims_integrity(integrity)
            h._json(
                200, {"ok": True, "claim": claim.model_dump(mode="json"), "versions": versions, "integrity": integrity}
            )
            return
        if method == "POST" and len(parts) == 4:
            body = data or {}
            confirms_entry = parts[2].startswith("ctx_") and parts[3] == "confirm"
            extra = sorted(set(body) - {"version", "text", *(["body_limit_shown"] if confirms_entry else [])})
            if extra:
                raise claim_mod.ClaimError("field_not_allowed", 400, fields=extra)
            version = body.get("version")
            if not isinstance(version, int) or isinstance(version, bool):
                raise claim_mod.ClaimError("version_required", 400)
            shown = body.get("body_limit_shown")
            if shown is not None and not isinstance(shown, bool):
                raise claim_mod.ClaimError("bad_body_limit_shown", 400)
            if parts[2].startswith("ctx_"):
                claim = personal.personal_context_act(
                    core.personal_context, core.workspace_id, parts[2], parts[3], version, body.get("text"), shown
                )
            else:
                store = claim_mod.ClaimStore.for_library(core.library)
                store.get(parts[2])  # not_found for a claim that is not shown
                if parts[3] == "split":
                    store.split(parts[2], version)
                else:
                    store.act(parts[2], parts[3], version, body.get("text"))
                claim = store.get(parts[2])[0]
            h._json(200, {"ok": True, "claim": claim.model_dump(mode="json")})
            return
        h._json(404, {"ok": False, "error": "not_found"})
    except claim_mod.ClaimError as exc:
        h._json(exc.status, exc.payload())
    except PersistenceError as exc:
        h._json(500, {"ok": False, "error": str(exc), "durable": False})


def _claims_support_check(
    h: Handler, core: Any, method: str, region_id: str, body: dict[str, Any], kind: str, rest: Sequence[str] = ()
) -> None:
    """GET: what a semantic or contradiction check of this region would send (no model call), the last finished
    check and a running job. POST: run it under that consent. POST .../jobs: the same run as a job, 202;
    GET .../jobs/{id}: its status; POST .../jobs/{id}/cancel: stop it before its next call."""
    from sai.knowledge import claim_check
    from sai.knowledge.claims import ClaimStore

    store = ClaimStore.for_library(core.library)
    reorg = getattr(core, "library_reorg", None)
    if reorg is not None:
        reorg.router = getattr(core, "router", None)
    region = region_id or str(body.get("region_id") or "").strip()
    route = claim_check.route(store, reorg, region, kind) if reorg is not None else (None, None)
    router = getattr(reorg, "router", None)
    if list(rest) == ["jobs"] and method == "POST":
        h._json(202, {"ok": True, "job": claim_check.start(store, router, route, body, kind)})
    elif len(rest) == 2 and rest[0] == "jobs" and method == "GET":
        found = claim_check.job(store, rest[1])
        if found is None or found["kind"] != kind:
            h._json(404, {"ok": False, "error": "not_found"})
        else:
            h._json(200, {"ok": True, "job": {**found, "check": claim_check.as_shown(store, found["check"])}})
    elif len(rest) == 3 and rest[0] == "jobs" and rest[2] == "cancel" and method == "POST":
        found = claim_check.job(store, rest[1])
        if found is None or found["kind"] != kind:
            h._json(404, {"ok": False, "error": "not_found"})
        else:
            h._json(200, {"ok": True, "job": claim_check.cancel(store, rest[1])})
    elif rest:
        h._json(404, {"ok": False, "error": "not_found"})
    elif method == "GET":
        h._json(
            200,
            {
                "ok": True,
                "preview": claim_check.preview(store, router, route, region_id, kind),
                "last": claim_check.as_shown(store, claim_check.last(store, region_id, kind)) if region_id else None,
                "job": claim_check.running(store, region_id, kind),
            },
        )
    else:
        h._json(200, claim_check.run(store, router, route, body, kind))


def _claims_integrity(integrity: dict[str, int]) -> None:
    if any(integrity.values()):
        logging.getLogger("sai.runtime.server").warning("claim store integrity: %s", integrity)


def handle(h: Handler, core: SaiCore, method: str, path: str, qs: Qs, data: Body) -> None:
    if method == "GET":
        if path == "/v1/essence":
            from sai.knowledge.personal_only import personal_only
            from sai.runtime.essence import saved

            qs = parse_qs(urlparse(h.path).query)
            found = saved(
                core,
                {
                    "region_id": (qs.get("region_id") or [""])[0],
                    "topic": (qs.get("topic") or [""])[0],
                    "source_ids": (qs.get("source_ids") or [""])[0],
                    "language": (qs.get("language") or [""])[0],
                },
            )
            found = found and personal_only(core.library).summary(found)
            h._json(200, {"ok": True, "essence": found, "reach": core.router.answer_reach(LIBRARY_ROUTE)})
            return

        if path == "/v1/claims" or path.startswith("/v1/claims/"):
            _claims_route(h, core, "GET", path)
            return

    if method == "POST":
        if path.startswith("/v1/claims/"):
            _claims_route(h, core, "POST", path, data)
            return

        if path == "/v1/essence":
            from sai.runtime.essence import respond
            from sai.runtime.standing_runs import essence

            body = data or {}
            # An older page sends no hosts: it always said that the text leaves this computer.
            agreed = body.get("egress_hosts")
            router = None
            if agreed is not None:
                if not agreed:
                    core.router.local_came_up()
                # Read before the hosts: a service that comes up in between fails the check.
                router = _Named(core.router, frozenset(core.router._answering_providers(LIBRARY_ROUTE)))
                if agreed != core.router.answer_reach(LIBRARY_ROUTE)["egress_hosts"]:
                    h._json(409, {"ok": False, "error": "consent_mismatch", "reason": "egress_host_changed"})
                    return
            result = essence(core, body) if body.get("standing") is True else respond(core, body, router)
            status = 400 if result.get("error") in ("target_required", "topic_retired") else 200
            h._json(status, result)
            return

    h._json(404, {"ok": False, "error": "not_found"})


class _Named:
    """The router with only the services whose hosts the person saw: one that comes up during the run is not called."""

    def __init__(self, router: Any, named: frozenset[str]) -> None:
        self._router, self._others = router, frozenset(router.providers) - named

    def __getattr__(self, name: str) -> Any:
        return getattr(self._router, name)

    def active_answer_route(self, *, exclude: frozenset[str] = frozenset(), **kw: Any) -> Any:
        return self._router.active_answer_route(exclude=exclude | self._others, **kw)

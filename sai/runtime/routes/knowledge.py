"""Star map and Knowledge routes: /v1/world, /v1/growth, /v1/universe, /v1/versions, /v1/knowledge."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from sai.cognition.candidates import ALLOWED_TRANSITIONS, RevisionConflict
from sai.errors import PersistenceError
from sai.knowledge.ingestion.stored import PERSONAL, CollectionError
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.knowledge.personal_only import personal_only
from sai.knowledge.primary_region import region_one_tap_rejectable
from sai.knowledge.reach import beside
from sai.knowledge.taken_away import DELETED, newer_version
from sai.knowledge.workspace_store import WorkspaceKnowledgeError
from sai.runtime.core import SaiCore
from sai.runtime.knowledge_retriever import DEFAULT_MAX_OBJECTS, MAX_CHAR_BUDGET
from sai.runtime.routes._handler import Body, Handler, Qs, _own_id
from sai.runtime.routes.collections import _PROMOTE_LOCK, _promote, _shelve_activated, turn_on
from sai.vocabulary import REJECTED_STATUS


def _get(h: Handler, core: SaiCore, path: str, qs: Qs, data: Body) -> None:
    if path == "/v1/world/domains":
        include_all = (qs.get("all") or ["0"])[0] == "1"
        domains = (
            core.domain_candidates.list_all(workspace_id=core.workspace_id)
            if include_all
            else core.domain_candidates.list_active(workspace_id=core.workspace_id)
        )
        resolver = core.key_resolver()
        h._json(
            200,
            {"ok": True, "count": len(domains), "domains": [d.to_safe_dict(resolver) for d in domains]},
        )
        return

    if path == "/v1/world/graph":
        if not h._ui_request_allowed():
            h._json(403, {"ok": False, "error": "forbidden_origin"})
            return
        from sai.runtime.versions import ensure_today_snapshot

        graph = core.world_graph.build()
        ensure_today_snapshot(core, graph)
        h._json(200, {"ok": True, "graph": graph})
        return

    if path in ("/v1/world/links", "/v1/world/unknowns"):
        from sai.runtime import world_links

        if path.endswith("links"):
            h._json(200, {"ok": True, "links": world_links.links(core)})
        else:
            h._json(200, {"ok": True, "unknowns": world_links.unknowns(core)})
        return

    if path == "/v1/world/districts":
        if not h._ui_request_allowed():
            h._json(403, {"ok": False, "error": "forbidden_origin"})
            return
        offset = h._bounded_int(qs, "tz_offset_minutes", 0, -840, 840)
        if offset is None:
            h._json(400, {"ok": False, "error": "invalid_tz_offset"})
            return
        from sai.runtime import district

        h._json(200, {"ok": True, "districts": district.districts(core)})
        return

    if path.startswith("/v1/versions/"):
        from urllib.parse import unquote

        from sai.runtime.versions import list_versions

        subject_id = unquote(path[len("/v1/versions/") :])
        language = (parse_qs(urlparse(h.path).query).get("language") or [""])[0]
        versions = personal_only(core.library).versions(list_versions(core, subject_id, language))
        h._json(200, {"ok": True, "subject_id": subject_id, "versions": versions})
        return

    if path == "/v1/universe":
        universe = core.growth.universe()
        h._json(
            200,
            {
                "ok": True,
                "universe": {
                    "id": universe.id,
                    "title": universe.title,
                    "owner_id": universe.owner_id,
                    "workspace_id": universe.workspace_id,
                },
                "growth_enabled": core.growth.enabled,
                "growth": {"enabled": core.growth.enabled, "conversation_enabled": core.growth.conversation_enabled},
                "totals": core.growth.totals(),
                "candidates": personal_only(core.library).nodes(core.growth.list_knowledge_nodes()),
            },
        )
        return

    if path == "/v1/knowledge/search":
        q = (qs.get("q") or [""])[0]
        retriever = h.srv._knowledge_retriever(core)
        kind = (qs.get("type") or [""])[0]
        if kind:
            # A list of one type for a person: chosen before the limits, so other matches take none of its places.
            # The prompt's source limit does not apply. Score 0 is the fallback for a question that matched nothing.
            ranked = retriever.rank(request_text=q, workspace_id=core.workspace_id)
            matches = [r for r in ranked if r.candidate.type == kind and r.score > 0]
            items = retriever.select(matches, max_sources=DEFAULT_MAX_OBJECTS, char_budget=MAX_CHAR_BUDGET)
        else:
            items = retriever.retrieve(request_text=q, workspace_id=core.workspace_id)
        h._json(
            200,
            {
                "ok": True,
                "count": len(items),
                "items": [
                    {
                        "scope_id": i.scope_id,
                        "bundle_id": i.bundle_id,
                        "object_id": i.object_id,
                        "source_id": i.source_id,
                        "type": i.type,
                        "title": i.title,
                        "excerpt": i.excerpt,
                        "score": i.score,
                    }
                    for i in items
                ],
            },
        )
        return

    h._json(404, {"ok": False, "error": "not_found"})


def _refuse_decision(h: Handler, core: SaiCore, candidate_id: str, exc: ValueError) -> None:
    """A candidate decided elsewhere answers 409 with its status, so the open page reloads to it.

    This wins over a stale revision: a page on an old wording of a decided candidate cannot decide it again either.
    """
    current = core.growth.candidates.get(candidate_id)
    if current is not None and not ALLOWED_TRANSITIONS.get(current.status):
        h._json(409, {"ok": False, "error": "already_decided", "status": current.status})
    elif isinstance(exc, RevisionConflict):
        h._json(409, {"ok": False, "error": "revision_conflict", "current_revision": exc.current_revision})
    else:
        h._json(400, {"ok": False, "error": str(exc)})


def _post(h: Handler, core: SaiCore, path: str, qs: Qs, data: Body) -> None:
    if path == "/v1/growth/candidates":
        if str(data.get("kind") or "CONCEPT").upper() != "CONCEPT":
            h._json(400, {"ok": False, "error": "only kind CONCEPT can be created here"})
            return
        domain_ref = str(data.get("domain_ref") or "").strip()
        domain = core.domain_candidates.get(domain_ref, workspace_id=core.workspace_id) if domain_ref else None
        if domain_ref and (domain is None or domain.lifecycle == "REJECTED"):
            h._json(404, {"ok": False, "error": "domain_ref not found or not active"})
            return
        try:
            out = core.growth.propose_concept(str(data.get("canonical_name") or ""))
        except ValueError as exc:
            h._json(400, {"ok": False, "error": str(exc)})
            return
        if domain is not None:
            core.domain_placements.attach(
                workspace_id=core.workspace_id,
                knowledge_ref=out["candidate"]["id"],
                domain_ref=domain_ref,
                reason="named in the file-under picker",
            )
        (node,) = personal_only(core.library).nodes([out["candidate"]])
        h._json(200 if out["existing"] else 201, {"ok": True, **out, "candidate": node})
        return

    if path.startswith("/v1/world/domains/") and path.endswith("/reject"):
        domain_id = path[len("/v1/world/domains/") : -len("/reject")]
        domains, ws = core.domain_candidates, core.workspace_id
        domain = domains.get(domain_id, workspace_id=ws)
        if domain is None:
            h._json(404, {"ok": False, "error": "not_found"})
            return
        live = [p for p in core.domain_placements.list_all(workspace_id=ws) if p.lifecycle != REJECTED_STATUS]
        if not region_one_tap_rejectable(domain, live):
            h._json(409, {"ok": False, "error": "region_kept"})
            return
        saved = domains.reject(domain_id, workspace_id=ws, reason=str(data.get("reason") or ""))
        if saved is None:
            h._json(404, {"ok": False, "error": "not_found"})
            return
        h._json(200, {"ok": True, "domain": saved.to_safe_dict(core.key_resolver())})
        return

    if path.startswith("/v1/growth/candidates/") and path.endswith("/confirm"):
        candidate_id = path[len("/v1/growth/candidates/") : -len("/confirm")]
        expected = data.get("expected_revision")
        if isinstance(expected, bool) or not isinstance(expected, int):
            h._json(400, {"ok": False, "error": "expected_revision must be an integer"})
            return
        try:
            record = core.growth.confirm(candidate_id, by=str(data.get("by") or "user"), expected_revision=expected)
        except KeyError:
            h._json(404, {"ok": False, "error": "candidate_not_found"})
            return
        except ValueError as exc:
            _refuse_decision(h, core, candidate_id, exc)
            return
        h._json(200, {"ok": True, "candidate": record})
        return

    if path.startswith("/v1/growth/candidates/") and path.endswith("/reject"):
        candidate_id = path[len("/v1/growth/candidates/") : -len("/reject")]
        try:
            record = core.growth.reject(
                candidate_id,
                by=str(data.get("by") or "user"),
                reason=str(data.get("reason") or ""),
            )
        except KeyError:
            h._json(404, {"ok": False, "error": "candidate_not_found"})
            return
        except ValueError as exc:
            _refuse_decision(h, core, candidate_id, exc)
            return
        h._json(200, {"ok": True, "candidate": record})
        return

    if path == "/v1/knowledge/merge":
        keep = str(data.get("keep") or "").strip()
        drop = data.get("drop")
        if (
            not keep
            or not isinstance(drop, list)
            or not drop
            or not all(isinstance(item, str) and item.strip() for item in drop)
        ):
            h._json(400, {"ok": False, "error": "keep_and_drop_required"})
            return
        drop_ids = [item.strip() for item in drop]
        try:
            if core.growth.candidates.get(keep) is not None:
                result = core.growth.candidates.merge(
                    keep,
                    drop_ids,
                    placements=core.domain_placements,
                    workspace_id=core.workspace_id,
                )
            else:
                result = core.knowledge.merge_concepts(
                    scope_id=core.workspace_id,
                    keep=keep,
                    drop=drop_ids,
                    placements=core.domain_placements,
                )
        except KeyError:
            h._json(404, {"ok": False, "error": "not_found"})
            return
        except (ValueError, WorkspaceKnowledgeError) as exc:
            h._json(400, {"ok": False, "error": str(exc)})
            return
        h._json(200, {"ok": True, **result})
        return

    if path.startswith("/v1/knowledge/") and path.endswith("/activate"):
        run_id = path[len("/v1/knowledge/") : -len("/activate")]
        dest = data.get("destination_scope")
        if isinstance(dest, dict) and dest.get("kind") and dest.get("id"):
            try:
                scope = KnowledgeScope(kind=KnowledgeScopeKind(str(dest["kind"])), id=str(dest["id"]))
            except ValueError:
                h._json(400, {"ok": False, "error": "invalid_destination_scope"})
                return
            if scope.kind == KnowledgeScopeKind.WORKSPACE and scope.id != core.workspace_id:
                h._json(400, {"ok": False, "error": "workspace_id does not match this runtime's active workspace"})
                return
        else:
            scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=core.workspace_id)
        if not core.staging_run_visible(run_id):
            # OQ-030: another Workspace's staging run answers exactly like a missing one.
            h._json(400, {"ok": False, "error": f"staging run not found: {run_id}"})
            return
        sid, mine = f"source.ingest.{run_id}", scope.id == core.workspace_id
        if mine and not beside(core.library, sid) and (newer := newer_version(core.library, sid)):
            run_id = newer.removeprefix("source.ingest.")
        try:
            left = core.collections.kept_out(core.workspace_id, [run_id]).get(run_id)
            if left in (DELETED, PERSONAL):
                h._json(409, {"ok": False, "error": "taken_away", "reason": left})
                return
            if mine:  # first: when an old copy cannot be read, nothing is in use yet
                turn_on(core, f"source.ingest.{run_id}")
            bundle = _promote(core, run_id, scope)
        except CollectionError as exc:
            h._json(exc.status, exc.payload())
            return
        except WorkspaceKnowledgeError as exc:
            h._json(400, {"ok": False, "error": str(exc)})
            return
        with _PROMOTE_LOCK:
            core.knowledge.reload()

        _shelve_activated(core, bundle)

        h._json(
            200,
            {
                "ok": True,
                "bundle_id": bundle.id,
                "scope": bundle.scope.model_dump(mode="json"),
                "sources": [{"id": s.id, "title": s.title} for s in bundle.sources],
            },
        )
        return

    if path == "/v1/world/placements":
        knowledge_ref = str(data.get("knowledge_ref") or "").strip()
        domain_ref = str(data.get("domain_ref") or "").strip()
        if not knowledge_ref or not domain_ref:
            h._json(400, {"ok": False, "error": "knowledge_ref and domain_ref are required"})
            return
        domain = core.domain_candidates.get(domain_ref, workspace_id=core.workspace_id)
        if domain is None or domain.lifecycle == "REJECTED":
            h._json(404, {"ok": False, "error": "domain_ref not found or not active"})
            return
        knowledge = core.growth.get_candidate(knowledge_ref)
        if knowledge is None:
            h._json(404, {"ok": False, "error": "knowledge_ref not found"})
            return
        if knowledge.get("status") == "REJECTED":
            h._json(404, {"ok": False, "error": "knowledge_ref is rejected"})
            return
        try:
            placement = core.domain_placements.attach(
                workspace_id=core.workspace_id,
                knowledge_ref=knowledge_ref,
                domain_ref=domain_ref,
                reason=str(data.get("reason") or ""),
            )
        except PersistenceError as exc:
            h._json(500, {"ok": False, "error": str(exc), "durable": False})
            return
        h._json(200, {"ok": True, "placement": placement.to_safe_dict(core.key_resolver())})
        return

    h._json(404, {"ok": False, "error": "not_found"})


def _patch(h: Handler, core: SaiCore, path: str, qs: Qs, data: Body) -> None:
    if path.startswith("/v1/world/domains/"):
        prefix = "/v1/world/domains/"
        domain_id, domains, ws = path[len(prefix) :], core.domain_candidates, core.workspace_id
        if set(data) == {"display_name"}:
            # ADR-035 point 11: the person sets a plain name; label and placements stay.
            try:
                domain = domains.set_display_name(domain_id, workspace_id=ws, name=data.get("display_name"))
            except ValueError as exc:
                h._json(400, {"ok": False, "error": str(exc)})
                return
        else:
            h._json(
                400,
                {
                    "ok": False,
                    "error": "expected {display_name: '...' | null}",
                },
            )
            return
        if domain is None:
            h._json(404, {"ok": False, "error": "not_found"})
        else:
            h._json(200, {"ok": True, "domain": domain.to_safe_dict(core.key_resolver())})
        return

    # WORLD-001D: detach hides a placement from the active graph. It never deletes the Knowledge,
    # the Domain or the row's history.
    if path.startswith("/v1/world/placements/"):
        prefix = "/v1/world/placements/"
        placement_id = _own_id(core, core.domain_placements, path[len(prefix) :])
        if data.get("detach") is not True:
            h._json(400, {"ok": False, "error": "only {detach: true} is supported"})
            return
        placement = core.domain_placements.detach(placement_id, reason=str(data.get("reason") or ""))
        if placement is None:
            h._json(404, {"ok": False, "error": "not_found"})
        else:
            h._json(200, {"ok": True, "placement": placement.to_safe_dict(core.key_resolver())})
        return

    h._json(404, {"ok": False, "error": "not_found"})


def handle(h: Handler, core: SaiCore, method: str, path: str, qs: Qs, data: Body) -> None:
    if method == "GET":
        _get(h, core, path, qs, data)
    elif method == "POST":
        _post(h, core, path, qs, data)
    elif method == "PATCH":
        _patch(h, core, path, qs, data)
    else:
        h._json(404, {"ok": False, "error": "not_found"})

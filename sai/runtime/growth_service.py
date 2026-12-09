"""Live Knowledge Growth, switched by `growth.enabled` in config/sai.yaml.

`run()` is the only entry to a growth pass.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from sai.cognition.candidates import (
    CandidateKind,
    KnowledgeCandidate,
    KnowledgeCandidateStore,
    approve_candidate,
    reject_candidate,
    revise_candidate,
)
from sai.cognition.capabilities import CognitivePlane, _slug
from sai.cognition.growth import GrowthDelta, GrowthEventStore
from sai.cognition.grounding import SourceMaterial, bounded_materials
from sai.cognition.growth_engine import (
    GrowthInput,
    GrowthOrigin,
    GrowthOutcome,
    KnowledgeGrowthEngine,
)
from sai.cognition.projection import (
    is_knowledge_node,
    project_knowledge_node,
    project_knowledge_nodes,
)
from sai.cognition.universe import PersonalUniverse, UniverseRef
from sai.knowledge.independence import KeyResolver
from sai.knowledge.library_jobs import grant_models
from sai.knowledge.models import Concept
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.domain_formation import DomainFormationService
from sai.paths import CONFIG_READ_ERRORS, load_sai_config
from sai.vocabulary import REJECTED_STATUS
from sai.runtime.candidate_recall import (
    DEDUP_MIN_SCORE,
    RecalledCandidate,
    retrieve_candidates,
)

#: The no_change_reason when no Owner grant paid for an activated source.
GRANT_MISSING = "grant_missing"

_log = logging.getLogger(__name__)
MAX_EXISTING_CONTEXT = 24

#: The same number as UNIVERSE_LIMIT in ui/src/features/sai-home/knowledge/model.ts.
UNIVERSE_LIMIT = 2000


def growth_enabled_from_config() -> bool:
    """True unless config growth.enabled is false. A missing key or an unreadable config means on."""
    try:
        config = load_sai_config() or {}
    except CONFIG_READ_ERRORS as exc:
        _log.warning("config/sai.yaml unreadable, growth.enabled stays on (%s)", type(exc).__name__)
        return True
    section = config.get("growth")
    if not isinstance(section, dict):
        return True
    return bool(section.get("enabled", True))


def conversation_growth_enabled_from_config() -> bool:
    """ADR-064 (B2): growth from ordinary conversation turns is OFF unless
    config growth.conversation is true. A missing key means off."""
    try:
        section = (load_sai_config() or {}).get("growth")
    except CONFIG_READ_ERRORS as exc:
        _log.warning("config/sai.yaml unreadable, growth.conversation stays off (%s)", type(exc).__name__)
        return False
    return isinstance(section, dict) and section.get("conversation") is True


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class GrowthService:
    """Live Knowledge Growth, contained."""

    def __init__(
        self,
        *,
        workspace_id: str,
        candidates: Optional[KnowledgeCandidateStore] = None,
        growth: Optional[GrowthEventStore] = None,
        knowledge: Optional[WorkspaceKnowledgeStore] = None,
        router: Any = None,
        enabled: Optional[bool] = None,
        persist: bool = False,
        model: Optional[str] = None,
        domain_formation: Optional[DomainFormationService] = None,
        conversation_enabled: Optional[bool] = None,
    ) -> None:
        self.ref = UniverseRef.for_workspace(workspace_id)
        self.candidates = (
            candidates if candidates is not None else KnowledgeCandidateStore(persist=persist)
        )
        self.growth = growth if growth is not None else GrowthEventStore(persist=persist)
        self.knowledge = knowledge
        self.router = router
        # LIB-IDEAL-004: builds a KeyResolver over this Workspace's sources, set by SaiCore.
        self.key_resolver: Optional[Callable[[], KeyResolver]] = None
        self.model = model
        self.domain_formation = domain_formation
        # KNOWLEDGE-TRUST-002: maps a content_hash to the text a turn read (Read-Now store).
        # None: only excerpts in the basis are material.
        self.material_resolver: Optional[Callable[[Optional[str]], Optional[str]]] = None
        # RUNTIME-CHAT-003B: maps an attachment basis row to the excerpt text shown.
        self.attachment_resolver: Optional[Callable[[dict[str, Any]], Optional[str]]] = None
        self.enabled = growth_enabled_from_config() if enabled is None else bool(enabled)
        self.conversation_enabled = (
            conversation_growth_enabled_from_config() if conversation_enabled is None else bool(conversation_enabled)
        )
        # LIVING-003-LIVE-003B, AUDIT-010: one lock per run_id covers check, extract and record.
        # A fixed stripe table cannot grow with run ids. One process only.
        self._run_locks = [threading.Lock() for _ in range(64)]
        self._claims_lock = threading.Lock()  # OQ-028: one row per explicit proposal

    def _lock_for_run(self, run_id: str) -> threading.Lock:
        digest = hashlib.sha256(run_id.encode()).digest()
        return self._run_locks[digest[0] % len(self._run_locks)]

    def run(self, growth_input: GrowthInput, *, provider: Optional[str] = None,
            models: Optional[list[str]] = None, router: Any = None) -> GrowthOutcome:
        """The only way a growth pass happens. Never raises.

        GROWTH-PROVIDER-BIND-001: `provider` binds the pass to that provider's model
        chain (`models`, else its own chain). None keeps the normal extraction routing.
        `router` replaces the service's own for this pass.
        """
        if not self.enabled:
            return GrowthOutcome(ran=False, no_change_reason="growth is switched off")
        router = router or self.router
        if router is None:
            return GrowthOutcome(ran=False, no_change_reason="no model router available")
        try:
            plane = CognitivePlane(
                self.ref,
                candidates=self.candidates,
                growth=self.growth,
                knowledge=self.knowledge,
                run_id=growth_input.run_id,
            )
            engine = KnowledgeGrowthEngine(plane, router=router, model=self.model,
                                           provider=provider, models=models)
            return engine.grow(growth_input, existing=self.existing_context(growth_input.text, growth_input.source_ref))
        except Exception as exc:
            return GrowthOutcome(ok=False, ran=False, error=f"{type(exc).__name__}: {exc}")

    def from_conversation(
        self,
        *,
        thread_id: str,
        run_id: str,
        user_text: str,
        assistant_text: str,
        knowledge_basis: Optional[list[dict[str, Any]]] = None,
        provider: Optional[str] = None,
    ) -> GrowthOutcome:
        """A completed turn.

        GROWTH-PROVIDER-BIND-001 (Owner 2026-10-30): `provider` is the provider that
        answered the turn. Growth walks only its chain and never moves to another one.

        WORLD-001E.2: idempotent per run_id under the run lock. The background job
        can retry a run_id after a crash, and a second extraction would duplicate concepts.
        """
        if not self.conversation_enabled:
            return GrowthOutcome(ran=False, no_change_reason="conversation growth is switched off")
        with self._lock_for_run(run_id):
            existing = self.growth.for_run(self.ref, run_id)
            # TRACK-A A3: a partial event (the pass raised mid-apply) is not
            # "already grown". Extraction runs again; A1 makes re-apply idempotent.
            if existing is not None and not existing.metadata.get("partial"):
                return GrowthOutcome(
                    ok=True,
                    ran=False,
                    delta=GrowthDelta(),
                    event=existing,
                    created=[],
                    already_grown=True,
                    no_change_reason=f"already grown for run_id={run_id} (event {existing.id})",
                )
            basis = knowledge_basis or []
            return self.run(
                GrowthInput(
                    origin=GrowthOrigin.CONVERSATION,
                    reference=thread_id,
                    run_id=run_id,
                    text=f"USER: {user_text}\n\nSAI: {assistant_text}",
                    source_ref=None,
                    metadata={
                        "knowledge_basis": basis,
                        "source_material": [m.to_dict() for m in self.source_material(basis)],
                    },
                ),
                provider=provider,
            )

    def source_material(self, basis: list[dict[str, Any]]) -> list[SourceMaterial]:
        """KNOWLEDGE-TRUST-002: what this turn's sources actually contained.

        A link read in the chat is given by its text (resolved by content
        hash through `material_resolver`); a title-only video by its title and
        channel and nothing else; retrieved Workspace Knowledge by the excerpt
        retrieval returned. Growth still never reads a page as an activated
        source. The material is only what claims are checked against.
        """
        out: list[SourceMaterial] = []
        for b in basis:
            ref = b.get("source_id")
            if not ref:
                continue
            if b.get("attachment"):
                text = (self.attachment_resolver(b) if self.attachment_resolver else None) or ""
                # RUNTIME-CHAT-003C: an image's OCR stays MODEL_DERIVED text; its
                # description is an interpretation that grounds nothing.
                kind = {"ocr": "image_ocr", "vision_description": "vision_description"}.get(
                    str(b.get("representation") or ""), "file")
            elif b.get("read_now"):
                if b.get("read_status") == "READ":
                    text = (self.material_resolver(b.get("content_hash")) if self.material_resolver else None) or ""
                    kind = "youtube" if str(ref).startswith("youtube:") else "web"
                elif b.get("read_status") == "METADATA_ONLY":
                    text = f"title: {b.get('title') or ''}\nchannel: {b.get('channel') or ''}"
                    kind = "youtube_metadata"
                else:
                    continue
            elif b.get("alias_only") or b.get("discovery_only"):
                # OQ-034.3 / ADR-071 C3: an alias or a query rewrite found the Source,
                # not this segment's relevance; it may have informed the answer but grounds nothing.
                continue
            else:
                text, kind = str(b.get("excerpt") or ""), "workspace"
            if text.strip():
                page = b.get("page") if b.get("attachment") else None
                snapshot = {
                    "attachment_id": b.get("attachment_id"), "snapshot_version": b.get("snapshot_version"),
                    "text_hash": b.get("text_hash"), "representation": b.get("representation") or "text",
                } if b.get("attachment") else None
                out.append(SourceMaterial(id=f"M{len(out) + 1}", ref=str(ref), title=str(b.get("title") or ""),
                                          authority=str(b.get("authority") or "UNKNOWN"), kind=kind, text=text,
                                          page=page if isinstance(page, int) else None, snapshot=snapshot,
                                          segments=tuple(b.get("segments") or ())))
        return bounded_materials(out)

    def from_activated_source(
        self,
        *,
        run_id: str,
        text: str,
        source_ref: Optional[str],
        title: Optional[str] = None,
        authority: Optional[str] = None,
        source_origin: Optional[str] = None,
        grant: Optional[dict[str, Any]] = None,
        router: Any = None,
    ) -> GrowthOutcome:
        """A source a human explicitly activated.

        Only the auto growth queue calls this (ADR-129). `grant` names the provider and the chain
        growth is bound to, and `router` checks the standing grant before every request. Without a
        provider or a model nothing is sent (no_change_reason "grant_missing"): it never falls to the
        normal KNOWLEDGE_EXTRACTION routing or to mock.

        `source_ref` is provider:external_id, the independence boundary: two
        transcript variants of one video share it and count as one witness.

        LIVING-003-LIVE-003B: idempotent per run_id under the run lock. A run_id
        with a recorded GrowthEvent returns that event with no second model call.
        """
        provider = (grant or {}).get("provider")
        models = grant_models(grant) if grant else []
        with self._lock_for_run(run_id):
            existing = self.growth.for_run(self.ref, run_id)
            # TRACK-A A3: a partial event (the pass raised mid-apply) is not
            # "already grown". Extraction runs again; A1 makes re-apply idempotent.
            if existing is not None and not existing.metadata.get("partial"):
                return GrowthOutcome(
                    ok=True,
                    ran=False,
                    delta=GrowthDelta(),
                    event=existing,
                    created=[],
                    already_grown=True,
                    no_change_reason=f"already grown for run_id={run_id} (event {existing.id})",
                )
            if not provider or not models:
                return GrowthOutcome(ok=True, ran=False, no_change_reason=GRANT_MISSING)
            outcome = self.run(
                GrowthInput(
                    origin=GrowthOrigin.ACTIVATED_SOURCE,
                    reference=run_id,
                    run_id=run_id,
                    text=text,
                    source_ref=source_ref,
                    source_authority=authority,
                    source_origin=source_origin,
                    title=title,
                ),
                provider=provider,
                models=models,
                router=router,
            )
            # WORLD-001B: domain signals come from this pass's CONCEPT candidates, with no
            # extra model call and no rescan of the source text.
            if self.domain_formation is not None:
                self.domain_formation.evaluate_source_growth(outcome, source_ref=source_ref, run_id=run_id)
            return outcome

    def existing_context(self, request_text: str, source_ref: Optional[str] = None) -> list[dict[str, Any]]:
        """What the extractor is shown so it can say "already have this": the concepts this document grew before,
        then candidates that match the text, then activated concepts."""
        found = self._grown_from(source_ref) if source_ref else []
        for hit in retrieve_candidates(
            request_text=request_text,
            owner=self.ref,
            store=self.candidates,
            limit=MAX_EXISTING_CONTEXT,
            min_score=DEDUP_MIN_SCORE,
        ):
            stored = self.candidates.get(hit.id)
            if stored is not None and stored.id not in {c.id for c in found}:
                found.append(stored)
        rows = [{"id": c.id, "label": f"{c.title} ({c.status})", "name": c.title,
                 "aliases": list(c.payload.get("aliases") or [])} for c in found]

        if self.knowledge is not None:
            for bundle in self.knowledge.list_bundles(scope_id=self.ref.workspace_id):
                for concept in bundle.concepts:
                    rows.append({"id": concept.id, "label": concept.canonical_name,
                                 "name": concept.canonical_name, "aliases": list(concept.aliases)})
                    if len(rows) >= MAX_EXISTING_CONTEXT:
                        return rows[:MAX_EXISTING_CONTEXT]
        return rows[:MAX_EXISTING_CONTEXT]

    def _grown_from(self, source_ref: str) -> list[Any]:
        resolver = self._resolver()
        key = resolver.key(source_ref)
        return [c for c in self.candidates.list(owner=self.ref, kind=CandidateKind.CONCEPT, limit=100_000)
                if c.status != REJECTED_STATUS and not (c.metadata or {}).get("merged_into")
                and key in resolver.candidate_refs(c)]

    def known_concepts(self) -> dict[str, str]:
        """id -> label of every concept a highlight may be filed under:
        unrejected CONCEPT candidates, then activated Knowledge concepts."""
        out = {c.id: str(c.title) for c in self.candidates.list(owner=self.ref, kind=CandidateKind.CONCEPT,
                                                                limit=100_000)
               if c.status != REJECTED_STATUS}
        if self.knowledge is not None:
            for bundle in self.knowledge.list_bundles(scope_id=self.ref.workspace_id):
                for concept in bundle.concepts:
                    out.setdefault(concept.id, concept.canonical_name)
        return out

    def recall(self, request_text: str) -> list[RecalledCandidate]:
        return retrieve_candidates(
            request_text=request_text, owner=self.ref, store=self.candidates
        )

    def universe(self) -> PersonalUniverse:
        return PersonalUniverse.resolve(self.ref)

    def recent_events(self, limit: int = 20) -> list[dict[str, Any]]:
        return [e.to_safe_dict() for e in self.growth.list(owner=self.ref, limit=limit)]

    def totals(self) -> dict[str, int]:
        return self.growth.total_for(self.ref).model_dump(mode="json")

    def list_candidates(
        self, *, status: Optional[str] = None, kind: Optional[str] = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        """Raw candidate rows (including REINFORCEMENT bookkeeping).

        Prefer `list_knowledge_nodes` for anything a person sees as Emerging
        Knowledge. Reinforcement records are not Knowledge objects.
        """
        kind_enum = CandidateKind(kind) if kind else None
        return [
            c.to_safe_dict()
            for c in self.candidates.list(
                owner=self.ref, kind=kind_enum, status=status, limit=limit
            )
        ]

    def list_knowledge_nodes(
        self, *, status: Optional[str] = None, limit: int = UNIVERSE_LIMIT
    ) -> list[dict[str, Any]]:
        """Projected Personal Universe: the newest `limit` durable objects, REJECTED excluded,
        each with its lifecycle (PROVISIONAL or CONFIRMED) and placement.
        REINFORCEMENT and other growth-event records never become nodes.
        """
        rows = self.candidates.list(owner=self.ref, status=status, limit=100_000)
        live = [c for c in rows if not (c.metadata or {}).get("merged_into")]
        nodes = project_knowledge_nodes(live)[:limit]
        resolver, by_id = self._resolver(), {c.id: c for c in live}
        for node in nodes:
            if node.get("id") in by_id:
                node["independent_source_count"] = len(resolver.candidate_refs(by_id[node["id"]]))
        return nodes

    def _resolver(self) -> KeyResolver:
        return self.key_resolver() if self.key_resolver is not None else KeyResolver()

    def get_candidate(self, candidate_id: str) -> Optional[dict[str, Any]]:
        candidate = self.candidates.resolve(candidate_id)
        if candidate is None or not candidate.owner.matches(self.ref):
            return None
        peers = list(self.candidates.list(owner=self.ref, limit=2000))
        if is_knowledge_node(candidate):
            node = project_knowledge_node(candidate, all_candidates=peers)
            # LIB-IDEAL-004: versions of one document and an old folder ref count once.
            node["independent_source_count"] = len(self._resolver().candidate_refs(candidate))
            return node
        data = candidate.to_safe_dict()
        data["title"] = project_knowledge_node(candidate, all_candidates=peers)["title"]
        data["display_title"] = data["title"]
        data["governable"] = False
        data["growth_history"] = []
        return data

    def confirm(
        self, candidate_id: str, *, by: str = "user", expected_revision: Optional[int] = None
    ) -> dict[str, Any]:
        """LIVING-003-LIVE-002 rule 8: confirming is a `set_status` on the existing
        row. It writes no GrowthEvent and returns the same identity, now CONFIRMED."""
        self._assert_owned(candidate_id)
        self._assert_governable(candidate_id)
        # KNOWLEDGE-GOV-001: with expected_revision the person confirms exactly
        # the wording they were shown, not a newer edit from another tab.
        updated = approve_candidate(
            self.candidates, candidate_id, approved_by=by, expected_revision=expected_revision
        )
        return self._node(updated)

    def revise(
        self,
        candidate_id: str,
        *,
        fields: dict[str, Any],
        expected_revision: int,
        by: str = "user",
    ) -> dict[str, Any]:
        """KNOWLEDGE-GOV-001 Edit Before Confirm. A human rewording of an
        undecided candidate; never a confirmation and never a growth event."""
        self._assert_owned(candidate_id)
        self._assert_governable(candidate_id)
        updated, changed = revise_candidate(
            self.candidates, candidate_id, fields=fields, expected_revision=expected_revision, revised_by=by
        )
        view = self._node(updated)
        view["changed"] = changed
        return view

    def reject(self, candidate_id: str, *, by: str = "user", reason: str = "") -> dict[str, Any]:
        self._assert_owned(candidate_id)
        self._assert_governable(candidate_id)
        updated = reject_candidate(
            self.candidates, candidate_id, rejected_by=by, reason=reason
        )
        return self._node(updated)

    def _node(self, candidate: KnowledgeCandidate) -> dict[str, Any]:
        peers = list(self.candidates.list(owner=self.ref, limit=2000))
        node = project_knowledge_node(candidate, all_candidates=peers)
        node["independent_source_count"] = len(self._resolver().candidate_refs(candidate))
        return node

    def propose_concept(self, name: str) -> dict[str, Any]:
        """KNOWLEDGE-FILE-PICKER: the person's own "+ New concept" in the
        file-under picker. A human action the HTTP layer calls, never the
        model. One CANDIDATE per name: the same name again (any case, any
        spacing) returns the row that exists, unless it was rejected."""
        text = " ".join(str(name or "").split())
        if not text or len(text) > 120:
            raise ValueError("canonical_name must be 1 to 120 characters")
        key = text.casefold()
        with self._claims_lock:
            for c in self.candidates.list(owner=self.ref, kind=CandidateKind.CONCEPT, limit=100_000):
                if c.status != REJECTED_STATUS and " ".join(str(c.payload.get("canonical_name") or c.title).split()).casefold() == key:
                    return {"candidate": self.get_candidate(c.id), "existing": True}
            concept = Concept(id=f"concept.{_slug(text)}", canonical_name=text, status="CANDIDATE")
            found = self.candidates.append(KnowledgeCandidate(
                kind=CandidateKind.CONCEPT, owner=self.ref, title=text, payload=concept.model_dump(mode="json"),
                provenance={"origin": "EXPLICIT_USER_PROPOSAL", "actor": "user", "at": _utcnow()},
            ))
        return {"candidate": self.get_candidate(found.id), "existing": False}

    def _assert_owned(self, candidate_id: str) -> None:
        candidate = self.candidates.get(candidate_id)
        if candidate is None:
            raise KeyError(candidate_id)
        if not candidate.owner.matches(self.ref):
            raise KeyError(candidate_id)

    def _assert_governable(self, candidate_id: str) -> None:
        candidate = self.candidates.get(candidate_id)
        if candidate is None or not is_knowledge_node(candidate):
            raise KeyError(candidate_id)


__all__ = ["GrowthService", "growth_enabled_from_config", "MAX_EXISTING_CONTEXT"]

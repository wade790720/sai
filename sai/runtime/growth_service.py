"""Live Knowledge Growth, switched by `growth.enabled` in config/sai.yaml.

`run()` is the only entry to a growth pass.
"""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable, Container, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from sai.cognition.candidates import (
    CandidateKind,
    KnowledgeCandidate,
    KnowledgeCandidateStore,
    approve_candidate,
    reject_candidate,
    revise_candidate,
)
from sai.cognition.capabilities import CognitivePlane, _slug
from sai.cognition.grounding import SourceMaterial, bounded_materials
from sai.cognition.growth import GrowthDelta, GrowthEventStore
from sai.cognition.growth_engine import (
    ANSWER_SEPARATOR,
    GrowthInput,
    GrowthOrigin,
    GrowthOutcome,
    KnowledgeGrowthEngine,
    build_extraction_prompt,
    independence_key,
)
from sai.cognition.projection import (
    CandidateLike,
    display_title,
    is_knowledge_node,
    project_knowledge_node,
    project_knowledge_nodes,
)
from sai.cognition.universe import PersonalUniverse, UniverseRef
from sai.knowledge.concept_key import concept_key
from sai.knowledge.independence import KeyResolver
from sai.knowledge.job_requests import grant_models
from sai.knowledge.models import Concept
from sai.knowledge.requests_in_use import PromptInUse
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.paths import CONFIG_READ_ERRORS, load_sai_config
from sai.runtime import growth_parts
from sai.runtime.candidate_recall import (
    DEDUP_MIN_SCORE,
    RecalledCandidate,
    retrieve_candidates,
)
from sai.runtime.domain_formation import DomainFormationService
from sai.vocabulary import REJECTED_STATUS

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
    def __init__(
        self,
        *,
        workspace_id: str,
        candidates: KnowledgeCandidateStore | None = None,
        growth: GrowthEventStore | None = None,
        knowledge: WorkspaceKnowledgeStore | None = None,
        router: Any = None,
        enabled: bool | None = None,
        persist: bool = False,
        model: str | None = None,
        domain_formation: DomainFormationService | None = None,
        conversation_enabled: bool | None = None,
    ) -> None:
        self.ref = UniverseRef.for_workspace(workspace_id)
        self.candidates = (
            candidates if candidates is not None else KnowledgeCandidateStore(persist=persist)
        )
        self.growth = growth if growth is not None else GrowthEventStore(persist=persist)
        self.knowledge = knowledge
        self.router = router
        # LIB-IDEAL-004: builds a KeyResolver over this Workspace's sources, set by SaiCore.
        self.key_resolver: Callable[[], KeyResolver] | None = None
        self.withdrawn: Callable[[str], set[str]] = lambda _workspace_id: set()
        #: The ids of the sources the person took away (Library.all_taken_away), set by SaiCore.
        self.taken_away: Callable[[], set[str]] = set
        #: Of these rows, those a model may read, as it may read them (PersonalOnly.for_models). The second argument tells
        #: what only sources the person took away gave.
        self.told: Callable[[list[Any], Callable[[Any], bool]], list[Any]] = lambda rows, only_gone: [
            row for row in rows if not only_gone(row)
        ]
        #: The concepts the person made theirs, by row id (PersonalOnly.own).
        self.own: Callable[[], Container[str]] = set
        self.model = model
        self.domain_formation = domain_formation
        # KNOWLEDGE-TRUST-002: maps a content_hash to the text a turn read (Read-Now store).
        # None: only excerpts in the basis are material.
        self.material_resolver: Callable[[str | None], str | None] | None = None
        # RUNTIME-CHAT-003B: maps an attachment basis row to the excerpt text shown.
        self.attachment_resolver: Callable[[dict[str, Any]], str | None] | None = None
        self.enabled = growth_enabled_from_config() if enabled is None else bool(enabled)
        self.conversation_enabled = (
            conversation_growth_enabled_from_config() if conversation_enabled is None else bool(conversation_enabled)
        )
        # LIVING-003-LIVE-003B, AUDIT-010: one pass per run_id covers check, extract and record.
        # The lock is held only to mark a run in flight, never across the model call. One process only.
        self._runs_in_flight: set[str] = set()
        self._run_done = threading.Condition()
        self._claims_lock = threading.Lock()  # OQ-028: one row per explicit proposal

    @contextmanager
    def _one_pass_for_run(self, run_id: str) -> Iterator[None]:
        """A second call for the same run_id waits here; a call for any other run does not."""
        with self._run_done:
            while run_id in self._runs_in_flight:
                self._run_done.wait()
            self._runs_in_flight.add(run_id)
        try:
            yield
        finally:
            with self._run_done:
                self._runs_in_flight.discard(run_id)
                self._run_done.notify_all()

    def run(
        self,
        growth_input: GrowthInput,
        *,
        provider: str | None = None,
        models: list[str] | None = None,
        router: Any = None,
    ) -> GrowthOutcome:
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

            def existing() -> list[dict[str, Any]]:
                return self.existing_context(growth_input.text, growth_input.source_ref)

            def prompt() -> str:
                gone = self.withdrawn(self.ref.workspace_id)
                shown = [m for m in growth_input.metadata.get("source_material") or [] if m.get("ref") not in gone]
                metadata = {**growth_input.metadata, "source_material": shown}
                return build_extraction_prompt(replace(growth_input, metadata=metadata), existing())

            asking = PromptInUse(router, lambda: self.withdrawn(self.ref.workspace_id), prompt)
            engine = KnowledgeGrowthEngine(plane, router=asking, model=self.model, provider=provider, models=models)
            return engine.grow(growth_input, existing=existing())
        except Exception as exc:
            return GrowthOutcome(ok=False, ran=False, error=f"{type(exc).__name__}: {exc}")

    def from_conversation(
        self,
        *,
        thread_id: str,
        run_id: str,
        user_text: str,
        assistant_text: str,
        knowledge_basis: list[dict[str, Any]] | None = None,
        provider: str | None = None,
    ) -> GrowthOutcome:
        """A completed turn.

        GROWTH-PROVIDER-BIND-001 (Owner 2026-10-30): `provider` is the provider that
        answered the turn. Growth walks only its chain and never moves to another one.

        WORLD-001E.2: idempotent per run_id, one pass at a time. The background job
        can retry a run_id after a crash, and a second extraction would duplicate concepts.
        """
        if not self.conversation_enabled:
            return GrowthOutcome(ran=False, no_change_reason="conversation growth is switched off")
        with self._one_pass_for_run(run_id):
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
                    text=f"USER: {user_text}{ANSWER_SEPARATOR}{assistant_text}",
                    said_chars=len(f"USER: {user_text}"),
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
        source_ref: str | None,
        title: str | None = None,
        authority: str | None = None,
        source_origin: str | None = None,
        grant: dict[str, Any] | None = None,
        router: Any = None,
    ) -> GrowthOutcome:
        """A source a human explicitly activated.

        Only the auto growth queue calls this (ADR-129). `grant` names the provider and the chain
        growth is bound to, and `router` checks the standing grant before every request. Without a
        provider or a model nothing is sent (no_change_reason "grant_missing"): it never falls to the
        normal KNOWLEDGE_EXTRACTION routing or to mock.

        `source_ref` is provider:external_id, the independence boundary: two
        transcript variants of one video share it and count as one witness.

        LIVING-003-LIVE-003B: idempotent per run_id, one pass at a time. A run_id
        with a recorded GrowthEvent returns that event with no second model call.
        """
        provider = (grant or {}).get("provider")
        models = grant_models(grant) if grant else []
        with self._one_pass_for_run(run_id):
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

    def from_read_source(
        self, reading: growth_parts.Reading, *, run_id: str, source_ref: str, title: str | None
    ) -> GrowthOutcome:
        """The concepts of a long source that growth_parts.read has read. No model call. The caller asks once per
        reading; a second time finds the rows of the first one."""
        resolver, only_gone, key = self._resolver(), self._only_gone(), independence_key(source_ref) or run_id
        bundles = self.knowledge.list_bundles(scope_id=self.ref.workspace_id) if self.knowledge is not None else []
        known = {
            concept_key(name)
            for bundle in bundles
            for concept in bundle.concepts
            if not only_gone(resolver.keys(concept.source_refs))
            for name in [concept.canonical_name, *concept.aliases]
        }
        with self._one_pass_for_run(run_id):
            plane = CognitivePlane(
                self.ref, candidates=self.candidates, growth=self.growth, knowledge=self.knowledge, run_id=run_id
            )
            outcome = growth_parts.propose(
                plane,
                reading,
                rows=self.candidates.list(owner=self.ref, kind=CandidateKind.CONCEPT, limit=100_000),
                refs_of=resolver.candidate_refs,
                known=known,
                given=growth_parts.places_taken(self.growth.list(owner=self.ref, limit=100_000), run_id),
                source_ref=key,
                run_id=run_id,
                title=title,
            )
            if self.domain_formation is not None:
                self.domain_formation.evaluate_source_growth(outcome, source_ref=source_ref, run_id=run_id)
            return outcome

    def existing_context(self, request_text: str, source_ref: str | None = None) -> list[dict[str, Any]]:
        """What the extractor is shown so it can say "already have this": the concepts this document grew before,
        then candidates that match the text, then activated concepts. Not one that only sources the person took away
        gave: its name is about their content."""
        only_gone, resolver = self._only_gone(), self._resolver()
        by_id = {c.id: c for c in self._for_models()}
        found = [by_id[c.id] for c in self._grown_from(source_ref) if c.id in by_id] if source_ref else []
        for hit in retrieve_candidates(
            request_text=request_text,
            owner=self.ref,
            store=self.candidates,
            limit=MAX_EXISTING_CONTEXT,
            min_score=DEDUP_MIN_SCORE,
            rows=list(by_id.values()),
        ):
            if hit.id not in {c.id for c in found}:
                found.append(by_id[hit.id])
        rows = [{"id": c.id, "label": f"{c.title} ({c.status})", "name": c.title,
                 "aliases": list(c.payload.get("aliases") or [])} for c in found]

        if self.knowledge is not None:
            for bundle in self.knowledge.list_bundles(scope_id=self.ref.workspace_id):
                for concept in bundle.concepts:
                    if only_gone(resolver.keys(concept.source_refs)):
                        continue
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

    def _only_gone(self) -> Callable[[list[str]], bool]:
        """Whether these source refs all belong to sources the person took away."""
        gone = self.withdrawn(self.ref.workspace_id)
        return lambda refs: bool(refs) and gone.issuperset(refs)

    def _given_by_gone(self) -> Callable[[Any], bool]:
        """Whether only sources the person took away gave this concept. It names its document, so a document that is in
        use counts only when a version in use gave the concept: the growth events tell which versions did."""
        gone, out, resolver = self.withdrawn(self.ref.workspace_id), self.taken_away(), self._resolver()
        runs: dict[str, set[str]] = {}
        for event in self.growth.list(owner=self.ref, limit=100_000) if out else ():
            for cid in event.candidate_ids if event.run_id else ():
                runs.setdefault(cid, set()).add(str(event.run_id))

        def left_out(candidate: Any) -> bool:
            versions: dict[str | None, set[str]] = {}
            for run in runs.get(candidate.id, set()) | {str(candidate.run_id or "")} if out else ():
                sid = f"source.ingest.{run}"
                versions.setdefault(resolver.source_key(sid), set()).add(sid)
            refs = resolver.candidate_refs(candidate)
            return bool(refs) and all(ref in gone or (ref in versions and versions[ref] <= out) for ref in refs)

        return left_out

    def only_taken_away(self) -> Callable[[Any], bool]:
        """Whether nothing but sources the person took away stands behind this concept. One that the person made theirs
        stays, whatever became of its sources."""
        given_by_gone, own = self._given_by_gone(), self.own()
        return lambda candidate: candidate.id not in own and given_by_gone(candidate)

    def _for_models(self) -> list[Any]:
        return self.told(self.candidates.list(owner=self.ref, limit=sys.maxsize), self._given_by_gone())

    def concepts_taken_away(self) -> set[str]:
        """The ids of the concepts that only sources the person took away gave (`only_taken_away`)."""
        left_out = self.only_taken_away()
        concepts = self.candidates.list(owner=self.ref, kind=CandidateKind.CONCEPT, limit=100_000)
        return {concept.id for concept in concepts if left_out(concept)}

    def recall(self, request_text: str) -> list[RecalledCandidate]:
        """What the chat prompt gets."""
        return retrieve_candidates(
            request_text=request_text,
            owner=self.ref,
            store=self.candidates,
            rows=self._for_models(),
        )

    def universe(self) -> PersonalUniverse:
        return PersonalUniverse.resolve(self.ref)

    def recent_events(self, limit: int = 20) -> list[dict[str, Any]]:
        return [e.to_safe_dict() for e in self.growth.list(owner=self.ref, limit=limit)]

    def totals(self) -> dict[str, int]:
        return self.growth.total_for(self.ref).model_dump(mode="json")

    def list_knowledge_nodes(self, *, status: str | None = None, limit: int = UNIVERSE_LIMIT) -> list[dict[str, Any]]:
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

    def get_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        candidate = self.candidates.resolve(candidate_id)
        if candidate is None or not candidate.owner.matches(self.ref):
            return None
        if is_knowledge_node(candidate):
            return self._node(candidate)
        data = candidate.to_safe_dict()
        data["title"] = display_title(candidate)
        data["display_title"] = data["title"]
        data["governable"] = False
        data["growth_history"] = []
        return data

    def confirm(self, candidate_id: str, *, by: str = "user", expected_revision: int | None = None) -> dict[str, Any]:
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
        peers: list[CandidateLike] = list(self.candidates.list(owner=self.ref, limit=sys.maxsize))
        node = project_knowledge_node(candidate, all_candidates=peers)
        # LIB-IDEAL-004: versions of one document and an old folder ref count once.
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
                    self.candidates.proposed_again(c.id, text)
                    return {"candidate": self.get_candidate(c.id), "existing": True}
            concept = Concept(id=f"concept.{_slug(text)}", canonical_name=text, status="CANDIDATE")
            found = self.candidates.append(KnowledgeCandidate(
                kind=CandidateKind.CONCEPT, owner=self.ref, title=text, payload=concept.model_dump(mode="json"),
                provenance={"origin": "EXPLICIT_USER_PROPOSAL", "actor": "user", "at": _utcnow()},
            ))
            self.candidates.proposed_again(found.id, text)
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


__all__ = ["MAX_EXISTING_CONTEXT", "GrowthService", "growth_enabled_from_config"]

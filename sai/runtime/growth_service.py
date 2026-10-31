"""Where Live Knowledge Growth is switched on, and where it is contained.

One object owns the candidate store, the growth store, the plane factory and
the engine, so `SaiCore` gains a field rather than a subsystem. Every entry
point goes through `run()`, which is the only place that decides whether a
growth pass happens at all.

FAILURE IS CONTAINED HERE
-------------------------
A growth pass runs after the person already has their answer. If extraction
breaks, the answer is still correct and still theirs; losing it because
cognition fell over would be the worst trade in the product. So `run()`
catches everything and reports, and the two callers — a conversation turn and
a source activation — treat a failed pass as a footnote rather than an error.

THE SWITCH
----------
`growth.enabled` in config/sai.yaml. Real-usage quality is unknown until it
has been used, and the person needs to be able to stop automatic growth
without stopping Sai.
"""

from __future__ import annotations

import hashlib
import threading
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from sai.cognition.candidates import (
    CLAIM_SCHEMA_VERSION,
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
from sai.paths import load_sai_config
from sai.vocabulary import REJECTED_STATUS
from sai.runtime.candidate_recall import (
    DEDUP_MIN_SCORE,
    RecalledCandidate,
    retrieve_candidates,
)

#: LIB-ACTIVATE-GROWTH-GRANT-001: why an activated source was not grown when no Owner grant paid for it.
GRANT_MISSING = "grant_missing"

#: How much existing material the extractor is shown so it can reuse an id
#: instead of inventing a second spelling.
MAX_EXISTING_CONTEXT = 24


def growth_enabled_from_config() -> bool:
    """Default ON for the current single-user mode, OFF the moment it is set.

    A missing key means "not configured", and the product is in real-usage
    mode where growth is the point — so the default is on. Turning it off is
    one line in config/sai.yaml.
    """
    try:
        config = load_sai_config() or {}
    except Exception:  # noqa: BLE001 — an unreadable config must not break startup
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
    except Exception:  # noqa: BLE001 — an unreadable config must not break startup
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
        # WORLD-001B: optional — None means "no domain formation wired in
        # yet", identical in spirit to self.knowledge/self.growth being
        # optional above (behaviour-identical to pre-WORLD-001B for any
        # existing caller that does not pass one).
        self.domain_formation = domain_formation
        # KNOWLEDGE-TRUST-002: content_hash -> the text a turn actually read
        # (Read-Now store). None: only excerpts in the basis are material.
        self.material_resolver: Optional[Callable[[Optional[str]], Optional[str]]] = None
        # RUNTIME-CHAT-003B: attachment basis row -> the excerpt text shown.
        self.attachment_resolver: Optional[Callable[[dict[str, Any]], Optional[str]]] = None
        self.enabled = growth_enabled_from_config() if enabled is None else bool(enabled)
        self.conversation_enabled = (
            conversation_growth_enabled_from_config() if conversation_enabled is None else bool(conversation_enabled)
        )
        # LIVING-003-LIVE-003B, then AUDIT-010: the lock covers the whole
        # "already grown? -> maybe extract -> record" sequence. A fixed stripe
        # table (same idea as turns.turn_lock) so the table cannot grow with
        # every run_id. Two different run ids that land on one stripe wait;
        # the same run_id always takes the same stripe. One process only.
        self._run_locks = [threading.Lock() for _ in range(64)]
        self._claims_lock = threading.Lock()  # OQ-028: one row per explicit proposal

    def _lock_for_run(self, run_id: str) -> threading.Lock:
        digest = hashlib.sha256(run_id.encode()).digest()
        return self._run_locks[digest[0] % len(self._run_locks)]

    # -- passes -------------------------------------------------------------

    def run(self, growth_input: GrowthInput, *, provider: Optional[str] = None,
            models: Optional[list[str]] = None) -> GrowthOutcome:
        """The only way a growth pass happens. Never raises.

        GROWTH-PROVIDER-BIND-001: `provider` binds the pass to that provider's model
        chain (`models`, else its own chain). None keeps the normal extraction routing.
        """
        if not self.enabled:
            return GrowthOutcome(ran=False, no_change_reason="growth is switched off")
        if self.router is None:
            return GrowthOutcome(ran=False, no_change_reason="no model router available")
        try:
            plane = CognitivePlane(
                self.ref,
                candidates=self.candidates,
                growth=self.growth,
                knowledge=self.knowledge,
                run_id=growth_input.run_id,
            )
            engine = KnowledgeGrowthEngine(plane, router=self.router, model=self.model,
                                           provider=provider, models=models)
            return engine.grow(growth_input, existing=self.existing_context(growth_input.text))
        except Exception as exc:  # noqa: BLE001 — the caller's flow must survive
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

        Both halves are given to the extractor because a durable idea is
        usually in the exchange rather than in either message: the person
        states a constraint and Sai names the principle behind it.

        WORLD-001E.2: structurally idempotent per run_id, same discipline
        from_activated_source() already had (LIVING-003-LIVE-003B) — a real
        gap this ticket found: until now, only the source-activation path
        checked "already grown for this run_id" before extracting again.
        Under purely synchronous single-call operation that gap was inert
        (each chat turn gets a fresh run_id), but WORLD-001E.2's background
        job can legitimately retry/resume the SAME run_id after a crash or
        a downstream phase failure, and without this check a retry would
        re-run extraction and could create a second, duplicate Knowledge
        concept for the same turn. Same per-run_id lock as the source path,
        so two callers racing on the same run_id cannot both pass the check
        before either has written (single-process only — see the lock's own
        docstring in __init__).
        """
        if not self.conversation_enabled:
            return GrowthOutcome(ran=False, no_change_reason="conversation growth is switched off")
        with self._lock_for_run(run_id):
            existing = self.growth.for_run(self.ref, run_id)
            # TRACK-A A3: a partial event (the pass raised mid-apply) is not
            # "already grown" — extraction runs again; A1 makes re-apply idempotent.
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
        source — the material is only what claims are checked against.
        """
        out: list[SourceMaterial] = []
        for b in basis:
            ref = b.get("source_id")
            if not ref:
                continue
            if b.get("attachment"):
                # The exact excerpt the answer saw, re-read from the immutable
                # snapshot. Gone (or tampered) -> no material -> nothing grounded.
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
                                          page=page if isinstance(page, int) else None, snapshot=snapshot))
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
    ) -> GrowthOutcome:
        """A source a human explicitly activated.

        LIB-ACTIVATE-GROWTH-GRANT-001 (ADR-087): activated-source growth is a library call. With
        a grant, growth binds to the grant's provider and the chain it lists. Without one (no
        grant, or a grant that names no provider or no model), growth is SKIPPED with
        no_change_reason "grant_missing": nothing is sent, and it never falls to the normal
        KNOWLEDGE_EXTRACTION routing or to mock. The activation itself is unaffected.

        `source_ref` is provider:external_id — the independence boundary. Two
        transcript variants of one video share it, so nothing downstream can
        count them as two agreeing witnesses. Two ingestion RUNS of the same
        video (different `run_id`) are still legitimate, separately
        activatable artifacts — that identity question is `source_ref`'s,
        not this method's.

        LIVING-003-LIVE-003B: structurally idempotent per run_id. One
        successful pass durably writes a GrowthEvent (`record_growth` only
        fires when the delta it closes is non-empty); every call after that
        for the SAME run_id returns that event back — same run_id, model
        or not, is skipped — without a second model call, second proposal,
        or second write. The whole check-then-act sequence runs under a
        per-run_id lock, so two activations racing on the same run_id cannot
        both pass the check before either has written (single-process only —
        see the lock's own docstring in `__init__`).

        A run with NO event yet is genuinely "not grown" — whether it was
        never activated, or a previous attempt failed before anything
        durable landed — and that is exactly the state a retry should be
        allowed to run again through this same, ordinary path.
        """
        provider = (grant or {}).get("provider")
        models = grant_models(grant) if grant else []
        with self._lock_for_run(run_id):
            existing = self.growth.for_run(self.ref, run_id)
            # TRACK-A A3: a partial event (the pass raised mid-apply) is not
            # "already grown" — extraction runs again; A1 makes re-apply idempotent.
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
            )
            # WORLD-001B: deterministic, zero-extra-model-call domain signals
            # from the CONCEPT candidates this pass just created — never a
            # rescan of the raw source text (see domain_formation.py's own
            # docstring). None means "not wired in" — a no-op, same as
            # self.knowledge being None elsewhere in this class.
            if self.domain_formation is not None:
                self.domain_formation.evaluate_source_growth(outcome, source_ref=source_ref, run_id=run_id)
            return outcome

    # -- reading ------------------------------------------------------------

    def existing_context(self, request_text: str) -> list[dict[str, str]]:
        """What the extractor is shown so it can say "already have this".

        Candidates first because they are the things most likely to be
        duplicated, then activated knowledge for the same reason.
        """
        rows: list[dict[str, str]] = []
        for candidate in retrieve_candidates(
            request_text=request_text,
            owner=self.ref,
            store=self.candidates,
            limit=MAX_EXISTING_CONTEXT,
            # Recall-biased: a near-match the extractor never sees becomes a
            # second spelling of an idea it already had.
            min_score=DEDUP_MIN_SCORE,
        ):
            payload_id = candidate.id
            rows.append({"id": payload_id, "label": f"{candidate.title} ({candidate.status})"})

        if self.knowledge is not None:
            for bundle in self.knowledge.list_bundles(scope_id=self.ref.workspace_id):
                for concept in bundle.concepts:
                    rows.append({"id": concept.id, "label": concept.canonical_name})
                    if len(rows) >= MAX_EXISTING_CONTEXT:
                        return rows[:MAX_EXISTING_CONTEXT]
        return rows[:MAX_EXISTING_CONTEXT]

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

    def _galaxy_ids(self) -> frozenset[str]:
        """Every galaxy this Universe actually has — seed and any future
        governed one. A Concept's `galaxy_id` is only ever honoured as
        placement (LIVING-003-LIVE-002) when it names one of these; anything
        else (unset, or a string that doesn't match a real galaxy) resolves
        to unassigned rather than being trusted at face value."""
        return frozenset(g.id for g in self.universe().galaxies)

    def recent_events(self, limit: int = 20) -> list[dict[str, Any]]:
        return [e.to_safe_dict() for e in self.growth.list(owner=self.ref, limit=limit)]

    def totals(self) -> dict[str, int]:
        return self.growth.total_for(self.ref).model_dump(mode="json")

    def list_candidates(
        self, *, status: Optional[str] = None, kind: Optional[str] = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        """Raw candidate rows (including REINFORCEMENT bookkeeping).

        Prefer `list_knowledge_nodes` for anything a person sees as Emerging
        Knowledge — reinforcement records are not Knowledge objects.
        """
        kind_enum = CandidateKind(kind) if kind else None
        return [
            c.to_safe_dict()
            for c in self.candidates.list(
                owner=self.ref, kind=kind_enum, status=status, limit=limit
            )
        ]

    def list_knowledge_nodes(
        self, *, status: Optional[str] = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        """Projected Personal Universe: durable objects only, REJECTED
        excluded, each carrying its lifecycle (PROVISIONAL / CONFIRMED) and
        placement — a confirmed object is the same row it always was, just
        read back after `set_status` moved it forward (see projection.py).

        REINFORCEMENT (and any other growth-event record) stays in the store
        and in GrowthDelta / GrowthEvent — it does not become a node.
        """
        rows = self.candidates.list(owner=self.ref, status=status, limit=limit)
        live = [c for c in rows if not (c.metadata or {}).get("merged_into")]
        nodes = project_knowledge_nodes(live, galaxy_ids=self._galaxy_ids())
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
            node = project_knowledge_node(
                candidate, all_candidates=peers, galaxy_ids=self._galaxy_ids()
            )
            # LIB-IDEAL-004: versions of one document and an old folder ref count once.
            node["independent_source_count"] = len(self._resolver().candidate_refs(candidate))
            return node
        # Growth-event records remain readable for diagnostics, but carry
        # governable=False so Confirm/Reject never attach to them in UI.
        data = candidate.to_safe_dict()
        data["title"] = project_knowledge_node(candidate, all_candidates=peers)["title"]
        data["display_title"] = data["title"]
        data["governable"] = False
        data["growth_history"] = []
        return data

    # -- human decisions ----------------------------------------------------
    #
    # Confirm and reject are NOT capabilities. They live here, on the service
    # the HTTP layer calls for a person, and `CognitivePlane` neither exposes
    # nor can reach them — the model cannot confirm its own proposal.

    def confirm(
        self, candidate_id: str, *, by: str = "user", expected_revision: Optional[int] = None
    ) -> dict[str, Any]:
        """Governance, not growth: `approve_candidate` is a `set_status` on
        the existing row (LIVING-003-LIVE-002 rule 8) — it touches no
        GrowthEvent and adds nothing to GrowthDelta. The returned dict is the
        same identity the candidate always had, now with lifecycle CONFIRMED."""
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
        """The projected node a governance response returns, with the same count get_candidate gives."""
        peers = list(self.candidates.list(owner=self.ref, limit=2000))
        node = project_knowledge_node(candidate, all_candidates=peers, galaxy_ids=self._galaxy_ids())
        node["independent_source_count"] = len(self._resolver().candidate_refs(candidate))
        return node

    @staticmethod
    def claim_key(workspace_id: str, research_run_id: str, claim_index: int, statement: str) -> str:
        """OQ-028 idempotency key: one proposal per Workspace, run, claim and
        (materially) the same wording."""
        from sai.cognition.candidates import claim_text_key

        raw = f"{workspace_id}|{research_run_id}|{claim_index}|{claim_text_key(statement)}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def find_claim(self, workspace_id: str, research_run_id: str, claim_index: int,
                   statement: str) -> Optional[KnowledgeCandidate]:
        """LIVING-004D / OQ-028: this exact proposal, unless it was rejected."""
        key = self.claim_key(workspace_id, research_run_id, claim_index, statement)
        for c in self.candidates.list(owner=self.ref, kind=CandidateKind.CLAIM, limit=100_000):
            if c.status != REJECTED_STATUS and (c.payload.get("proposal_receipt") or {}).get("idempotency_key") == key:
                return c
        return None

    def propose_claim(self, preview: dict[str, Any], *, workspace_id: str) -> dict[str, Any]:
        """LIVING-004D / OQ-028 (ADR-057). The person's explicit "Save as
        Knowledge Candidate" — like confirm/reject, a service method the HTTP
        layer calls for a person; CognitivePlane cannot reach it, so the model
        never makes one. `preview` is built server-side from the ResearchRun
        record (core.research_claim_preview). One CANDIDATE row per idempotency
        key, persisted before it is visible; a retry (also after a restart)
        returns that row. The evidence is a snapshot of the run as proposed —
        a later run never rewrites it (re-assessment would be a new proposal)."""
        rid, idx, text = preview["research_run_id"], preview["claim_index"], preview["wording"]
        key = self.claim_key(workspace_id, rid, idx, text)
        with self._claims_lock:
            found = self.find_claim(workspace_id, rid, idx, text)
            existing = found is not None
            if found is None:
                sources = preview["sources"]
                found = self.candidates.append(KnowledgeCandidate(
                    kind=CandidateKind.CLAIM, owner=self.ref, title=text, schema_version=CLAIM_SCHEMA_VERSION,
                    source_refs=[s["source_ref"] or s["content_hash"] for s in sources],
                    provenance=dict(preview["provenance"]),
                    payload={
                        "statement": text, "original_claim": preview["claim"], "research_run_id": rid,
                        "claim_index": idx, "evidence_status": preview["status"],
                        "evidence_scope": preview["evidence_scope"], "sources": sources,
                        "supporting": preview["supporting"], "challenging": preview["challenging"],
                        "context": preview["context"], "limitations": preview["limitations"],
                        "unresolved": preview["unresolved"], "relation_origin": "MODEL_DERIVED",
                        "external_verification": "NOT_PERFORMED", "confirmation_means": "USER_ADOPTION",
                        "consent": preview["consent"],
                        "proposal_receipt": {"action": "EXPLICIT_USER_PROPOSAL", "actor": "user",
                                             "actor_basis": "ALLOWED_ORIGIN_LOCAL_SEAM",
                                             "at": _utcnow(), "idempotency_key": key},
                    },
                ))
        return {"candidate": self.get_candidate(found.id), "existing": existing}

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
            # The same payload shape the plane proposes: a later rename (revise) re-validates it as a Concept.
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
            # Same discipline as every other scoped read in the runtime: a
            # foreign-universe object is invisible, not merely unauthorized.
            raise KeyError(candidate_id)

    def _assert_governable(self, candidate_id: str) -> None:
        """Confirm/Reject attach only to Knowledge objects, never to
        reinforcement / growth-event records."""
        candidate = self.candidates.get(candidate_id)
        if candidate is None or not is_knowledge_node(candidate):
            raise KeyError(candidate_id)


__all__ = ["GrowthService", "growth_enabled_from_config", "MAX_EXISTING_CONTEXT"]

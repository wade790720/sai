"""The cognitive plane: the only thing Sai is allowed to change (LIVING-001).

Sai may grow its knowledge and may not change the system that runs it. The
plane is an allow-list of six verbs, with no generic one:

1. `invoke()` resolves a capability name only through CAPABILITIES. A name
   that is not a key raises.
2. No verb touches a file path, a shell, git, a prompt, a provider config or
   a policy.
3. Every write goes to the candidate or growth store under
   `data/cognition/`. No capability takes a path.
4. Ownership is bound at construction. A payload that names another
   universe is rejected, not retargeted.
5. Everything written is a CANDIDATE. Approval is
   `candidates.approve_candidate`, which this class does not expose.

CONTROL_PLANE_CAPABILITIES names the absent verbs so a test can assert they
stay absent. Nothing reads it to grant anything.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from sai.cognition.candidates import (
    AUTO_CREATABLE_KINDS,
    REJECTED_STATUS,
    CandidateError,
    CandidateKind,
    KnowledgeCandidate,
    KnowledgeCandidateStore,
)
from sai.cognition.growth import GrowthDelta, GrowthEvent, GrowthEventStore
from sai.cognition.universe import PersonalUniverse, UniverseRef
from sai.knowledge.models import Concept, EvidenceStance, Relation, RelationType
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore


class CapabilityDenied(PermissionError):
    """Raised when the plane refuses a call or a write."""


class ProvenanceOrigin(str, Enum):
    """Where a proposed piece of knowledge came from.

    The first three are LIVING-001's coarse origins. The four below refine
    them (LIVING-003 §11). Only ASSISTANT_INFERENCE is barred from becoming
    Evidence.

        SOURCE       <- SOURCE_GROUNDED
        CONVERSATION <- USER_STATEMENT, PERSONAL_OBSERVATION
        INFERENCE    <- ASSISTANT_INFERENCE
    """

    SOURCE = "SOURCE"
    CONVERSATION = "CONVERSATION"
    INFERENCE = "INFERENCE"
    USER_STATEMENT = "USER_STATEMENT"
    PERSONAL_OBSERVATION = "PERSONAL_OBSERVATION"
    ASSISTANT_INFERENCE = "ASSISTANT_INFERENCE"
    SOURCE_GROUNDED = "SOURCE_GROUNDED"

    def coarse(self) -> ProvenanceOrigin:
        """The original three-value origin this refines."""
        return _COARSE_ORIGIN.get(self, self)


_COARSE_ORIGIN: dict[ProvenanceOrigin, ProvenanceOrigin] = {}


class CognitiveProvenance(BaseModel):
    """Where a proposed piece of knowledge came from. Required on every
    cognitive write."""

    model_config = ConfigDict(extra="forbid")

    origin: ProvenanceOrigin
    run_id: str | None = None
    source_refs: list[str] = Field(default_factory=list)
    envelope_id: str | None = None
    note: str | None = None
    #: KNOWLEDGE-TRUST-002: for a conversation item admitted as
    #: SOURCE_GROUNDED, the verbatim passage of the acquired material that
    #: supports it ("M1: ..."), checked by sai.cognition.grounding.
    support: str | None = None
    #: RUNTIME-CHAT-003B: where in the source that passage is ("page:2"), set
    #: only when the quote was verified on that page alone. None = file-level.
    locator: str | None = None
    #: RUNTIME-CHAT-003E, SOURCE_GROUNDED only: the authority of the grounding
    #: material (USER_SUPPLIED file text, MODEL_DERIVED image transcription,
    #: UNKNOWN web page). Carried, never upgraded by confirmation or recall.
    source_authority: str | None = None
    #: RUNTIME-CHAT-003E: what that material was ("file", "image_ocr", "web").
    #: A model's visual description is never one: it grounds nothing.
    representation: str | None = None
    #: The immutable snapshot the support quote was checked against
    #: ({attachment_id, snapshot_version, text_hash, representation}); keeps
    #: that snapshot from cleanup while this record exists. No text, no path.
    source_snapshot: dict[str, Any] | None = None
    #: SEMANTIC-EXTRACTION-001. Set only when this id is a segment the pass
    #: actually produced. A model-invented id is not stored.
    segment_id: str | None = None

    @model_validator(mode="after")
    def _must_point_somewhere(self) -> CognitiveProvenance:
        if not (self.run_id or self.source_refs or self.envelope_id):
            raise ValueError(
                "provenance must name at least one of run_id, source_refs, envelope_id"
            )
        return self


_COARSE_ORIGIN.update(
    {
        ProvenanceOrigin.SOURCE_GROUNDED: ProvenanceOrigin.SOURCE,
        ProvenanceOrigin.USER_STATEMENT: ProvenanceOrigin.CONVERSATION,
        ProvenanceOrigin.PERSONAL_OBSERVATION: ProvenanceOrigin.CONVERSATION,
        ProvenanceOrigin.ASSISTANT_INFERENCE: ProvenanceOrigin.INFERENCE,
    }
)


CAPABILITIES: dict[str, str] = {
    "knowledge.propose_concept": "propose_concept",
    "knowledge.propose_relation": "propose_relation",
    "knowledge.add_evidence": "add_evidence",
    "knowledge.strengthen": "strengthen",
    "universe.record_growth": "record_growth",
    "galaxy.propose_promotion": "propose_galaxy_promotion",
}

CONTROL_PLANE_CAPABILITIES = frozenset(
    {
        "system.write_file",
        "system.execute_shell",
        "system.read_file",
        "repo.edit",
        "repo.commit",
        "git.push",
        "prompt.edit_system_prompt",
        "model.configure_provider",
        "security.set_policy",
        "permissions.grant",
        "deploy.release",
        "runtime.configure",
        "architecture.modify",
    }
)


class CognitivePlane:
    """Bound to one universe for one run. Its GrowthDelta is what that run
    changed, so construct it per run, not per process."""

    def __init__(
        self,
        ref: UniverseRef | None = None,
        *,
        candidates: KnowledgeCandidateStore | None = None,
        growth: GrowthEventStore | None = None,
        knowledge: WorkspaceKnowledgeStore | None = None,
        run_id: str | None = None,
    ) -> None:
        ref = ref or UniverseRef.default()
        if not ref.consistent():
            raise CapabilityDenied(
                f"inconsistent universe ref: {ref.universe_id} does not belong to "
                f"{ref.workspace_id}"
            )
        self._ref = ref
        self._candidates = candidates if candidates is not None else KnowledgeCandidateStore()
        self._growth = growth if growth is not None else GrowthEventStore()
        self._knowledge = knowledge
        self._run_id = run_id
        self._delta = GrowthDelta()
        self._created_ids: list[str] = []
        self._counted_before: set[str] | None = None
        #: Rows this plane added. `_created_ids` also names known rows it met again.
        self.added_ids: set[str] = set()
        self._relation_keys: set[tuple[str, str, str]] = set()
        # TRACK-A A3: how the episode ended ({"partial": True, "error": ...}).
        # Plane state, never a model input, so record_growth keeps its signature.
        self.event_metadata: dict[str, Any] = {}

    @property
    def ref(self) -> UniverseRef:
        return self._ref

    @property
    def delta(self) -> GrowthDelta:
        """What this plane has changed so far. Accumulated from writes that
        actually succeeded, never from a caller's description of them."""
        return self._delta

    def universe(self) -> PersonalUniverse:
        return PersonalUniverse.resolve(self._ref)

    @staticmethod
    def describe() -> list[str]:
        return sorted(CAPABILITIES)

    def invoke(self, capability: str, payload: dict[str, Any] | None = None) -> Any:
        name = str(capability or "").strip()
        payload = dict(payload or {})

        if name in CONTROL_PLANE_CAPABILITIES:
            raise CapabilityDenied(
                f"{name} is a control-plane action — Sai's cognitive plane cannot "
                "modify code, configuration, policy or deployment"
            )
        method_name = CAPABILITIES.get(name)
        if method_name is None:
            raise CapabilityDenied(
                f"unknown capability: {name!r} — available: {', '.join(self.describe())}"
            )

        self._check_payload_ownership(payload)
        return getattr(self, method_name)(**payload)

    def _check_payload_ownership(self, payload: dict[str, Any]) -> None:
        declared = payload.pop("owner", None)
        if declared is None:
            return
        try:
            other = declared if isinstance(declared, UniverseRef) else UniverseRef.model_validate(declared)
        except Exception as exc:
            raise CapabilityDenied(f"unusable owner in payload: {exc}") from exc
        if not other.matches(self._ref):
            raise CapabilityDenied(
                f"cross-universe write rejected: payload targets {other.universe_id} "
                f"/ {other.workspace_id}, this plane owns {self._ref.universe_id} "
                f"/ {self._ref.workspace_id}"
            )

    def _provenance(self, provenance: Any) -> CognitiveProvenance:
        if isinstance(provenance, CognitiveProvenance):
            return provenance
        if provenance is None:
            raise CandidateError("provenance is required for every cognitive write")
        try:
            return CognitiveProvenance.model_validate(provenance)
        except Exception as exc:
            raise CandidateError(f"invalid provenance: {exc}") from exc

    def _known_object_ids(self) -> set[str]:
        known: set[str] = set()
        for cand in self._candidates.list(owner=self._ref, limit=10_000):
            known.add(cand.id)
            payload_id = (cand.payload or {}).get("id")
            if payload_id:
                known.add(str(payload_id))
        if self._knowledge is not None:
            for bundle in self._knowledge.list_bundles(scope_id=self._ref.workspace_id):
                known.update(bundle.index_by_id())
        return known

    def _identity(self) -> dict[str, str]:
        return {cand.id: str(cand.payload["id"])
                for cand in self._candidates.list(owner=self._ref, limit=10_000)
                if (cand.payload or {}).get("id")}

    def use_existing_problem(self, ref: str) -> str | None:
        """K-003B: None when `ref` names a Concept this workspace can reuse, else
        the rejected reason. Not a capability (absent from CAPABILITIES).

        Two id spaces: a Candidate store id must be a CONCEPT candidate's own
        id; a `concept.*` id must be a CONCEPT candidate's payload id or a
        Concept in this workspace's activated knowledge. REJECTED is not reusable.
        """
        ref = str(ref)
        problem = "use_existing_not_found"
        for cand in self._candidates.list(owner=self._ref, limit=10_000):
            if ref not in (cand.id, str((cand.payload or {}).get("id") or "")):
                continue
            if cand.kind != CandidateKind.CONCEPT:
                problem = "use_existing_not_a_concept"
            elif cand.status == REJECTED_STATUS:
                problem = "use_existing_rejected"
            else:
                return None
        if self._knowledge is not None:
            for bundle in self._knowledge.list_bundles(scope_id=self._ref.workspace_id):
                if any(c.id == ref for c in bundle.concepts):
                    return None
                if ref in bundle.index_by_id() and problem == "use_existing_not_found":
                    problem = "use_existing_not_a_concept"
        return problem

    def cite_existing(self, target_ref: str, provenance: Any) -> KnowledgeCandidate | None:
        """SAI-555: the files behind `provenance` become sources of the concept `target_ref` names.
        Not a capability (absent from CAPABILITIES). A concept in activated knowledge is not a
        candidate and is left alone."""
        prov = self._provenance(provenance)
        ref = str(target_ref)
        for cand in self._candidates.list(owner=self._ref, kind=CandidateKind.CONCEPT, limit=10_000):
            if cand.status != REJECTED_STATUS and ref in (cand.id, str((cand.payload or {}).get("id") or "")):
                stored = self._candidates.add_sources(cand.id, list(prov.source_refs), prov.source_snapshot)
                return self.met(stored) if stored is not None else None
        return None

    def met(self, stored: KnowledgeCandidate) -> KnowledgeCandidate:
        """This run gives a known concept too. Its event says so: `source_refs` name the document, not the version."""
        if stored.id not in self._created_ids:
            self._created_ids.append(stored.id)
        return stored

    @property
    def met_any(self) -> bool:
        return bool(self._created_ids)

    def _require_known(self, label: str, ref: str, known: set[str]) -> None:
        if str(ref) not in known:
            raise CandidateError(
                f"{label} {ref!r} does not exist in {self._ref.universe_id} — "
                "a relation or evidence may not reference an object that is not there"
            )

    def _counted(self, stored_id: str) -> bool:
        """A retry of a failed pass meets rows the failed pass's event already counted."""
        if self._counted_before is None:  # this plane writes its own event last, so one read holds
            self._counted_before = {
                cid
                for event in (self._growth.list(owner=self._ref, limit=10_000) if self._run_id else ())
                if event.run_id == self._run_id
                for cid in event.candidate_ids
            }
        return stored_id in self._created_ids or stored_id in self._counted_before

    def _record(
        self,
        kind: CandidateKind,
        *,
        title: str,
        payload: dict[str, Any],
        provenance: CognitiveProvenance,
        delta: GrowthDelta,
        confidence: float | None = None,
        galaxy_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> KnowledgeCandidate:
        if kind not in AUTO_CREATABLE_KINDS and kind != CandidateKind.GALAXY_PROMOTION:
            raise CapabilityDenied(f"{kind.value} may not be created by a capability")
        candidate = KnowledgeCandidate(
            kind=kind,
            owner=self._ref,
            title=title,
            payload=payload,
            provenance=provenance.model_dump(mode="json"),
            source_refs=list(provenance.source_refs),
            run_id=provenance.run_id or self._run_id,
            confidence=confidence,
            galaxy_id=galaxy_id,
            metadata=dict(metadata or {}),
        )
        stored = self._candidates.append(candidate)
        added = stored.id == candidate.id
        if not added and not self._counted(stored.id):
            # A row of this run that no event counted: the process ended before its event was written.
            added = bool(candidate.run_id) and stored.run_id == candidate.run_id
            if not added and kind is CandidateKind.CONCEPT:
                self._delta = self._delta + GrowthDelta(concepts_strengthened=1)
        if added:
            self.added_ids.add(stored.id)
            self._delta = self._delta + delta
        return self.met(stored)

    def propose_concept(
        self,
        *,
        canonical_name: str,
        description: str | None = None,
        provenance: Any = None,
        aliases: list[str] | None = None,
        domains: list[str] | None = None,
        galaxy_id: str | None = None,
        confidence: float | None = None,
        quotes: dict[str, Any] | None = None,
    ) -> KnowledgeCandidate:
        """Propose a concept. Validated against the real Concept model, so an
        approved candidate is promotable without re-interpretation.
        `quotes`: {v, items: [{segment_id, page, quote}]}, each place the source names it."""
        prov = self._provenance(provenance)
        name = str(canonical_name or "").strip()
        if not name:
            raise CandidateError("canonical_name must be non-empty")
        concept = Concept(
            id=f"concept.{_slug(name)}",
            canonical_name=name,
            description=description,
            aliases=list(aliases or []),
            domains=list(domains or []),
            status="CANDIDATE",
        )
        return self._record(
            CandidateKind.CONCEPT,
            title=name,
            payload=concept.model_dump(mode="json"),
            provenance=prov,
            delta=GrowthDelta(concepts_added=1),
            confidence=confidence,
            galaxy_id=galaxy_id,
            # LIVING-004R: a capability's aliases come from the model; say so.
            metadata={
                **({"aliases_origin": "MODEL_DERIVED"} if concept.aliases else {}),
                **({"quotes": quotes} if quotes else {}),
            },
        )

    def propose_relation(
        self,
        *,
        source_ref: str,
        target_ref: str,
        relation_type: str = RelationType.RELATED_TO.value,
        provenance: Any = None,
        notes: str | None = None,
        confidence: float | None = None,
    ) -> KnowledgeCandidate:
        """Propose an edge. Both endpoints must already exist in this universe."""
        prov = self._provenance(provenance)
        known = self._known_object_ids()
        self._require_known("relation source", source_ref, known)
        self._require_known("relation target", target_ref, known)
        try:
            rtype = RelationType(relation_type)
        except ValueError as exc:
            raise CandidateError(
                f"unknown relation_type {relation_type!r} — "
                f"one of: {', '.join(sorted(t.value for t in RelationType))}"
            ) from exc
        same = self._identity()
        key = (same.get(str(source_ref), str(source_ref)), same.get(str(target_ref), str(target_ref)), rtype.value)
        if key[0] == key[1]:
            raise CandidateError(f"relation links {source_ref!r} to itself")
        if key in self._relation_keys:
            raise CandidateError(f"duplicate relation {source_ref!r} {rtype.value} {target_ref!r} in this pass")
        relation = Relation(
            id=f"relation.{_slug(source_ref)}.{rtype.value.lower()}.{_slug(target_ref)}",
            source_ref=str(source_ref),
            target_ref=str(target_ref),
            relation_type=rtype,
            confidence=confidence,
            status="HYPOTHESIZED",
            notes=notes,
        )
        cand = self._record(
            CandidateKind.RELATION,
            title=f"{source_ref} {rtype.value} {target_ref}",
            payload=relation.model_dump(mode="json"),
            provenance=prov,
            delta=GrowthDelta(relations_added=1),
            confidence=confidence,
        )
        self._relation_keys.add(key)
        return cand

    def add_evidence(
        self,
        *,
        target_ref: str,
        summary: str,
        stance: str = EvidenceStance.SUPPORTS.value,
        provenance: Any = None,
        evidence_type: str = "OBSERVATION",
    ) -> KnowledgeCandidate:
        """Attach evidence to something that already exists.

        A CHALLENGES stance also counts as `concepts_challenged`, separately
        from the evidence count.
        """
        prov = self._provenance(provenance)
        text = str(summary or "").strip()
        if not text:
            raise CandidateError("evidence summary must be non-empty")
        self._require_known("evidence target", target_ref, self._known_object_ids())
        try:
            ev_stance = EvidenceStance(stance)
        except ValueError as exc:
            raise CandidateError(
                f"unknown stance {stance!r} — "
                f"one of: {', '.join(sorted(s.value for s in EvidenceStance))}"
            ) from exc
        challenged = int(ev_stance == EvidenceStance.CHALLENGES)
        return self._record(
            CandidateKind.EVIDENCE,
            title=text[:80],
            payload={
                "target_ref": str(target_ref),
                "stance": ev_stance.value,
                "evidence_type": str(evidence_type),
                "summary": text,
            },
            provenance=prov,
            delta=GrowthDelta(evidence_added=1, concepts_challenged=challenged),
        )

    def strengthen(self, *, target_ref: str, note: str | None = None, provenance: Any = None) -> KnowledgeCandidate:
        """Record that an existing concept held up again.

        Counted apart from add_evidence: it makes no epistemic claim of its
        own.
        """
        prov = self._provenance(provenance)
        self._require_known("strengthen target", target_ref, self._known_object_ids())
        cand = self._record(
            CandidateKind.REINFORCEMENT,
            title=f"reinforced: {target_ref}",
            payload={"target_ref": str(target_ref), "note": note or ""},
            provenance=prov,
            delta=GrowthDelta(concepts_strengthened=1),
        )
        self.cite_existing(target_ref, prov)
        return cand

    def propose_galaxy_promotion(
        self,
        *,
        label: str,
        rationale: str,
        provenance: Any = None,
        concept_refs: list[str] | None = None,
    ) -> KnowledgeCandidate:
        """Propose that a cluster has become a domain of its own.

        Written as CANDIDATE. Only `candidates.approve_candidate`, which this
        class does not expose, can move it.
        """
        prov = self._provenance(provenance)
        name = str(label or "").strip()
        why = str(rationale or "").strip()
        if not name or not why:
            raise CandidateError("a galaxy promotion needs both a label and a rationale")
        refs = [str(r) for r in (concept_refs or [])]
        known = self._known_object_ids()
        for ref in refs:
            self._require_known("galaxy concept", ref, known)
        return self._record(
            CandidateKind.GALAXY_PROMOTION,
            title=name,
            payload={
                "proposed_galaxy_id": f"galaxy.{_slug(name)}",
                "label": name,
                "rationale": why,
                "concept_refs": refs,
            },
            provenance=prov,
            delta=GrowthDelta(galaxies_proposed=1),
        )

    def record_growth(self, *, summary: str = "") -> GrowthEvent:
        """Close the episode: persist what this plane actually changed.
        Returns the event even when nothing changed."""
        event = GrowthEvent(
            owner=self._ref,
            delta=self._delta,
            run_id=self._run_id,
            summary=str(summary or ""),
            candidate_ids=list(self._created_ids),
            metadata=dict(self.event_metadata),
        )
        return self._growth.append(event)


#: C, C++ and C# need three ids, and a raw + or # is not safe in a URL.
_SYMBOL_NAMES = str.maketrans({"+": "plus", "＋": "plus", "#": "sharp", "＃": "sharp"})


def _slug(text: str) -> str:
    """Stable id fragment. str.isalnum is Unicode-aware, so a Chinese name
    keeps its characters."""
    out = []
    for ch in str(text).strip().lower().translate(_SYMBOL_NAMES):
        out.append(ch if (ch.isalnum() or ch in "._-") else "_")
    slug = "".join(out).strip("_")
    return slug or "unnamed"

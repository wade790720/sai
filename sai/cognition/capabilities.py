"""The cognitive plane — the only thing Sai is allowed to change.

LIVING-001's central rule is that Sai may grow its knowledge and may not
change the system that runs it. Written as a prompt instruction that rule is
a suggestion; a model that is handed `write_file` will eventually write a
file, whatever it was told. So the rule is enforced by what exists:

    THE COGNITIVE PLANE IS AN ALLOW-LIST OF SIX VERBS.
    THERE IS NO SEVENTH, AND NO GENERIC ONE.

Enforcement, in the order it bites:

1. `invoke()` resolves a capability name through CAPABILITIES, a frozen
   name → method-name map. A name that is not a key raises. There is no
   getattr on arbitrary input, no eval, no import by name, no dispatch on
   anything the caller controls beyond that lookup.
2. This module defines no verb that touches a file path, a shell, git, a
   prompt, a provider config or a policy. Denying `system.write_file` is a
   courtesy that produces a clearer error; the actual guarantee is that no
   such method was written, so there is nothing for a name to resolve to.
3. Every write goes to the candidate or growth store, both of which own
   their own path under `data/cognition/`. No capability takes a path.
4. Ownership is bound at construction, not passed per call. A plane built
   for one universe cannot address another, and a payload that tries is
   rejected rather than silently retargeted.
5. Everything written is a CANDIDATE. Approval lives in candidates.py as a
   module function that this class does not expose and cannot reach.

What is deliberately absent: write_file, execute_shell, edit_repo,
edit_system_prompt, configure_model, set_permission, deploy. Their names are
listed in CONTROL_PLANE_CAPABILITIES so that a test can assert they stay
absent, not so that they can be switched on.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from sai.cognition.candidates import (
    AUTO_CREATABLE_KINDS,
    CandidateError,
    CandidateKind,
    KnowledgeCandidate,
    KnowledgeCandidateStore,
    REJECTED_STATUS,
)
from sai.cognition.growth import GrowthDelta, GrowthEvent, GrowthEventStore
from sai.cognition.universe import PersonalUniverse, UniverseRef
from sai.knowledge.models import Concept, EvidenceStance, Relation, RelationType
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore


class CapabilityDenied(PermissionError):
    """Raised when a capability is not part of the cognitive plane.

    A subclass of PermissionError rather than ValueError: a denied capability
    is a boundary violation, and a caller that catches ValueError broadly
    should not quietly absorb one.
    """


class ProvenanceOrigin(str, Enum):
    """Where a proposed piece of knowledge came from.

    The first three are the coarse origins LIVING-001 shipped with. The four
    below refine them (LIVING-003 §11), because "a conversation" is not one
    thing: the person stating a fact, the person reporting an observation, and
    Sai reasoning out loud are three different claims, and only the last one is
    barred from becoming Evidence.

        SOURCE       ← SOURCE_GROUNDED
        CONVERSATION ← USER_STATEMENT, PERSONAL_OBSERVATION
        INFERENCE    ← ASSISTANT_INFERENCE
    """

    SOURCE = "SOURCE"
    CONVERSATION = "CONVERSATION"
    INFERENCE = "INFERENCE"
    USER_STATEMENT = "USER_STATEMENT"
    PERSONAL_OBSERVATION = "PERSONAL_OBSERVATION"
    ASSISTANT_INFERENCE = "ASSISTANT_INFERENCE"
    SOURCE_GROUNDED = "SOURCE_GROUNDED"

    def coarse(self) -> "ProvenanceOrigin":
        """The original three-value origin this refines."""
        return _COARSE_ORIGIN.get(self, self)


_COARSE_ORIGIN: dict["ProvenanceOrigin", "ProvenanceOrigin"] = {}


class CognitiveProvenance(BaseModel):
    """Where a proposed piece of knowledge came from.

    Required on every write. A candidate without provenance cannot be judged
    later — only believed or deleted — and "believed because it was already
    there" is exactly the failure this system exists to prevent.
    """

    model_config = ConfigDict(extra="forbid")

    origin: ProvenanceOrigin
    run_id: Optional[str] = None
    source_refs: list[str] = Field(default_factory=list)
    envelope_id: Optional[str] = None
    note: Optional[str] = None
    #: KNOWLEDGE-TRUST-002: for a conversation item admitted as
    #: SOURCE_GROUNDED, the verbatim passage of the acquired material that
    #: supports it ("M1: …"), checked by sai.cognition.grounding.
    support: Optional[str] = None
    #: RUNTIME-CHAT-003B: where in the source that passage is ("page:2"), set
    #: only when the quote was verified on that page alone. None = file-level.
    locator: Optional[str] = None
    #: RUNTIME-CHAT-003E, set only for a SOURCE_GROUNDED item: the authority
    #: of the material it is grounded in (USER_SUPPLIED file text, MODEL_DERIVED
    #: image transcription, UNKNOWN web page…) — carried, never upgraded by
    #: confirmation or recall — and what that material was ("file", "image_ocr",
    #: "web", …). A model's visual description can never be here: it grounds nothing.
    source_authority: Optional[str] = None
    representation: Optional[str] = None
    #: The immutable snapshot the support quote was checked against
    #: ({attachment_id, snapshot_version, text_hash, representation}); keeps
    #: that snapshot from cleanup while this record exists. No text, no path.
    source_snapshot: Optional[dict[str, Any]] = None
    #: SEMANTIC-EXTRACTION-001. Set only when this id is a segment the pass
    #: actually produced. A model-invented id is not stored.
    segment_id: Optional[str] = None

    @model_validator(mode="after")
    def _must_point_somewhere(self) -> "CognitiveProvenance":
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


# ---------------------------------------------------------------------------
# The allow-list
# ---------------------------------------------------------------------------

CAPABILITIES: dict[str, str] = {
    "knowledge.propose_concept": "propose_concept",
    "knowledge.propose_relation": "propose_relation",
    "knowledge.add_evidence": "add_evidence",
    "knowledge.strengthen": "strengthen",
    "universe.record_growth": "record_growth",
    "galaxy.propose_promotion": "propose_galaxy_promotion",
}

# Named so their absence is testable. Nothing reads this to decide whether to
# allow something — the allow-list above already decided that.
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
    """Bound to one universe, for the duration of one piece of work.

    Construct it per run rather than per process: the accumulated GrowthDelta
    describes what THIS run changed, which is the number the UI will want and
    a long-lived plane could not produce.
    """

    def __init__(
        self,
        ref: Optional[UniverseRef] = None,
        *,
        candidates: Optional[KnowledgeCandidateStore] = None,
        growth: Optional[GrowthEventStore] = None,
        knowledge: Optional[WorkspaceKnowledgeStore] = None,
        run_id: Optional[str] = None,
    ) -> None:
        ref = ref or UniverseRef.default()
        if not ref.consistent():
            # A ref whose universe does not derive from its workspace was
            # assembled from mismatched parts. Accepting it would let a write
            # land in a universe the workspace does not own.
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
        # (source, target, type) of the relations this episode wrote, by concept identity.
        self._relation_keys: set[tuple[str, str, str]] = set()
        # TRACK-A A3: what the engine knows about how this episode ended
        # ({"partial": True, "error": …}) — plane state, never a model input,
        # so record_growth's own signature stays (self, summary).
        self.event_metadata: dict[str, Any] = {}

    # -- introspection ------------------------------------------------------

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
        """Every capability that exists. A future tool-calling loop should
        build its tool list from this and nothing else."""
        return sorted(CAPABILITIES)

    # -- the single entry point --------------------------------------------

    def invoke(self, capability: str, payload: Optional[dict[str, Any]] = None) -> Any:
        """Call a capability by name.

        This is the seam a model-driven loop would use. It is also the only
        place a capability name is ever resolved, which is why the allow-list
        check here is sufficient rather than one guard among many.
        """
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

    # -- shared validation --------------------------------------------------

    def _check_payload_ownership(self, payload: dict[str, Any]) -> None:
        """Reject a write addressed to a different universe.

        Ownership is bound at construction so most call sites cannot express
        this, but an `owner` in the payload is how a tool-calling model would
        try, and a silently-ignored owner field is worse than a rejected one.
        """
        declared = payload.pop("owner", None)
        if declared is None:
            return
        try:
            other = declared if isinstance(declared, UniverseRef) else UniverseRef.model_validate(declared)
        except Exception as exc:  # noqa: BLE001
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
        except Exception as exc:  # noqa: BLE001
            raise CandidateError(f"invalid provenance: {exc}") from exc

    def _known_object_ids(self) -> set[str]:
        """Ids a relation or evidence may legally point at.

        Candidates already proposed in this universe, plus objects in the
        activated knowledge this workspace owns. A reference to anything else
        is a dangling edge, and a graph that accepts dangling edges stops
        being checkable at exactly the moment it gets large.
        """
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
        """Store id -> payload id for every candidate that has one."""
        return {cand.id: str(cand.payload["id"])
                for cand in self._candidates.list(owner=self._ref, limit=10_000)
                if (cand.payload or {}).get("id")}

    def use_existing_problem(self, ref: str) -> Optional[str]:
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

    def _require_known(self, label: str, ref: str, known: set[str]) -> None:
        if str(ref) not in known:
            raise CandidateError(
                f"{label} {ref!r} does not exist in {self._ref.universe_id} — "
                "a relation or evidence may not reference an object that is not there"
            )

    def _record(
        self,
        kind: CandidateKind,
        *,
        title: str,
        payload: dict[str, Any],
        provenance: CognitiveProvenance,
        confidence: Optional[float] = None,
        galaxy_id: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> KnowledgeCandidate:
        """The one write path. Every capability funnels through here, so the
        ownership stamp and the CANDIDATE status cannot be forgotten by one
        of them."""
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
        self._created_ids.append(stored.id)
        return stored

    # -- capabilities -------------------------------------------------------

    def propose_concept(
        self,
        *,
        canonical_name: str,
        description: Optional[str] = None,
        provenance: Any = None,
        aliases: Optional[list[str]] = None,
        domains: Optional[list[str]] = None,
        galaxy_id: Optional[str] = None,
        confidence: Optional[float] = None,
    ) -> KnowledgeCandidate:
        """Propose a concept. Validated against the real Concept model, so an
        approved candidate is promotable without re-interpretation."""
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
        cand = self._record(
            CandidateKind.CONCEPT,
            title=name,
            payload=concept.model_dump(mode="json"),
            provenance=prov,
            confidence=confidence,
            galaxy_id=galaxy_id,
            # LIVING-004R: a capability's aliases come from the model; say so.
            metadata={"aliases_origin": "MODEL_DERIVED"} if concept.aliases else None,
        )
        self._delta = self._delta + GrowthDelta(concepts_added=1)
        return cand

    def propose_relation(
        self,
        *,
        source_ref: str,
        target_ref: str,
        relation_type: str = RelationType.RELATED_TO.value,
        provenance: Any = None,
        notes: Optional[str] = None,
        confidence: Optional[float] = None,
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
        # A candidate has two ids (store id and payload id); both name one object.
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
            confidence=confidence,
        )
        self._relation_keys.add(key)
        self._delta = self._delta + GrowthDelta(relations_added=1)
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
        from the evidence count, so growth that only ever agrees with itself
        is visible as such.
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
        cand = self._record(
            CandidateKind.EVIDENCE,
            title=text[:80],
            payload={
                "target_ref": str(target_ref),
                "stance": ev_stance.value,
                "evidence_type": str(evidence_type),
                "summary": text,
            },
            provenance=prov,
        )
        delta = GrowthDelta(evidence_added=1)
        if ev_stance == EvidenceStance.CHALLENGES:
            delta = delta + GrowthDelta(concepts_challenged=1)
        self._delta = self._delta + delta
        return cand

    def strengthen(
        self, *, target_ref: str, note: Optional[str] = None, provenance: Any = None
    ) -> KnowledgeCandidate:
        """Record that an existing concept held up again.

        Kept apart from add_evidence because it makes no epistemic claim of
        its own — it is "seen again", not "here is why it is true", and
        counting the two together would inflate the evidence record.
        """
        prov = self._provenance(provenance)
        self._require_known("strengthen target", target_ref, self._known_object_ids())
        cand = self._record(
            CandidateKind.REINFORCEMENT,
            title=f"reinforced: {target_ref}",
            payload={"target_ref": str(target_ref), "note": note or ""},
            provenance=prov,
        )
        self._delta = self._delta + GrowthDelta(concepts_strengthened=1)
        return cand

    def propose_galaxy_promotion(
        self,
        *,
        label: str,
        rationale: str,
        provenance: Any = None,
        concept_refs: Optional[list[str]] = None,
    ) -> KnowledgeCandidate:
        """Propose that a cluster has become a domain of its own.

        This is a proposal and stays one. It is written with status CANDIDATE
        like everything else, and only `candidates.approve_candidate` — which
        this class does not expose — can move it. No percentage of maturity is
        computed, because there is no measurement here that would support one.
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
        cand = self._record(
            CandidateKind.GALAXY_PROMOTION,
            title=name,
            payload={
                "proposed_galaxy_id": f"galaxy.{_slug(name)}",
                "label": name,
                "rationale": why,
                "concept_refs": refs,
            },
            provenance=prov,
        )
        self._delta = self._delta + GrowthDelta(galaxies_proposed=1)
        return cand

    def record_growth(self, *, summary: str = "") -> GrowthEvent:
        """Close the episode: persist what this plane actually changed.

        Returns the event even when nothing changed — an explicitly empty
        delta is a useful answer, and silently writing nothing would leave a
        caller unable to tell "no growth" from "not recorded".
        """
        event = GrowthEvent(
            owner=self._ref,
            delta=self._delta,
            run_id=self._run_id,
            summary=str(summary or ""),
            candidate_ids=list(self._created_ids),
            metadata=dict(self.event_metadata),
        )
        return self._growth.append(event)


def _slug(text: str) -> str:
    """Stable id fragment. Non-ASCII is kept — a Chinese concept should not
    become `concept.` — only characters that break id parsing are replaced."""
    out = []
    for ch in str(text).strip().lower():
        out.append(ch if (ch.isalnum() or ch in "._-") else "_")
    slug = "".join(out).strip("_")
    return slug or "unnamed"

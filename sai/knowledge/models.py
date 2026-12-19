"""Typed Knowledge Universe models (K-001).

Semantic object types are first-class. This is not a generic Node/Edge graph.
Internal fields use stable machine IDs and canonical English (no name_zh/en).
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class KnowledgeObjectType(str, Enum):
    SOURCE = "SOURCE"
    CASE = "CASE"
    CONCEPT = "CONCEPT"
    CONTEXT = "CONTEXT"
    PATTERN = "PATTERN"
    HYPOTHESIS = "HYPOTHESIS"
    PRINCIPLE = "PRINCIPLE"
    RELATION = "RELATION"


class SourceKind(str, Enum):
    BOOK = "BOOK"
    PAPER = "PAPER"
    ARTICLE = "ARTICLE"
    VIDEO = "VIDEO"
    TRANSCRIPT = "TRANSCRIPT"
    WEBSITE = "WEBSITE"
    EXPERIMENT = "EXPERIMENT"
    PERSONAL_OBSERVATION = "PERSONAL_OBSERVATION"
    OTHER = "OTHER"


class EvidenceStance(str, Enum):
    SUPPORTS = "SUPPORTS"
    CHALLENGES = "CHALLENGES"
    NEUTRAL = "NEUTRAL"
    QUALIFIES = "QUALIFIES"


class HypothesisOrigin(str, Enum):
    USER = "USER"
    SAI_INFERENCE = "SAI_INFERENCE"
    EXTERNAL_SOURCE = "EXTERNAL_SOURCE"


class HypothesisStatus(str, Enum):
    PROVISIONAL = "PROVISIONAL"
    UNDER_REVIEW = "UNDER_REVIEW"
    RETIRED = "RETIRED"
    SUPERSEDED = "SUPERSEDED"


class ModeratorEffect(str, Enum):
    STRENGTHENS = "STRENGTHENS"
    WEAKENS = "WEAKENS"
    REVERSES = "REVERSES"
    ENABLES = "ENABLES"
    CONSTRAINS = "CONSTRAINS"
    UNKNOWN = "UNKNOWN"


class RelationType(str, Enum):
    MENTIONS = "MENTIONS"
    DEFINES = "DEFINES"
    SUPPORTS = "SUPPORTS"
    CONTRADICTS = "CONTRADICTS"
    QUALIFIES = "QUALIFIES"
    USES = "USES"
    CITES = "CITES"
    DERIVED_FROM = "DERIVED_FROM"
    ABOUT = "ABOUT"
    PART_OF = "PART_OF"
    GENERALIZES = "GENERALIZES"
    SPECIALIZES = "SPECIALIZES"
    APPLIES_TO = "APPLIES_TO"
    ANALOGOUS_TO = "ANALOGOUS_TO"
    RELATED_TO = "RELATED_TO"


class RelationStatus(str, Enum):
    VERIFIED = "VERIFIED"
    SUPPORTED = "SUPPORTED"
    INFERRED = "INFERRED"
    HYPOTHESIZED = "HYPOTHESIZED"
    WEAK = "WEAK"
    DISPUTED = "DISPUTED"
    UNKNOWN = "UNKNOWN"


class KnowledgeScopeKind(str, Enum):
    """Ownership kind for a KnowledgeBundle (K-002.3).

    KERNEL and TEMPLATE are deliberately absent. They must not own
    mutable Knowledge Universe content.
    """

    WORKSPACE = "workspace"
    KNOWLEDGE_PACK = "knowledge_pack"
    STAGING = "staging"


class KnowledgeScope(BaseModel):
    """Bundle-level ownership namespace.

    Object IDs are unique within this scope (conceptual identity: scope_id + object_id).
    Cross-scope references are not implemented yet.
    """

    model_config = ConfigDict(extra="forbid")

    kind: KnowledgeScopeKind
    id: str

    @field_validator("id")
    @classmethod
    def scope_id_nonempty(cls, v: str) -> str:
        if not v or not str(v).strip():
            raise ValueError("scope.id must be a non-empty string")
        return str(v).strip()


FORBIDDEN_KNOWLEDGE_CONTENT_SCOPES = frozenset({"kernel", "template"})


class KnowledgeBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    type: KnowledgeObjectType
    created_at: str | None = None
    updated_at: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def id_nonempty(cls, v: str) -> str:
        if not v or not str(v).strip():
            raise ValueError("id must be a non-empty string")
        return str(v).strip()


class Source(KnowledgeBase):
    type: KnowledgeObjectType = KnowledgeObjectType.SOURCE
    source_kind: SourceKind
    title: str
    authors: list[str] = Field(default_factory=list)
    published_at: str | None = None
    retrieved_at: str | None = None
    uri: str | None = None
    citation: str | None = None
    notes: str | None = None


class Concept(KnowledgeBase):
    type: KnowledgeObjectType = KnowledgeObjectType.CONCEPT
    canonical_name: str
    description: str | None = None
    aliases: list[str] = Field(default_factory=list)
    domains: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)
    status: str | None = None


class Case(KnowledgeBase):
    type: KnowledgeObjectType = KnowledgeObjectType.CASE
    title: str
    summary: str
    source_refs: list[str] = Field(default_factory=list)
    concept_refs: list[str] = Field(default_factory=list)
    context_refs: list[str] = Field(default_factory=list)
    why_representative: str | None = None


class Moderator(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variable: str
    effect: ModeratorEffect = ModeratorEffect.UNKNOWN
    notes: str | None = None


class Context(KnowledgeBase):
    type: KnowledgeObjectType = KnowledgeObjectType.CONTEXT
    label: str | None = None
    domain: str | None = None
    environment: str | None = None
    population: str | None = None
    platform: str | None = None
    market_regime: str | None = None
    temporal: str | None = None
    conditions: list[str] = Field(default_factory=list)
    moderators: list[Moderator] = Field(default_factory=list)
    valid_from: str | None = None
    valid_until: str | None = None
    observed_at: str | None = None


class Pattern(KnowledgeBase):
    type: KnowledgeObjectType = KnowledgeObjectType.PATTERN
    name: str
    description: str
    observed_in_refs: list[str] = Field(default_factory=list)
    context_refs: list[str] = Field(default_factory=list)
    confidence: float | None = None
    status: str | None = None


class Hypothesis(KnowledgeBase):
    type: KnowledgeObjectType = KnowledgeObjectType.HYPOTHESIS
    statement: str
    origin: HypothesisOrigin
    derived_from_refs: list[str] = Field(default_factory=list)
    context_refs: list[str] = Field(default_factory=list)
    supporting_refs: list[str] = Field(default_factory=list)
    challenging_refs: list[str] = Field(default_factory=list)
    confidence: float | None = None
    status: HypothesisStatus = HypothesisStatus.PROVISIONAL
    needs_verification: bool = True


class Principle(KnowledgeBase):
    type: KnowledgeObjectType = KnowledgeObjectType.PRINCIPLE
    name: str
    statement: str
    scope: str | None = None
    known_exceptions: list[str] = Field(default_factory=list)
    context_refs: list[str] = Field(default_factory=list)
    explanatory_power: float | None = None
    predictive_power: float | None = None
    causal_support: float | None = None
    status: str | None = None


class Relation(KnowledgeBase):
    type: KnowledgeObjectType = KnowledgeObjectType.RELATION
    source_ref: str
    target_ref: str
    relation_type: RelationType
    confidence: float | None = None
    strength: float | None = None
    status: RelationStatus | None = None
    provenance_refs: list[str] = Field(default_factory=list)
    context_refs: list[str] = Field(default_factory=list)
    notes: str | None = None


class KnowledgeBundle(BaseModel):
    """Top-level loadable knowledge unit.

    Ownership is bundle-level via ``scope`` (K-002.3). Objects inside inherit
    that namespace; IDs are unique within the bundle/scope, not globally.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    version: str = "0.1"
    title: str | None = None
    description: str | None = None
    created_at: str | None = None
    scope: KnowledgeScope
    sources: list[Source] = Field(default_factory=list)
    concepts: list[Concept] = Field(default_factory=list)
    cases: list[Case] = Field(default_factory=list)
    contexts: list[Context] = Field(default_factory=list)
    patterns: list[Pattern] = Field(default_factory=list)
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    principles: list[Principle] = Field(default_factory=list)
    relations: list[Relation] = Field(default_factory=list)

    def all_objects(self) -> list[KnowledgeBase]:
        out: list[KnowledgeBase] = []
        out.extend(self.sources)
        out.extend(self.concepts)
        out.extend(self.cases)
        out.extend(self.contexts)
        out.extend(self.patterns)
        out.extend(self.hypotheses)
        out.extend(self.principles)
        out.extend(self.relations)
        return out

    def index_by_id(self) -> dict[str, KnowledgeBase]:
        return {obj.id: obj for obj in self.all_objects()}


def parse_iso_date(value: str | None) -> datetime | None:
    if value is None or not str(value).strip():
        return None
    text = str(value).strip()
    try:
        if len(text) == 10 and text[4] == "-" and text[7] == "-":
            return datetime.fromisoformat(text)
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"invalid temporal value: {value}") from exc

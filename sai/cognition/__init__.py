"""Sai cognitive plane — Personal Universe, governed knowledge growth (LIVING-001).

Foundation only. Sai may grow knowledge through the capabilities in
`capabilities.py`; it has no capability that reaches source code, git,
configuration, prompts, policy or deployment, because no such capability is
defined anywhere in this package.
"""

from __future__ import annotations

from sai.cognition.candidates import (
    AUTO_CREATABLE_KINDS,
    CandidateError,
    CandidateKind,
    KnowledgeCandidate,
    KnowledgeCandidateStore,
    approve_candidate,
    reject_candidate,
)
from sai.cognition.capabilities import (
    CAPABILITIES,
    CONTROL_PLANE_CAPABILITIES,
    CapabilityDenied,
    CognitivePlane,
    CognitiveProvenance,
    ProvenanceOrigin,
)
from sai.cognition.growth import GrowthDelta, GrowthEvent, GrowthEventStore
from sai.cognition.growth_engine import (
    GrowthError,
    GrowthInput,
    GrowthOrigin,
    GrowthOutcome,
    KnowledgeGrowthEngine,
    independence_key,
)
from sai.cognition.source import SourceEnvelope, SourceEnvelopeError, SourceProvider
from sai.cognition.universe import (
    DEFAULT_OWNER_ID,
    DEFAULT_UNIVERSE_ID,
    SEED_GALAXIES,
    Galaxy,
    GalaxyStatus,
    PersonalUniverse,
    UniverseError,
    UniverseRef,
    universe_id_for_workspace,
)

__all__ = [
    "AUTO_CREATABLE_KINDS",
    "CAPABILITIES",
    "CONTROL_PLANE_CAPABILITIES",
    "CandidateError",
    "CandidateKind",
    "CapabilityDenied",
    "CognitivePlane",
    "CognitiveProvenance",
    "DEFAULT_OWNER_ID",
    "DEFAULT_UNIVERSE_ID",
    "Galaxy",
    "GalaxyStatus",
    "GrowthDelta",
    "GrowthError",
    "GrowthEvent",
    "GrowthEventStore",
    "GrowthInput",
    "GrowthOrigin",
    "GrowthOutcome",
    "KnowledgeGrowthEngine",
    "KnowledgeCandidate",
    "KnowledgeCandidateStore",
    "PersonalUniverse",
    "ProvenanceOrigin",
    "SEED_GALAXIES",
    "SourceEnvelope",
    "SourceEnvelopeError",
    "SourceProvider",
    "UniverseError",
    "UniverseRef",
    "approve_candidate",
    "independence_key",
    "reject_candidate",
    "universe_id_for_workspace",
]

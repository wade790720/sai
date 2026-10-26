"""SEMANTIC-EXTRACTION-001: two wordings, one candidate, and a real segment id."""

import json

from sai.cognition.capabilities import CognitivePlane
from sai.cognition.candidates import CandidateKind, KnowledgeCandidateStore
from sai.cognition.growth import GrowthEventStore
from sai.cognition.growth_engine import GrowthInput, GrowthOrigin, KnowledgeGrowthEngine
from sai.cognition.universe import UniverseRef
from sai.knowledge.ingestion.segment import segment_text
from sai.models.schema import ModelResponse


SOURCE = (
    "Pricing starts from the published list.\n\n"
    "The list price is what a buyer sees before a discount.\n"
)
QUOTE = "The list price is what a buyer sees before a discount."


class _FixedExtractor:
    """A mock provider. It returns one prepared extraction and calls no model."""

    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls = 0

    def generate_request(self, request, **kwargs):
        self.calls += 1
        return ModelResponse(
            text=json.dumps(self.payload), provider="mock", model="mock-extractor"
        )


def test_two_wordings_become_one_candidate_cited_to_a_real_segment():
    segments = segment_text(SOURCE, source_ref="source.pricing")
    quoted = next(seg for seg in segments if QUOTE in seg.text)

    payload = {
        "concepts": [
            {
                "canonical_name": "定價",
                "description": "The published price.",
                "origin": "SOURCE_GROUNDED",
                "rationale": "the source defines the list price",
                "support": QUOTE,
            },
            {
                "canonical_name": "定价",
                "description": "The same price, written the other way.",
                "origin": "SOURCE_GROUNDED",
                "rationale": "another wording of the same idea",
                "support": QUOTE,
                "segment_id": "segment.not-a-real-one",
            },
        ],
        "relations": [],
        "evidence": [],
        "strengthen": [],
    }
    store = KnowledgeCandidateStore(persist=False)
    plane = CognitivePlane(
        UniverseRef.for_workspace("workspace.local-default"),
        candidates=store,
        growth=GrowthEventStore(persist=False),
        run_id="run-extract",
    )
    router = _FixedExtractor(payload)
    outcome = KnowledgeGrowthEngine(plane, router=router).grow(GrowthInput(
        origin=GrowthOrigin.ACTIVATED_SOURCE,
        text=SOURCE,
        reference="source.pricing",
        run_id="run-extract",
        source_ref="source.pricing",
        title="Pricing notes",
    ))

    assert outcome.ok and outcome.ran
    assert router.calls == 1
    concepts = store.list(kind=CandidateKind.CONCEPT)
    assert len(concepts) == 1
    assert concepts[0].provenance.get("segment_id") == quoted.id
    assert concepts[0].provenance["segment_id"] in {seg.id for seg in segments}
    assert "定价" in concepts[0].payload["aliases"]

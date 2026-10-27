"""SEMANTIC-EXTRACTION-001: two wordings, one candidate, and a real segment id."""

import json

from sai.cognition.capabilities import CognitivePlane
from sai.cognition.candidates import CandidateKind, KnowledgeCandidateStore
from sai.cognition.growth import GrowthEventStore
from sai.cognition import growth_engine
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
    assert outcome.to_dict()["quotes_discarded"] == 0


def test_a_quote_that_is_not_in_its_segment_is_discarded_and_counted():
    segments = segment_text(SOURCE, source_ref="source.pricing")
    first, quoted = segments[0], next(seg for seg in segments if QUOTE in seg.text)
    punctuated = "The list price is what a buyer sees, before a discount."
    invented = "The buyer always pays the list price in full."

    def item(name, support, segment_id=None):
        row = {
            "canonical_name": name,
            "description": name,
            "origin": "SOURCE_GROUNDED",
            "rationale": "the source says so",
            "support": support,
        }
        if segment_id:
            row["segment_id"] = segment_id
        return row

    payload = {
        "concepts": [
            item("折扣", punctuated),
            item("成本", invented),
            item("標價", QUOTE, first.id),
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
        run_id="run-quote",
    )
    outcome = KnowledgeGrowthEngine(plane, router=_FixedExtractor(payload)).grow(GrowthInput(
        origin=GrowthOrigin.ACTIVATED_SOURCE,
        text=SOURCE,
        reference="source.pricing",
        run_id="run-quote",
        source_ref="source.pricing",
        title="Pricing notes",
    ))

    titles = {c.title for c in store.list(kind=CandidateKind.CONCEPT)}
    assert titles == {"折扣"}
    assert outcome.to_dict()["quotes_discarded"] == 2
    assert outcome.event is not None
    assert outcome.event.metadata["quotes_discarded"] == 2
    kept = store.list(kind=CandidateKind.CONCEPT)[0]
    assert kept.provenance.get("segment_id") == quoted.id


def test_an_activated_source_prompt_lists_segment_ids():
    captured: dict[str, str] = {}

    class _Capture(_FixedExtractor):
        def generate_request(self, request, **kwargs):
            captured["prompt"] = request.prompt or ""
            return super().generate_request(request, **kwargs)

    plane = CognitivePlane(
        UniverseRef.for_workspace("workspace.local-default"),
        candidates=KnowledgeCandidateStore(persist=False),
        growth=GrowthEventStore(persist=False),
        run_id="run-prompt",
    )
    KnowledgeGrowthEngine(plane, router=_Capture({"concepts": [], "relations": [], "evidence": [], "strengthen": []})).grow(
        GrowthInput(
            origin=GrowthOrigin.ACTIVATED_SOURCE,
            text=SOURCE,
            reference="source.pricing",
            run_id="run-prompt",
            source_ref="source.pricing",
            title="Pricing notes",
        )
    )
    prompt = captured["prompt"]
    assert "[segment.0001]" in prompt
    assert "segment_id" in prompt
    assert "300" in prompt


def _grow(payload, text=SOURCE, source_ref="source.pricing"):
    store = KnowledgeCandidateStore(persist=False)
    plane = CognitivePlane(
        UniverseRef.for_workspace("workspace.local-default"),
        candidates=store,
        growth=GrowthEventStore(persist=False),
        run_id="run-support",
    )
    router = _FixedExtractor(payload)
    outcome = KnowledgeGrowthEngine(plane, router=router).grow(GrowthInput(
        origin=GrowthOrigin.ACTIVATED_SOURCE,
        text=text,
        reference=source_ref,
        run_id="run-support",
        source_ref=source_ref,
        title="Pricing notes",
    ))
    return store, outcome, router


def _concept(name, support, segment_id=None):
    row = {
        "canonical_name": name,
        "description": name,
        "origin": "SOURCE_GROUNDED",
        "rationale": "the source says so",
        "support": support,
    }
    if segment_id:
        row["segment_id"] = segment_id
    return row


def test_a_passing_quote_is_stored_on_support():
    segments = segment_text(SOURCE, source_ref="source.pricing")
    quoted = next(seg for seg in segments if QUOTE in seg.text)
    long_quote = ("The list price is what a buyer sees before a discount. " * 8)[:320]
    long_source = f"Intro.\n\n{long_quote}\n"
    long_segments = segment_text(long_source, source_ref="source.pricing")
    long_id = next(seg.id for seg in long_segments if long_quote[:40] in seg.text)

    store, outcome, router = _grow({"concepts": [_concept("標價", QUOTE, quoted.id)], "relations": [], "evidence": [], "strengthen": []})
    kept = store.list(kind=CandidateKind.CONCEPT)[0]
    assert kept.provenance["support"] == f"{quoted.id}: {QUOTE}"
    assert outcome.to_dict()["quotes_discarded"] == 0
    assert router.calls == 1

    store, _outcome, router = _grow(
        {"concepts": [_concept("長引文", long_quote, long_id)], "relations": [], "evidence": [], "strengthen": []},
        text=long_source,
    )
    assert store.list(kind=CandidateKind.CONCEPT)[0].provenance["support"] == f"{long_id}: {long_quote[:300]}"
    assert router.calls == 1


def test_a_passing_quote_without_a_segment_id_uses_the_source_ref(monkeypatch):
    monkeypatch.setattr(growth_engine, "_segment_id_for", lambda item, segments: None)
    store, outcome, router = _grow({"concepts": [_concept("標價", QUOTE)], "relations": [], "evidence": [], "strengthen": []})
    kept = store.list(kind=CandidateKind.CONCEPT)[0]
    assert kept.provenance["support"] == f"source.pricing: {QUOTE}"
    assert outcome.to_dict()["quotes_discarded"] == 0
    assert router.calls == 1


def test_a_discarded_quote_is_still_counted_when_another_is_kept():
    invented = "The buyer always pays the list price in full."
    store, outcome, router = _grow({
        "concepts": [_concept("標價", QUOTE), _concept("成本", invented)],
        "relations": [],
        "evidence": [],
        "strengthen": [],
    })
    titles = {c.title for c in store.list(kind=CandidateKind.CONCEPT)}
    assert titles == {"標價"}
    assert outcome.to_dict()["quotes_discarded"] == 1
    assert store.list(kind=CandidateKind.CONCEPT)[0].provenance["support"].endswith(QUOTE)
    assert router.calls == 1


def test_b2_on_still_uses_the_checked_material_line(monkeypatch):
    monkeypatch.setattr(growth_engine, "require_quote_for_activated_source", lambda: True)
    store, outcome, router = _grow({"concepts": [_concept("標價", QUOTE)], "relations": [], "evidence": [], "strengthen": []})
    kept = store.list(kind=CandidateKind.CONCEPT)[0]
    assert kept.provenance["origin"] == "SOURCE_GROUNDED"
    assert kept.provenance["support"].startswith(f"M1 source.pricing: {QUOTE[:40]}")
    assert outcome.downgraded == []
    assert outcome.to_dict()["quotes_discarded"] == 0
    assert router.calls == 1

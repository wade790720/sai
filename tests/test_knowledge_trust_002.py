"""KNOWLEDGE-TRUST-002 — source presence is not grounding.

A conversation item keeps SOURCE_GROUNDED only with a verbatim quote found in
material Sai actually acquired (and the claim's figures inside that quote).
Everything else the model labels SOURCE_GROUNDED becomes ASSISTANT_INFERENCE —
which can still be a concept, never evidence."""

from __future__ import annotations

from pathlib import Path

import pytest

from sai.cognition.growth_engine import GrowthInput, GrowthOrigin
from sai.cognition.grounding import SourceMaterial, check_support
from sai.runtime.candidate_recall import RecalledCandidate, format_candidates
from tests.test_living_003 import concept, engine_for, proposal, service

# ADR-064 (B2): these tests exercise conversation growth, now opt-in.
pytestmark = pytest.mark.usefixtures("conversation_growth_on")


ARTICLE = "Medvi was founded in September 2024 by Matthew Gallagher with 20,000 dollars. It sells telehealth access."
TITLE_ONLY = "title: Rick Astley - Never Gonna Give You Up (Official Video) (4K Remaster)\nchannel: Rick Astley"


def material(text: str = ARTICLE, *, ref: str = "web:abc", kind: str = "web", authority: str = "UNKNOWN") -> dict:
    return SourceMaterial("M1", ref, "Source", authority, kind, text).to_dict()


def exchange(assistant: str, *materials: dict) -> GrowthInput:
    return GrowthInput(origin=GrowthOrigin.CONVERSATION, reference="thr", run_id="run_1",
                       text=f"USER: 幫我看這篇\n\nSAI: {assistant}",
                       metadata={"source_material": list(materials)})


def evidence(summary: str, *, origin: str = "SOURCE_GROUNDED", **extra) -> dict:
    return {"target": "Medvi", "summary": summary, "stance": "SUPPORTS", "origin": origin,
            "rationale": "a durable fact about the company", **extra}


def grow(tmp_path: Path, payload: dict, growth_input: GrowthInput):
    engine, _ = engine_for(tmp_path, payload)
    return engine.grow(growth_input)


# 1. source says A, assistant says A -> grounded, with the source and the quote
def test_1_supported_claim_is_source_grounded(tmp_path: Path) -> None:
    out = grow(tmp_path, proposal(concepts=[concept("Medvi", origin="SOURCE_GROUNDED", material="M1",
                                                    description="founded in September 2024",
                                                    support="Medvi was founded in September 2024")]),
               exchange("Medvi 成立於 2024 年 9 月 [1]", material()))
    prov = out.created[0].provenance
    assert prov["origin"] == "SOURCE_GROUNDED" and prov["source_refs"] == ["web:abc"]
    assert "Medvi was founded in September 2024" in prov["support"]
    assert not out.downgraded


# 2. source says A, assistant hallucinates B -> never source evidence
def test_2_hallucinated_claim_cannot_be_evidence(tmp_path: Path) -> None:
    out = grow(tmp_path, proposal(concepts=[concept("Medvi")], evidence=[
        evidence("Medvi went public in 2025", material="M1", support="Medvi went public in 2025")]),
        exchange("Medvi 在 2025 年上市了 [1]", material()))
    assert [c.kind.value for c in out.created] == ["CONCEPT"]
    assert out.downgraded[0]["reason"].startswith("the quote is not in M1")
    assert any("not evidence" in r["reason"] for r in out.rejected)


# 3. source says A, assistant synthesizes C -> ASSISTANT_INFERENCE (kept as an idea)
def test_3_synthesis_stays_inference(tmp_path: Path) -> None:
    out = grow(tmp_path, proposal(concepts=[
        concept("Asset Light Arbitrage", origin="ASSISTANT_INFERENCE"),
        # mislabelled synthesis: a real quote, but the claim adds a figure the quote lacks
        concept("Capital Efficiency", origin="SOURCE_GROUNDED", material="M1",
                description="returns 400x on 20,000 dollars", support="with 20,000 dollars"),
    ]), exchange("我認為這是資產輕量化套利", material()))
    origins = {c.title: c.provenance["origin"] for c in out.created}
    assert origins == {"Asset Light Arbitrage": "ASSISTANT_INFERENCE", "Capital Efficiency": "ASSISTANT_INFERENCE"}
    assert "figures not in the quote: 400" in out.downgraded[0]["reason"]


# 4. no source -> inference
def test_4_no_source_is_inference(tmp_path: Path) -> None:
    out = grow(tmp_path, proposal(concepts=[concept("Thing", origin="SOURCE_GROUNDED", material="M1", support="x y z w")]),
               exchange("一般的想法"))
    assert out.created[0].provenance["origin"] == "ASSISTANT_INFERENCE"
    assert "no source material" in out.downgraded[0]["reason"]


# 5. the user's own statement keeps its provenance
def test_5_user_statement_preserved(tmp_path: Path) -> None:
    out = grow(tmp_path, proposal(concepts=[concept("My Pricing Rule", origin="USER_STATEMENT")]),
               exchange("好的", material()))
    assert out.created[0].provenance["origin"] == "USER_STATEMENT" and not out.downgraded


# 6. YouTube title/channel only: the title may be grounded; date/views/content may not
def test_6_metadata_only_grounds_title_not_invented_fields(tmp_path: Path) -> None:
    meta = material(TITLE_ONLY, ref="youtube:dQw4w9WgXcQ", kind="youtube_metadata")
    out = grow(tmp_path, proposal(
        concepts=[concept("Never Gonna Give You Up", origin="SOURCE_GROUNDED", material="M1",
                          description="an official video by Rick Astley",
                          support="Never Gonna Give You Up (Official Video)")],
        evidence=[evidence("uploaded in 2009 with over 1.5B views", material="M1", support="channel: Rick Astley"),
                  evidence("the video shows Rick dancing in a trench coat", material="M1",
                           support="the video shows Rick dancing")]),
        exchange("這支影片 2009 年上傳，超過 15 億次觀看 [1]", meta))
    assert [c.provenance["origin"] for c in out.created] == ["SOURCE_GROUNDED"]
    assert len(out.downgraded) == 2 and len([r for r in out.rejected if "not evidence" in r["reason"]]) == 2


# 7 + 8. a full (model-derived) transcript can ground a claim; its authority is its own
def test_7_8_transcript_supports_claims_and_keeps_authority(tmp_path: Path) -> None:
    tx = material("他說：先把庫存降到零，再談成長。", ref="youtube:lO1XvvsV5rE", kind="youtube", authority="MODEL_DERIVED")
    gi = exchange("影片提到先把庫存降到零 [1]", tx)
    engine, _ = engine_for(tmp_path, proposal(concepts=[concept("Zero Inventory First", origin="SOURCE_GROUNDED",
                                                                material="M1", support="先把庫存降到零")]))
    out = engine.grow(gi)
    assert out.created[0].provenance["source_refs"] == ["youtube:lO1XvvsV5rE"]
    prompt = engine.router.requests[0].prompt
    assert "authority MODEL_DERIVED" in prompt  # the extractor sees what the source is worth


# 9 + 10. a citation, or an earlier answer, is not support
def test_9_10_citation_or_stale_answer_quote_is_not_support(tmp_path: Path) -> None:
    stale = "YouTube metadata confirms it was uploaded in 2009"
    out = grow(tmp_path, proposal(evidence=[evidence(stale, material="M1", support=stale)]),
               exchange(f"{stale} [1]", material(TITLE_ONLY, ref="youtube:dQw4w9WgXcQ", kind="youtube_metadata")))
    assert not out.created and out.downgraded and any("not evidence" in r["reason"] for r in out.rejected)


# 11 + 12. recall never upgrades an inference, confirmed or not
def test_11_12_recalled_inference_is_labelled_a_hypothesis() -> None:
    items = [RecalledCandidate(id=f"c{i}", kind="CONCEPT", status=s, title="Idea", excerpt="x", score=1.0,
                               provenance_origin="ASSISTANT_INFERENCE") for i, s in enumerate(("CANDIDATE", "CONFIRMED"))]
    block = format_candidates(items)
    assert block.count("never evidence or a source") == 2
    assert "[S" not in block.split("\n", 1)[1]


# 14. the real bad candidate's claim, against what its turn actually acquired
def test_14_real_bad_candidate_fails_admission() -> None:
    summary = ("YouTube metadata confirms dQw4w9WgXcQ is Rick Astley's official 2009 re-upload of 'Never Gonna "
               "Give You Up', with >1.5B views—the definitive artifact of the Rickroll phenomenon.")
    meta = SourceMaterial("M1", "youtube:dQw4w9WgXcQ", "t", "UNKNOWN", "youtube_metadata", TITLE_ONLY)
    for quote in ("Rick Astley - Never Gonna Give You Up (Official Video)", summary):
        found, why = check_support(summary, "M1", quote, [meta])
        assert found is None and why
    # and with no support given at all (how it was actually proposed)
    assert check_support(summary, None, None, [meta])[0] is None


# 16. adapter-neutral: a PDF-like extraction is just another material with its own authority
def test_16_file_like_material(tmp_path: Path) -> None:
    pdf = material("Section 2. The warranty covers parts for 24 months.", ref="file:contract-v3", kind="pdf_text",
                   authority="USER_SUPPLIED")
    out = grow(tmp_path, proposal(concepts=[concept("Warranty Term", origin="SOURCE_GROUNDED", material="M1",
                                                    description="parts covered 24 months",
                                                    support="The warranty covers parts for 24 months.")]),
               exchange("保固 24 個月 [1]", pdf))
    assert out.created[0].provenance["source_refs"] == ["file:contract-v3"]


# 17. a retried background job does not grow twice
def test_17_retry_is_idempotent(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Medvi", origin="SOURCE_GROUNDED", material="M1",
                                                       support="Medvi was founded in September 2024")]))
    svc.material_resolver = lambda h: ARTICLE
    basis = [{"source_id": "web:abc", "content_hash": "h", "read_now": True, "read_status": "READ", "title": "A"}]
    first = svc.from_conversation(thread_id="t", run_id="run_r", user_text="u", assistant_text="a", knowledge_basis=basis)
    again = svc.from_conversation(thread_id="t", run_id="run_r", user_text="u", assistant_text="a", knowledge_basis=basis)
    assert len(first.created) == 1 and again.already_grown and len(svc.list_candidates()) == 1


def test_material_is_bounded_and_resolved_from_what_was_read(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal())
    svc.material_resolver = lambda h: "x" * 50_000 if h == "big" else None
    mats = svc.source_material([
        {"source_id": "web:big", "content_hash": "big", "read_now": True, "read_status": "READ"},
        {"source_id": "web:gone", "content_hash": "evicted", "read_now": True, "read_status": "READ"},
        {"source_id": "web:fail", "read_now": True, "read_status": "FAILED"},
        {"source_id": "source.ws", "object_id": "seg.1", "excerpt": "a workspace excerpt"},
    ])
    assert [m.ref for m in mats] == ["web:big", "source.ws"]  # evicted/failed material grounds nothing
    assert sum(len(m.text) for m in mats) <= 12_000

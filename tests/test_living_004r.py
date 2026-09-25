"""LIVING-004R — Multilingual Recall Correctness & Evidence Trace.

Candidate Recall (sai/runtime/candidate_recall.py) must:
1. match a Concept through its aliases (a Chinese question, an English concept);
2. ignore English stopwords when scoring (never in stored text or quotes);
3. rank by relevance first, with a small CONFIRMED preference that cannot
   outweigh one more matching term;
4. say a concept is challenged only from real linked CHALLENGES evidence, and
   say how well each challenge is supported;
5. show an edited candidate's current wording only — revised_from is lineage;
6. label a conversation-derived SOURCE_GROUNDED item with no checked quote
   「來源尚未核驗」 / "Source not yet verified" at read time, without touching it.

Synthetic isolated stores only (TEST-ISOLATION-001/002).
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

from sai.cognition.candidates import KnowledgeCandidateStore, grounding_status
from sai.cognition.capabilities import CognitivePlane
from sai.cognition.growth import GrowthEventStore
from sai.cognition.universe import UniverseRef
from sai.runtime.candidate_recall import MAX_CANDIDATES, format_candidates, retrieve_candidates
from sai.runtime.growth_service import GrowthService
from sai.runtime.lexical_bridge import scoring_tokens, tokenize

WS = "workspace.local-default"
CONV_RUN = "run_0123456789ab"
QUOTE = "M1 file:abc: The Heron survey starts on the north ridge."
GROUNDED = {"origin": "SOURCE_GROUNDED", "run_id": CONV_RUN, "source_refs": ["file:abc"], "support": QUOTE,
            "locator": "page:2", "source_authority": "USER_SUPPLIED", "representation": "file",
            "source_snapshot": {"attachment_id": "att_1", "snapshot_version": 1, "text_hash": "h" * 64,
                                "representation": "file"}}
LEGACY = {"origin": "SOURCE_GROUNDED", "run_id": CONV_RUN}  # pre-KNOWLEDGE-TRUST-002: no checked quote
USER = {"origin": "USER_STATEMENT", "run_id": CONV_RUN}


def _world(tmp_path: Path, ws: str = WS):
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand")
    growth = GrowthEventStore(persist=True, persist_dir=tmp_path / "grow")
    plane = CognitivePlane(UniverseRef.for_workspace(ws), candidates=store, growth=growth, run_id=CONV_RUN)
    svc = GrowthService(workspace_id=ws, candidates=store, growth=growth, enabled=True)
    return store, plane, svc


def _recall(svc: GrowthService, text: str, **kw: Any):
    return retrieve_candidates(request_text=text, owner=svc.ref, store=svc.candidates, **kw)


def _dir_hash(path: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(p for p in path.rglob("*") if p.is_file()):
        h.update(f.relative_to(path).as_posix().encode())
        h.update(f.read_bytes())
    return h.hexdigest()


# ------------------------------------------------------------ 1. aliases


def test_chinese_question_recalls_english_concept_through_its_alias(tmp_path: Path) -> None:
    _, plane, svc = _world(tmp_path)
    c = plane.propose_concept(canonical_name="Heron Field Research", description="Survey plots on the ridge.",
                              aliases=["蒼鷺田野調查"], provenance=dict(USER))
    assert [r.id for r in _recall(svc, "蒼鷺田野調查應該從哪裡開始？")] == [c.id]
    assert [r.id for r in _recall(svc, "Where does Heron field research start?")] == [c.id]


def test_missing_or_irrelevant_aliases_do_not_match(tmp_path: Path) -> None:
    _, plane, svc = _world(tmp_path)
    plane.propose_concept(canonical_name="Heron Field Research", description="Survey plots.",
                          provenance=dict(USER))  # no alias
    plane.propose_concept(canonical_name="Cash Flow", aliases=["現金流"], provenance=dict(USER))
    assert _recall(svc, "蒼鷺田野調查應該從哪裡開始？") == []


def test_aliases_do_not_leak_across_workspaces(tmp_path: Path) -> None:
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "shared")
    growth = GrowthEventStore(persist=False)
    theirs = CognitivePlane(UniverseRef.for_workspace("workspace.other"), candidates=store, growth=growth, run_id=CONV_RUN)
    theirs.propose_concept(canonical_name="Heron Field Research", aliases=["蒼鷺田野調查"], provenance=dict(USER))
    mine = GrowthService(workspace_id=WS, candidates=store, growth=growth, enabled=True)
    assert _recall(mine, "蒼鷺田野調查應該從哪裡開始？") == []


def test_alias_recall_survives_restart_and_revision(tmp_path: Path) -> None:
    _, plane, svc = _world(tmp_path)
    c = plane.propose_concept(canonical_name="Heron Field Research", description="old",
                              aliases=["蒼鷺田野調查"], provenance=dict(USER))
    svc.revise(c.id, fields={"description": "Survey starts at the north ridge."}, expected_revision=0)
    store2 = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand")
    svc2 = GrowthService(workspace_id=WS, candidates=store2, growth=GrowthEventStore(persist=False), enabled=True)
    [hit] = _recall(svc2, "蒼鷺田野調查應該從哪裡開始？")
    assert hit.id == c.id and "north ridge" in hit.excerpt
    assert store2.get(c.id).payload["aliases"] == ["蒼鷺田野調查"]
    assert store2.get(c.id).metadata["revision"] == 1


def test_growth_writes_bounded_model_derived_aliases(tmp_path: Path) -> None:
    from tests.test_living_003 import concept, conversation, proposal, service

    svc = service(tmp_path, proposal(concepts=[concept(
        "Heron Field Research", aliases=["蒼鷺田野調查", "  ", "x" * 200, 7, "Heron Field Research", "蒼鷺研究"])]))
    svc.run(conversation())
    [c] = svc.candidates.list()
    assert c.status == "CANDIDATE"
    assert c.payload["aliases"] == ["蒼鷺田野調查", "蒼鷺研究"]
    assert c.metadata["aliases_origin"] == "MODEL_DERIVED"


# ------------------------------------------------------------ 2. stopwords


def test_stopword_only_overlap_is_not_a_match(tmp_path: Path) -> None:
    _, plane, svc = _world(tmp_path)
    c = plane.propose_concept(canonical_name="Notes on the harbour", description="The ferry leaves at dawn.",
                              provenance=dict(USER))
    assert _recall(svc, "what is on the way for the team") == []
    assert [r.id for r in _recall(svc, "harbour ferry notes")] == [c.id]


def test_stopwords_touch_scoring_only_and_keep_terms(tmp_path: Path) -> None:
    assert "the" in tokenize("the harbour") and "the" not in scoring_tokens("the harbour")
    kept = scoring_tokens("Go and IT for Kubernetes")
    assert {"go", "it", "kubernetes"} <= kept and not {"and", "for"} & kept  # technical names survive
    assert scoring_tokens("現金流優先") == tokenize("現金流優先")  # CJK unchanged
    _, plane, svc = _world(tmp_path)
    c = plane.propose_concept(canonical_name="Go concurrency", description="Channels in Go.", provenance=dict(USER))
    assert [r.id for r in _recall(svc, "Go concurrency patterns")] == [c.id]


# ------------------------------------------------------------ 3. ranking


def test_confirmed_preferred_only_when_relevance_is_comparable(tmp_path: Path) -> None:
    _, plane, svc = _world(tmp_path)
    prov = plane.propose_concept(canonical_name="Heron survey plots", description="eleven plots", provenance=dict(USER))
    conf = plane.propose_concept(canonical_name="Heron survey ridge", description="north ridge", provenance=dict(USER))
    svc.confirm(conf.id)
    ranked = _recall(svc, "heron survey")
    assert [r.id for r in ranked] == [conf.id, prov.id]  # equal overlap (2): CONFIRMED first
    assert ranked[0].score - ranked[1].score == pytest.approx(0.5)

    strong = plane.propose_concept(canonical_name="Heron survey ridge plots map", description="north ridge plots",
                                   provenance=dict(USER))
    ranked = _recall(svc, "heron survey ridge plots map")
    assert ranked[0].id == strong.id  # 5 matching terms beat a confirmed item with 3


def test_irrelevant_confirmed_never_enters_and_limits_hold(tmp_path: Path) -> None:
    _, plane, svc = _world(tmp_path)
    off = plane.propose_concept(canonical_name="Cash flow first", description="budget rule", provenance=dict(USER))
    svc.confirm(off.id)
    rej = plane.propose_concept(canonical_name="Heron survey rejected", description="heron survey", provenance=dict(USER))
    svc.reject(rej.id)
    ids = [plane.propose_concept(canonical_name=f"Heron survey note {i}", description="heron survey",
                                 provenance=dict(USER)).id for i in range(6)]
    svc.revise(ids[0], fields={"description": "heron survey revised"}, expected_revision=0)
    got = [r.id for r in _recall(svc, "heron survey")]
    assert off.id not in got and rej.id not in got
    assert len(got) == MAX_CANDIDATES == len(set(got))


# ------------------------------------------------------------ 4. challenges


def test_challenge_indicator_reflects_real_linked_support(tmp_path: Path) -> None:
    _, plane, svc = _world(tmp_path)
    c = plane.propose_concept(canonical_name="Heron survey start", description="north ridge", provenance=dict(USER))
    other = plane.propose_concept(canonical_name="Cash flow", provenance=dict(USER))
    tid = c.payload["id"]
    plane.add_evidence(target_ref=tid, summary="The report says it starts in the south.", stance="CHALLENGES",
                       provenance=dict(GROUNDED))
    plane.add_evidence(target_ref=tid, summary="I think it starts elsewhere.", stance="CHALLENGES", provenance=dict(USER))
    plane.add_evidence(target_ref=tid, summary="Legacy challenge.", stance="CHALLENGES", provenance=dict(LEGACY))
    plane.add_evidence(target_ref=other.payload["id"], summary="Unrelated.", stance="CHALLENGES", provenance=dict(GROUNDED))
    plane.add_evidence(target_ref=tid, summary="Agrees.", stance="SUPPORTS", provenance=dict(GROUNDED))
    gone = plane.add_evidence(target_ref=tid, summary="Rejected challenge.", stance="CHALLENGES", provenance=dict(GROUNDED))
    svc.reject(gone.id) if svc.get_candidate(gone.id) and svc.get_candidate(gone.id).get("governable") else \
        svc.candidates.set_status(gone.id, "REJECTED")
    [hit] = _recall(svc, "heron survey start")
    assert hit.challenges == {"source_supported": 1, "user_raised": 1, "source_unverified": 1}
    line = format_candidates([hit])
    assert "challenged by 1 record with a checked source quote (USER_SUPPLIED)" in line
    assert "1 raised in conversation, not source-checked" in line
    assert "1 whose source was never verified" in line
    assert "challenged 3 times" not in line and "South" not in line


def test_no_challenge_indicator_without_linked_challenges(tmp_path: Path) -> None:
    _, plane, svc = _world(tmp_path)
    plane.propose_concept(canonical_name="Heron survey start", description="north ridge", provenance=dict(USER))
    [hit] = _recall(svc, "heron survey start")
    assert hit.challenges == {} and "challenged" not in format_candidates([hit])


# ------------------------------------------------------------ 5. edited lineage


def test_edited_grounded_candidate_recalls_current_wording_only(tmp_path: Path) -> None:
    from sai.runtime.context import ContextAssembler
    from sai.runtime.schema import SaiRequest
    from sai.runtime.session import ConversationSession

    _, plane, svc = _world(tmp_path)
    c = plane.propose_concept(canonical_name="Heron survey start", description="Starts on the north ridge.",
                              provenance=dict(GROUNDED))
    svc.revise(c.id, fields={"description": "Probably starts near the lake, as I recall."}, expected_revision=0)
    svc.confirm(c.id, expected_revision=1)
    before = _dir_hash(tmp_path)

    [hit] = _recall(svc, "heron survey start")
    line = format_candidates([hit])
    assert "near the lake" in line and "north ridge" not in line
    assert hit.provenance_origin == "USER_STATEMENT" and hit.source_authority is None
    assert "from a file the user supplied" not in line and QUOTE not in line
    assert "not externally verified" in line  # CONFIRMED stays human acceptance

    assembled = ContextAssembler(growth=svc).assemble(SaiRequest(input="heron survey start"), ConversationSession())
    assert "near the lake" in assembled.prompt
    assert QUOTE not in assembled.prompt and "page:2" not in assembled.prompt and "north ridge" not in assembled.prompt
    assert assembled.citation_catalog == []  # no phantom [S#] from a candidate
    assert _dir_hash(tmp_path) == before  # recall and assembly mutate nothing (no Knowledge / World write)
    stored = svc.candidates.get(c.id)
    assert stored.provenance["revised_from"]["support"] == QUOTE  # lineage kept
    assert stored.provenance["source_snapshot"] == GROUNDED["source_snapshot"]


def test_edited_grounded_challenge_is_not_source_supported(tmp_path: Path) -> None:
    _, plane, svc = _world(tmp_path)
    c = plane.propose_concept(canonical_name="Heron survey start", description="north ridge", provenance=dict(USER))
    ev = plane.add_evidence(target_ref=c.payload["id"], summary="The report says south.", stance="CHALLENGES",
                            provenance=dict(GROUNDED))
    # A CHALLENGES record is a change-record, not a node, so the UI cannot edit it
    # (GrowthService.revise refuses). Defence in depth: if the governed store
    # function ever reworded one, it would count by its CURRENT provenance.
    from sai.cognition.candidates import revise_candidate

    with pytest.raises(KeyError):
        svc.revise(ev.id, fields={"summary": "x"}, expected_revision=0)
    revise_candidate(svc.candidates, ev.id, fields={"summary": "I believe it says south."},
                     expected_revision=0, revised_by="user")
    [hit] = _recall(svc, "heron survey start")
    assert hit.challenges == {"user_raised": 1}


# ------------------------------------------------------------ 6. legacy label


def test_grounding_status_read_time_only(tmp_path: Path) -> None:
    store, plane, svc = _world(tmp_path)
    legacy = plane.propose_concept(canonical_name="Legacy grounded", provenance=dict(LEGACY))
    checked = plane.propose_concept(canonical_name="Checked grounded", provenance=dict(GROUNDED))
    activated = plane.propose_concept(canonical_name="From an imported source",
                                      provenance={"origin": "SOURCE_GROUNDED", "run_id": "20260901-101010-abcd",
                                                  "source_refs": ["notion:page1"]})
    user = plane.propose_concept(canonical_name="User said", provenance=dict(USER))
    # Real-data shape found in the read-only OQ-026 recount: pre-KNOWLEDGE-TRUST-002
    # Read-Now turns attached the read link's ref but never a checked quote.
    legacy_ref = plane.propose_concept(canonical_name="Legacy read-now grounded",
                                       provenance={**LEGACY, "source_refs": ["youtube:abcdefghijk"]})
    before = _dir_hash(tmp_path)
    assert grounding_status(store.get(legacy.id)) == "UNVERIFIED"
    assert grounding_status(store.get(legacy_ref.id)) == "UNVERIFIED"  # a ref is not a checked quote
    assert grounding_status(store.get(checked.id)) == "QUOTE_CHECKED"
    assert grounding_status(store.get(activated.id)) == "ACTIVATED_SOURCE"
    assert grounding_status(store.get(user.id)) is None
    view = svc.get_candidate(legacy.id)
    assert view["grounding"] == "UNVERIFIED" and view["provenance"]["origin"] == "SOURCE_GROUNDED"
    assert svc.get_candidate(checked.id)["grounding"] == "QUOTE_CHECKED"
    hits = _recall(svc, "legacy grounded")
    assert {h.id for h in hits} == {legacy.id, legacy_ref.id}
    assert all("its source was never verified" in format_candidates([h]) for h in hits)
    assert _dir_hash(tmp_path) == before  # read-time only: no row rewritten


def test_inspector_shows_the_unverified_source_label_in_both_languages() -> None:
    root = Path(__file__).resolve().parents[1]
    src = (root / "ui" / "src" / "features" / "knowledge-universe" / "PersonalUniversePanel.tsx").read_text(encoding="utf-8")
    assert "來源尚未核驗" in src and "Source not yet verified" in src
    assert "candidate.grounding === 'UNVERIFIED'" in src

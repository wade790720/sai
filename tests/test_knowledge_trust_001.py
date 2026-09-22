"""KNOWLEDGE-TRUST-001 — Epistemic Weighting & Source Authority.

被儲存 != 正確. 被檢索到 != 高可信. 被確認 != 外部證實. 有 citation != 來源可靠.
多個 transcript variants != 多個獨立證據. 模型推論 != Evidence.

Retrieval relevance (knowledge_retriever.py, candidate_recall.py — untouched
by this ticket) answers "should Sai see this item?". This suite is about the
separate question this ticket adds: "how strongly may Sai rely on / phrase
this item?" — derived read-only from existing metadata, never a new scalar
trust score.

Isolated fakes, same style as test_runtime_chat_001.py. No real data touched.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from sai.cognition.candidates import CandidateKind, reject_candidate
from sai.cognition.growth_engine import GrowthInput, GrowthOrigin
from sai.runtime.candidate_recall import (
    RECALLABLE_KINDS,
    RecalledCandidate,
    format_candidates,
    retrieve_candidates,
)
from sai.runtime.citations import (
    build_citation_catalog,
    contains_internal_syntax,
    finalize_citations,
    format_knowledge_for_prompt,
)
from sai.runtime.context import ContextAssembler, EPISTEMIC_CONTRACT
from sai.runtime.epistemics import (
    Authority,
    VerificationState,
    group_independence,
    independence_key_for_source_metadata,
    profile_for_source,
)
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from sai.vocabulary import CONFIRMED_STATUS
from tests.test_living_003 import concept, proposal, service


@dataclass
class _Item:
    scope_id: str = "workspace.local-default"
    bundle_id: str = "b1"
    object_id: str = "seg.0"
    source_id: str = "source.a"
    type: str = "SOURCE"
    title: str = "item"
    excerpt: str = "excerpt"
    score: float = 1.0

    def to_ref(self) -> dict[str, Any]:
        return {
            "scope_id": self.scope_id,
            "bundle_id": self.bundle_id,
            "object_id": self.object_id,
            "source_id": self.source_id,
        }


# =====================================================================
# 1. USER_STORED / uncertain workspace note
# =====================================================================


def test_workspace_note_labelled_stored_not_established_fact() -> None:
    item = _Item(source_id="source.lucky", title="幸運的習慣", excerpt="運氣是可以練習的")
    catalog = build_citation_catalog(
        [item],
        kind_by_source={"source.lucky": "OTHER"},
        metadata_by_source={"source.lucky": {}},
    )
    entry = catalog[0]
    assert entry["source_label"] == "你儲存的筆記"
    assert entry["authority"] == Authority.UNKNOWN.value
    assert entry["verification_state"] == VerificationState.UNKNOWN.value

    block = format_knowledge_for_prompt(catalog)
    item_line = next(ln for ln in block.splitlines() if ln.startswith("[S1]"))
    assert "authority=UNKNOWN" in item_line
    assert "verification=VERIFIED" not in item_line


# =====================================================================
# 2. CONFIRMED personal principle — user-adopted, not externally verified
# =====================================================================


def test_confirmed_candidate_is_user_adopted_not_verified() -> None:
    recalled = RecalledCandidate(
        id="cand_1", kind="CONCEPT", status=CONFIRMED_STATUS, title="價值閉環", excerpt="…", score=3.0
    )
    block = format_candidates([recalled])
    assert "[CONCEPT | status=CONFIRMED | 價值閉環]" in block
    assert "not externally verified" in block
    assert "已驗證的事實" not in block
    assert "verified fact" not in block.lower()


# =====================================================================
# 3. MODEL_DERIVED YouTube transcript — authority survives end-to-end
# =====================================================================


def test_model_derived_authority_survives_retrieval_to_citation() -> None:
    item = _Item(source_id="source.yt", title="法規縫隙創業 訪談", excerpt="…")
    catalog = build_citation_catalog(
        [item],
        kind_by_source={"source.yt": "TRANSCRIPT"},
        metadata_by_source={"source.yt": {"transcript_authority": "MODEL_DERIVED"}},
    )
    entry = catalog[0]
    assert entry["authority"] == "MODEL_DERIVED"
    assert entry["source_label"] == "模型轉錄"
    assert entry["verification_state"] == "UNVERIFIED"

    block = format_knowledge_for_prompt(catalog)
    item_line = next(ln for ln in block.splitlines() if ln.startswith("[S1]"))
    assert "authority=MODEL_DERIVED" in item_line
    assert "PLATFORM_VERIFIED" not in item_line

    # survives finalize_citations (the citation-preview leg) unchanged
    _text, citations, _rejected = finalize_citations("聲稱一件事。[S1]", catalog)
    assert citations[0]["authority"] == "MODEL_DERIVED"
    assert citations[0]["source_label"] == "模型轉錄"


# =====================================================================
# 4. USER_SUPPLIED transcript/note — not upgraded to factual authority
# =====================================================================


def test_user_supplied_stays_unverified() -> None:
    profile = profile_for_source(
        metadata={"transcript_authority": "USER_SUPPLIED"}, source_kind="TRANSCRIPT", source_id="s1"
    )
    assert profile.authority == Authority.USER_SUPPLIED
    assert profile.verification_state == VerificationState.UNVERIFIED
    assert profile.source_label == "使用者提供"


# =====================================================================
# 5. PLATFORM_VERIFIED — stronger language only because metadata says so
# =====================================================================


def test_platform_verified_only_when_metadata_says_so() -> None:
    verified = profile_for_source(
        metadata={"transcript_authority": "PLATFORM_VERIFIED"}, source_kind="TRANSCRIPT", source_id="s1"
    )
    assert verified.verification_state == VerificationState.VERIFIED
    assert verified.source_label == "已驗證來源"

    unknown = profile_for_source(metadata={}, source_kind="TRANSCRIPT", source_id="s2")
    assert unknown.verification_state != VerificationState.VERIFIED


# =====================================================================
# 6. ASSISTANT_INFERENCE Candidate — recallable, never evidence, never [S#]
# =====================================================================


def test_assistant_inference_never_becomes_evidence_via_recall(tmp_path: Path) -> None:
    assert CandidateKind.EVIDENCE not in RECALLABLE_KINDS, (
        "EVIDENCE is never recallable at all — repeated recall of an "
        "ASSISTANT_INFERENCE concept cannot promote it into Evidence"
    )

    svc = service(tmp_path, proposal(concepts=[concept("一個推論出的概念", origin="ASSISTANT_INFERENCE")]))
    outcome = svc.run(
        GrowthInput(
            origin=GrowthOrigin.CONVERSATION,
            text="a stray thought",
            reference="thr_1",
            run_id="run_1",
        )
    )
    assert outcome.changed
    recalled = svc.recall("一個推論出的概念")
    assert recalled and recalled[0].title == "一個推論出的概念"

    assembled_candidates_block = format_candidates(recalled)
    item_line = next(ln for ln in assembled_candidates_block.splitlines() if ln.startswith("[CONCEPT"))
    assert "[S" not in item_line


# =====================================================================
# 7. conflicting Workspace note vs model-derived source stays visible
# =====================================================================


def test_conflicting_items_both_kept_not_silently_resolved() -> None:
    note = _Item(source_id="source.note", object_id="seg.0", title="筆記：早起才有效率")
    transcript = _Item(source_id="source.yt2", object_id="seg.1", title="訪談：早起沒有科學根據")
    catalog = build_citation_catalog(
        [note, transcript],
        kind_by_source={"source.note": "OTHER", "source.yt2": "TRANSCRIPT"},
        metadata_by_source={
            "source.note": {},
            "source.yt2": {"transcript_authority": "MODEL_DERIVED"},
        },
    )
    # Relevance-based retrieval keeps BOTH — authority does not pick a winner.
    assert len(catalog) == 2
    assert "disagree" in EPISTEMIC_CONTRACT.lower()
    assert "silently picking one side" in EPISTEMIC_CONTRACT


# =====================================================================
# 8. same-video transcript variants = one independence group
# =====================================================================


def test_same_video_variants_are_one_independence_group() -> None:
    variant_a = _Item(source_id="source.v1", object_id="seg.a", title="轉錄版本 A")
    variant_b = _Item(source_id="source.v2", object_id="seg.b", title="轉錄版本 B")
    same_ref = {"source_envelope": {"external_ref": "youtube:vid123"}}
    catalog = build_citation_catalog(
        [variant_a, variant_b],
        kind_by_source={"source.v1": "TRANSCRIPT", "source.v2": "TRANSCRIPT"},
        metadata_by_source={"source.v1": same_ref, "source.v2": same_ref},
    )
    assert catalog[0]["independence_key"] == catalog[1]["independence_key"] == "youtube:vid123"

    groups = group_independence(catalog)
    assert len(groups) == 1
    assert set(next(iter(groups.values()))) == {"S1", "S2"}

    block = format_knowledge_for_prompt(catalog)
    assert "group=G1" in block
    assert block.count("group=G1") == 2


# =====================================================================
# 9. multiple Evidence rows from one source: support count != independence
# =====================================================================


def test_support_count_does_not_inflate_independence_count() -> None:
    same_ref = {"source_envelope": {"external_ref": "youtube:vidZ"}}
    items = [_Item(source_id=f"source.z{i}", object_id=f"seg.{i}") for i in range(3)]
    catalog = build_citation_catalog(
        items,
        kind_by_source={f"source.z{i}": "TRANSCRIPT" for i in range(3)},
        metadata_by_source={f"source.z{i}": same_ref for i in range(3)},
    )
    groups = group_independence(catalog)
    assert len(groups) == 1, "one independence group"
    assert len(next(iter(groups.values()))) == 3, "even though three items support it"


# =====================================================================
# 10-11. authority UNKNOWN / no metadata at all — safe defaults
# =====================================================================


def test_unknown_authority_renders_citation_without_inferred_verification() -> None:
    item = _Item(source_id="source.x")
    catalog = build_citation_catalog(
        [item], kind_by_source={"source.x": "OTHER"}, metadata_by_source={"source.x": {"transcript_authority": "bogus"}}
    )
    assert catalog  # citation still rendered
    assert catalog[0]["authority"] == Authority.UNKNOWN.value
    assert catalog[0]["verification_state"] == VerificationState.UNKNOWN.value


def test_no_metadata_at_all_is_safe() -> None:
    item = _Item(source_id="source.bare")
    catalog = build_citation_catalog([item])  # no kind_by_source, no metadata_by_source
    assert catalog[0]["authority"] == Authority.UNKNOWN.value
    assert catalog[0]["verification_state"] == VerificationState.UNKNOWN.value
    assert catalog[0]["independence_key"] == "source.bare"


# =====================================================================
# 12. REJECTED Knowledge excluded from candidate recall
# =====================================================================


def test_rejected_candidate_excluded_from_recall(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("一個會被拒絕的概念")]))
    result = svc.run(GrowthInput(origin=GrowthOrigin.CONVERSATION, text="x", reference="r", run_id="run_rej"))
    assert result.changed
    created_id = result.created[0].id
    reject_candidate(svc.candidates, created_id, rejected_by="user", reason="not useful")

    recalled = retrieve_candidates(request_text="一個會被拒絕的概念", owner=svc.ref, store=svc.candidates)
    assert all(c.id != created_id for c in recalled)


# =====================================================================
# 13. retrieval wiring regression — metadata flows without breaking selection
# =====================================================================


@dataclass
class _FakeSource:
    id: str
    uri: Optional[str] = None
    source_kind: str = "OTHER"
    metadata: dict = field(default_factory=dict)


@dataclass
class _FakeBundle:
    sources: list = field(default_factory=list)


class _FakeStore:
    def __init__(self, sources: list[_FakeSource]) -> None:
        self._sources = sources

    def list_bundles(self, *, scope_id: str) -> list[_FakeBundle]:
        return [_FakeBundle(sources=self._sources)]


class _FakeRetriever:
    def __init__(self, store: _FakeStore, items: list[Any]) -> None:
        self.store = store
        self._items = items

    def retrieve(self, **_kwargs: Any) -> list[Any]:
        return self._items


def test_epistemic_wiring_does_not_drop_relevant_workspace_items() -> None:
    item = _Item(source_id="source.lucky", title="幸運的習慣", excerpt="運氣可以練習")
    fake_store = _FakeStore(
        [_FakeSource(id="source.lucky", source_kind="OTHER", metadata={"transcript_authority": "USER_SUPPLIED"})]
    )
    assembler = ContextAssembler(knowledge_retriever=_FakeRetriever(fake_store, [item]))
    assembled = assembler.assemble(SaiRequest(input="幸運的習慣是什麼"), ConversationSession())

    assert len(assembled.citation_catalog) == 1, "the relevant item is still retrievable end-to-end"
    entry = assembled.citation_catalog[0]
    assert entry["title"] == "幸運的習慣"
    assert entry["authority"] == "USER_SUPPLIED"
    # source_kind=OTHER (a plain workspace note) outranks the generic
    # USER_SUPPLIED label — still an accurate, not-upgraded description.
    assert entry["source_label"] == "你儲存的筆記"


# =====================================================================
# 14. RUNTIME-CHAT-001 citation regression — no [SOURCE | ...] leakage
# =====================================================================


def test_no_source_pipe_leakage_with_epistemic_fields_present() -> None:
    item = _Item(source_id="source.mvp", title="Sai MVP Working Agreement")
    catalog = build_citation_catalog(
        [item],
        kind_by_source={"source.mvp": "notion"},
        metadata_by_source={"source.mvp": {}},
    )
    block = format_knowledge_for_prompt(catalog)
    assert contains_internal_syntax(block) is False
    assert "[SOURCE |" not in block

    text, citations, rejected = finalize_citations(
        "根據 [SOURCE | Sai MVP Working Agreement] 的原則。[S1]", catalog
    )
    assert not contains_internal_syntax(text)
    assert "[1]" in text
    assert citations[0]["label"] == "來源"  # legacy human type label untouched
    assert "authority" in citations[0]  # new epistemic field present
    assert rejected == []

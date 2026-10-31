"""LIB-GROWTH-DOMAIN-CANDIDATES-001: growth builds domain candidates; reorg decides formal domains.

Mock only: in-memory stores and a fake router. No provider is called.

GateGuard facts for this new file:
1. Callers: pytest discovery collects this module (no production import). Behavior under test is
   called from sai/runtime/domain_formation.py evaluate_source_growth and
   sai/knowledge/library_reorg.py reorganize/_write (acceptance contract for this ticket).
2. Search: only tests/test_lib_growth_domain_cap_001.py covers growth-domain caps; no
   test_lib_growth_domain_candidates_001.py exists. Design draft is docs/reports only.
3. Data: in-memory DomainSignalStore/DomainCandidateStore and tmp_path library shelves via
   tests.knowledge.test_library_reorg._setup. No real data/ reads. Synthetic labels
   (e.g. 酸種麵包) and independence keys (doc:a); ISO timestamps come from store helpers.
4. User instruction: execute LIB-GROWTH-DOMAIN-CANDIDATES-001 — growth builds candidates not
   formal domains; reorg proposes formal domains from candidates; prior growth domains may be
   merge/rename; needs_shelf candidates have their own state and do not consume slots.
"""

from __future__ import annotations

import pytest

from sai.cognition.growth import GrowthDelta
from sai.cognition.growth_engine import GrowthOutcome
from sai.knowledge.library_reorg import LibraryReorg, ReorgError, MAX_DOMAINS
from sai.runtime.domain_candidate import DomainObservation, SupportKind
from sai.runtime.domain_formation import CANDIDATE_KIND, CANDIDATE_STATUS_NEEDS_SHELF, CANDIDATE_STATUS_OPEN
from sai.runtime.domain_signal import candidate_status, is_growth_candidate
from sai.vocabulary import CONFIRMED_STATUS
from tests.knowledge.test_library_reorg import FILES, FakeRouter, _html, _ok, _reply, _setup
from tests.test_lib_growth_domain_cap_001 import _grow, _labels
from tests.test_world_001b import WORKSPACE, _fake_concept, _service


def test_growth_builds_candidates_not_formal_domains():
    _context, signals, domains, formation = _service()
    _grow(formation, "酸種麵包", "a", "b")
    _grow(formation, "番茄栽培", "c", "d")
    assert _labels(domains) == []
    assert len(domains.list_active(workspace_id=WORKSPACE)) == 0
    bread = signals.find_by_label(workspace_id=WORKSPACE, label="酸種麵包")
    tomato = signals.find_by_label(workspace_id=WORKSPACE, label="番茄栽培")
    assert is_growth_candidate(bread) and is_growth_candidate(tomato)
    assert candidate_status(bread) == CANDIDATE_STATUS_OPEN
    assert {"doc:a", "doc:b"} <= set(bread.independence_keys)
    assert bread.metadata.get("kind") == CANDIDATE_KIND


def test_growth_accumulates_candidates_past_max_domains_without_taking_slots():
    _context, signals, domains, formation = _service()
    for i, label in enumerate(["內科護理", "烘焙", "園藝", "理財", "程式", "健康", "行銷", "攝影"]):
        domains.form_or_reinforce(
            workspace_id=WORKSPACE,
            label=label,
            observation=DomainObservation(
                support_kind=SupportKind.EXPLICIT_USER_NAMED,
                observation_ref=f"seed_{i}",
            ),
        )
    assert len(_labels(domains)) == MAX_DOMAINS
    outcome = GrowthOutcome(delta=GrowthDelta(concepts_added=1), created=[_fake_concept("睡眠衛生")])
    result = formation.evaluate_source_growth(outcome, source_ref="doc:z1", run_id="run_z1")
    formation.evaluate_source_growth(outcome, source_ref="doc:z2", run_id="run_z2")
    assert len(_labels(domains)) == MAX_DOMAINS
    assert result.formed == [] and result.placements == []
    assert any(c["label"] == "睡眠衛生" for c in result.candidates)
    waiting = signals.find_by_label(workspace_id=WORKSPACE, label="睡眠衛生")
    assert is_growth_candidate(waiting)
    assert candidate_status(waiting) == CANDIDATE_STATUS_OPEN
    assert {"doc:z1", "doc:z2"} <= set(waiting.independence_keys)


def test_growth_candidate_labels_still_join_by_concept_key_and_core_overlap():
    _context, signals, domains, formation = _service()
    _grow(formation, "酸種麵包", "a", "b")
    _grow(formation, "酸種麵包配方", "c", "d")
    assert _labels(domains) == []
    assert signals.find_by_label(workspace_id=WORKSPACE, label="酸種麵包") is not None
    assert signals.find_by_label(workspace_id=WORKSPACE, label="酸種麵包配方") is None
    joined = signals.find_by_label(workspace_id=WORKSPACE, label="酸種麵包")
    assert {"doc:c", "doc:d"} <= set(joined.independence_keys)


def test_reorg_proposes_formal_domain_from_growth_candidates(tmp_path):
    library, _s, ids, _v = _setup(tmp_path, FILES)
    a = ids["note.html"]
    from sai.runtime.domain_signal import DomainSignalStore

    signals = DomainSignalStore(persist=False)
    signals.record(
        workspace_id=WORKSPACE,
        label="護理",
        origin="INFERRED",
        reason="source-grounded concept from an activated source",
        independence_key="doc:note",
        metadata={"kind": CANDIDATE_KIND, "origin": "growth", "status": CANDIDATE_STATUS_OPEN},
    )
    library.domain_signals = signals
    reorg = LibraryReorg(
        library,
        router=FakeRouter(
            _reply(
                {
                    "source_id": a,
                    "domain": "護理",
                    "topic": "高血壓",
                    "title": "高血壓護理",
                    "reason": "r",
                }
            )
        ),
        domain_signals=signals,
    )
    out = reorg.reorganize(consent=_ok(reorg))
    assert out["ok"] and out["counts"].get("needs_shelf", 0) == 0
    (proposal,) = out["proposals"]
    assert proposal["to"]["domain"] == "護理"
    assert "needs_shelf" not in proposal
    assert "merged_from" not in proposal
    assert reorg.accept(proposal["id"])["code"]
    assert library._current(a)["domain"] == "護理"
    assert "護理" in {d["domain"] for d in library.tree()["domains"]}


def test_prior_growth_built_domains_can_be_proposed_for_merge_or_rename(tmp_path):
    files = {**FILES, **{f"drop/x{i}.html": _html(f"x{i}", "t") for i in range(8)}}
    library, _s, ids, _v = _setup(tmp_path, files)
    others = sorted(sid for path, sid in ids.items() if path.startswith("x"))
    from sai.knowledge.library_reorg import Codes

    # Related pair (core overlap ≥ 2): 酸種麵包配方 → rename into 酸種麵包. Unrelated names stay put.
    growth_names = ["酸種麵包配方", "番茄技巧筆記", "指數策略分析", "單元覆蓋報告", "跑步計畫表單", "電子報文案", "曝光三角基礎", "港口年表整理"]
    codes = Codes(library)
    for name, sid in zip(growth_names, others):
        # Sai-placed growth shelves with codes (Owner never confirmed these domains).
        library.shelve(sid, by="sai", reason="promote", domain=name, topic="t")
        codes.ensure(name, "t", sid)
    library.domains = _GrowthDomains(growth_names)
    a = ids["note.html"]
    reorg = LibraryReorg(
        library,
        router=FakeRouter(
            _reply(
                {
                    "source_id": a,
                    "domain": "酸種麵包",
                    "topic": "配方",
                    "title": "酸種筆記",
                    "reason": "r",
                }
            )
        ),
    )
    out = reorg.reorganize(consent=_ok(reorg))
    assert out["counts"]["needs_shelf"] == 0 and out["counts"]["merged"] == 1
    (proposal,) = out["proposals"]
    assert proposal["to"]["domain"] == "酸種麵包"
    assert proposal["merged_from"]["domain"] == "酸種麵包配方"
    assert proposal["reason"].startswith("併入 酸種麵包 / 配方，原名 酸種麵包配方")
    assert proposal.get("rename_domain") == "酸種麵包配方"
    done = reorg.accept(proposal["id"])
    assert done["code"]
    assert library._current(a)["domain"] == "酸種麵包"


def test_unrelated_growth_domain_is_not_renamed_when_no_lexical_match(tmp_path):
    """拿不準就不合併: full growth tree + unrelated propose → needs_shelf, never rename_domain."""
    files = {**FILES, **{f"drop/x{i}.html": _html(f"x{i}", "t") for i in range(8)}}
    library, _s, ids, _v = _setup(tmp_path, files)
    others = sorted(sid for path, sid in ids.items() if path.startswith("x"))
    from sai.knowledge.library_reorg import Codes

    growth_names = ["酸種配方", "番茄技巧", "指數策略", "單元覆蓋", "跑步計畫", "電子報文", "曝光三角", "港口年表"]
    codes = Codes(library)
    for name, sid in zip(growth_names, others):
        library.shelve(sid, by="sai", reason="promote", domain=name, topic="t")
        codes.ensure(name, "t", sid)
    library.domains = _GrowthDomains(growth_names)
    a = ids["note.html"]
    reorg = LibraryReorg(
        library,
        router=FakeRouter(
            _reply(
                {
                    "source_id": a,
                    "domain": "烘焙",
                    "topic": "麵包",
                    "title": "酸種筆記",
                    "reason": "r",
                }
            )
        ),
    )
    out = reorg.reorganize(consent=_ok(reorg))
    assert out["counts"]["needs_shelf"] == 1 and out["counts"]["merged"] == 0
    (proposal,) = out["proposals"]
    assert proposal["needs_shelf"] == "no_free_domain_code"
    assert "rename_domain" not in proposal and "merged_from" not in proposal


def test_owner_confirmed_domain_is_never_auto_merged_or_renamed(tmp_path):
    files = {**FILES, **{f"drop/x{i}.html": _html(f"x{i}", "t") for i in range(8)}}
    library, _s, ids, _v = _setup(tmp_path, files)
    others = sorted(sid for path, sid in ids.items() if path.startswith("x"))
    names = ["內科護理", "烘焙", "園藝", "理財", "程式", "健康", "行銷", "攝影"]
    for name, sid in zip(names, others):
        library.reshelve(sid, domain=name, topic="t")
    library.domains = _GrowthDomains(names, confirmed=set(names))
    a = ids["note.html"]
    reorg = LibraryReorg(
        library,
        router=FakeRouter(
            _reply(
                {
                    "source_id": a,
                    "domain": "天文",
                    "topic": "觀星",
                    "title": "望遠鏡",
                    "reason": "r",
                }
            )
        ),
    )
    out = reorg.reorganize(consent=_ok(reorg))
    assert out["counts"]["needs_shelf"] == 1 and out["counts"]["merged"] == 0
    (proposal,) = out["proposals"]
    assert proposal["needs_shelf"] == "no_free_domain_code"
    assert "merged_from" not in proposal
    with pytest.raises(ReorgError) as err:
        reorg.accept(proposal["id"])
    assert err.value.code == "no_free_domain_code"


def test_needs_shelf_candidates_have_own_state_and_do_not_consume_slots(tmp_path):
    files = {**FILES, **{f"drop/x{i}.html": _html(f"x{i}", "t") for i in range(8)}}
    library, _s, ids, _v = _setup(tmp_path, files)
    others = sorted(sid for path, sid in ids.items() if path.startswith("x"))
    names = ["健康醫療", "運動健身", "烹飪烘焙", "投資理財", "園藝生活", "程式設計", "行銷", "歷史人文"]
    for name, sid in zip(names, others):
        library.reshelve(sid, domain=name, topic="入門")
    from sai.runtime.domain_signal import DomainSignalStore

    signals = DomainSignalStore(persist=False)
    signals.record(
        workspace_id=WORKSPACE,
        label="攝影",
        origin="INFERRED",
        reason="source-grounded concept from an activated source",
        independence_key="doc:note",
        metadata={"kind": CANDIDATE_KIND, "origin": "growth", "status": CANDIDATE_STATUS_OPEN},
    )
    library.domain_signals = signals
    a, b = ids["note.html"], ids["n2.html"]
    reorg = LibraryReorg(
        library,
        router=FakeRouter(
            _reply(
                {
                    "source_id": a,
                    "domain": "攝影",
                    "topic": "曝光三角",
                    "title": "曝光",
                    "reason": "r",
                },
                {
                    "source_id": b,
                    "domain": "攝影",
                    "topic": "構圖",
                    "title": "三分法",
                    "reason": "r",
                },
            )
        ),
        domain_signals=signals,
    )
    out = reorg.reorganize(consent=_ok(reorg))
    assert out["counts"]["needs_shelf"] == 2 and out["counts"]["merged"] == 0
    assert len([d for d in library.tree()["domains"] if d["domain"] not in ("未分類",)]) == 8
    waiting = signals.find_by_label(workspace_id=WORKSPACE, label="攝影")
    assert is_growth_candidate(waiting)
    assert candidate_status(waiting) == CANDIDATE_STATUS_NEEDS_SHELF
    for proposal in out["proposals"]:
        assert proposal["needs_shelf"] == "no_free_domain_code"
        assert "merged_from" not in proposal


def test_single_word_overlap_still_needs_a_shelf_not_a_merge(tmp_path):
    """Gold / merge threshold must not loosen (CAP-001 cost accepted)."""
    files = {**FILES, **{f"drop/x{i}.html": _html(f"x{i}", "t") for i in range(8)}}
    library, _s, ids, _v = _setup(tmp_path, files)
    others = sorted(sid for path, sid in ids.items() if path.startswith("x"))
    names = ["健康醫療", "運動健身", "烹飪烘焙", "投資理財", "園藝生活", "程式設計", "行銷", "歷史人文"]
    for name, sid in zip(names, others):
        library.reshelve(sid, domain=name, topic="入門")
    a = ids["note.html"]
    reorg = LibraryReorg(
        library,
        router=FakeRouter(
            _reply(
                {
                    "source_id": a,
                    "domain": "健康",
                    "topic": "睡眠",
                    "title": "睡眠衛生",
                    "reason": "r",
                }
            )
        ),
    )
    out = reorg.reorganize(consent=_ok(reorg))
    assert out["counts"]["merged"] == 0 and out["counts"]["needs_shelf"] == 1


class _GrowthDomains:
    """Minimal DomainCandidateStore stand-in for rename eligibility in reorg tests."""

    def __init__(self, labels: list[str], confirmed: set[str] | None = None) -> None:
        self._labels = list(labels)
        self._confirmed = set(confirmed or ())

    def list_active(self, workspace_id: str = "", limit: int = 500):
        return [self._row(label) for label in self._labels]

    def list_all(self, workspace_id: str = "", limit: int = 500):
        return self.list_active(workspace_id=workspace_id, limit=limit)

    def get(self, domain_id: str):
        for row in self.list_active():
            if row.id == domain_id:
                return row
        return None

    def _row(self, label: str):
        from types import SimpleNamespace

        from sai.runtime.domain_candidate import normalize_label
        from sai.vocabulary import CANDIDATE_STATUS

        lifecycle = CONFIRMED_STATUS if label in self._confirmed else CANDIDATE_STATUS
        return SimpleNamespace(
            id=f"dom_{normalize_label(label)}",
            label=label,
            normalized_label=normalize_label(label),
            aliases=[],
            display_name=None,
            lifecycle=lifecycle,
            workspace_id=WORKSPACE,
            origin_mix={SupportKind.SOURCE_GROUNDED_SIGNAL.value: 2},
            independence_groups=[],
            supporting_knowledge_refs=[],
        )

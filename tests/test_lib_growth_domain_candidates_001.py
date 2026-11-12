"""LIB-GROWTH-DOMAIN-CANDIDATES-001: growth builds domain candidates (signals), never formal regions.

Mock only: in-memory stores. No provider is called. A source gets a region when the Owner accepts a
placement suggestion (tests/knowledge/test_library_reorg.py).
"""

from __future__ import annotations

from sai.cognition.growth import GrowthDelta
from sai.cognition.growth_engine import GrowthOutcome
from sai.runtime.domain_candidate import DomainObservation, SupportKind
from sai.runtime.domain_formation import CANDIDATE_KIND, CANDIDATE_STATUS_OPEN, MAX_DOMAINS
from sai.runtime.domain_signal import candidate_status, is_growth_candidate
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

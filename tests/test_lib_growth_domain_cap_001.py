"""LIB-GROWTH-DOMAIN-CAP-001: lexical join and the region cap; growth candidates (CANDIDATES-001).

Mock only: in-memory stores and a fake router. No provider is called.
Existing pytest module (collected by pytest). No real data/ IO.
"""

from __future__ import annotations

import pytest

from sai.cognition.growth import GrowthDelta
from sai.cognition.growth_engine import GrowthOutcome
from sai.vocabulary import CONFIRMED_STATUS
from tests.test_world_001b import WORKSPACE, _fake_concept, _service


def _grow(formation, label: str, *sources: str) -> None:
    """One concept with this title, grown from each independent source in turn."""
    for source in sources:
        outcome = GrowthOutcome(delta=GrowthDelta(concepts_added=1), created=[_fake_concept(label)])
        formation.evaluate_source_growth(outcome, source_ref=f"doc:{source}", run_id=f"run_{source}")


def _labels(domains) -> list[str]:
    return sorted(d.label for d in domains.list_active(workspace_id=WORKSPACE))


# Round 3 regression guard: the independent check found these wrong joins (one shared head word).
WRONG_JOINS = [
    ("機器學習", "語言學習"),
    ("Machine Learning", "Language Learning"),
    ("健康管理", "財務管理"),
    ("咖啡烘焙", "麵包烘焙"),
    ("投資", "AI投資"),
    ("Python", "Python snake care"),
    ("Project Management", "Time Management"),
]


def _signal_labels(signals) -> list[str]:
    return sorted({s.label for s in signals.list_recent(workspace_id=WORKSPACE, limit=500)})


@pytest.mark.parametrize("first, second", WRONG_JOINS)
def test_two_subjects_that_share_one_word_stay_two_candidate_labels(first, second):
    _context, signals, domains, formation = _service()
    _grow(formation, first, "a", "b")
    _grow(formation, second, "c", "d")
    assert _labels(domains) == []
    assert _signal_labels(signals) == sorted([first, second])


@pytest.mark.parametrize("first, second", [
    ("酸種麵包", "酸種麵包配方"),  # shared words
    ("Sourdough Starter", "sourdough starter feeding"),
    ("人工智慧", "AI"),  # the concept-key synonym table
])
def test_a_near_synonym_grown_later_joins_the_first_candidate_label(first, second):
    _context, signals, domains, formation = _service()
    _grow(formation, first, "a", "b")
    _grow(formation, second, "c", "d")
    assert _labels(domains) == []
    assert _signal_labels(signals) == [first]
    signal = signals.find_by_label(workspace_id=WORKSPACE, label=first)
    assert {"doc:c", "doc:d"} <= set(signal.independence_keys)


def test_a_word_that_several_domains_carry_does_not_pull_a_new_name_in():
    from sai.runtime.domain_candidate import DomainObservation, SupportKind

    _context, signals, domains, formation = _service()
    for label in ("Tomato grafting protocol", "Sourdough starter protocol"):
        domains.form_or_reinforce(workspace_id=WORKSPACE, label=label, observation=DomainObservation(
            support_kind=SupportKind.SOURCE_GROUNDED_SIGNAL, observation_ref=label))
    _grow(formation, "Bacterial wilt protocol", "a", "b")  # "protocol" names no subject here
    assert "Bacterial wilt protocol" in _signal_labels(signals)
    _grow(formation, "Tomato grafting healing", "c", "d")
    assert signals.find_by_label(workspace_id=WORKSPACE, label="Tomato grafting healing") is None
    joined = signals.find_by_label(workspace_id=WORKSPACE, label="Tomato grafting protocol")
    assert joined is not None and {"doc:c", "doc:d"} <= set(joined.independence_keys)


def test_distinct_names_are_both_kept_and_a_near_one_joins_the_right_candidate():
    _context, signals, domains, formation = _service()
    _grow(formation, "酸種麵包", "a", "b")
    _grow(formation, "番茄栽培", "c", "d")
    assert _signal_labels(signals) == ["番茄栽培", "酸種麵包"]
    _grow(formation, "番茄栽培技巧", "e", "f")
    assert _signal_labels(signals) == ["番茄栽培", "酸種麵包"]
    tomato = signals.find_by_label(workspace_id=WORKSPACE, label="番茄栽培")
    assert {"doc:e", "doc:f"} <= set(tomato.independence_keys)
    assert _labels(domains) == []


def test_an_owner_confirmed_domain_gains_a_joining_candidate_signal_but_is_never_merged_or_renamed():
    from sai.runtime.domain_candidate import DomainObservation, SupportKind

    _context, signals, domains, formation = _service()
    domains.form_or_reinforce(
        workspace_id=WORKSPACE,
        label="酸種麵包",
        observation=DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="seed"),
    )
    (mine,) = domains.list_active(workspace_id=WORKSPACE)
    domains.confirm(mine.id, by="owner")
    _grow(formation, "酸種麵包配方", "c", "d")
    after = domains.get(mine.id)
    assert _labels(domains) == ["酸種麵包"]
    assert after.lifecycle == CONFIRMED_STATUS and after.label == "酸種麵包" and after.aliases == mine.aliases
    assert after.display_name == mine.display_name
    assert signals.find_by_label(workspace_id=WORKSPACE, label="酸種麵包") is not None


def test_growth_past_a_full_formal_tree_still_writes_candidates():
    from sai.runtime.domain_candidate import DomainObservation, SupportKind

    _context, signals, domains, formation = _service()
    subjects = ["酸種麵包", "番茄栽培", "指數投資", "單元測試", "跑步訓練", "電子報", "曝光三角", "港口歷史"]
    for n, label in enumerate(subjects):
        domains.form_or_reinforce(
            workspace_id=WORKSPACE,
            label=label,
            observation=DomainObservation(
                support_kind=SupportKind.EXPLICIT_USER_NAMED,
                observation_ref=f"seed_{n}",
            ),
        )
    assert len(_labels(domains)) == 8
    outcome = GrowthOutcome(delta=GrowthDelta(concepts_added=1), created=[_fake_concept("睡眠衛生")])
    result = formation.evaluate_source_growth(outcome, source_ref="doc:z1", run_id="run_z1")
    formation.evaluate_source_growth(outcome, source_ref="doc:z2", run_id="run_z2")
    assert len(_labels(domains)) == 8 and "睡眠衛生" not in _labels(domains)
    assert result.formed == [] and result.placements == []
    assert any(c["label"] == "睡眠衛生" for c in result.candidates)
    assert signals.find_by_label(workspace_id=WORKSPACE, label="睡眠衛生") is not None


def test_conversation_still_cannot_form_a_ninth_formal_domain():
    from sai.runtime.domain_candidate import DomainObservation, SupportKind
    from tests.test_world_001b import _turn_outcome

    _context, signals, domains, formation = _service()
    for n, label in enumerate(["酸種麵包", "番茄栽培", "指數投資", "單元測試", "跑步訓練", "電子報", "曝光三角", "港口歷史"]):
        domains.form_or_reinforce(
            workspace_id=WORKSPACE,
            label=label,
            observation=DomainObservation(
                support_kind=SupportKind.EXPLICIT_USER_NAMED,
                observation_ref=f"seed_{n}",
            ),
        )
    for run in ("t1", "t2"):
        result = formation.evaluate_turn(
            _turn_outcome(signals, label="冥想", origin="INFERRED", run_id=run),
            run_id=run,
        )
        assert result.formed == []
        assert {"label": "冥想", "reason": "needs_shelf"} in result.skipped
    assert len(_labels(domains)) == 8

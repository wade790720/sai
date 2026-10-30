"""LIB-GROWTH-DOMAIN-CAP-001: growth looks for an existing domain first; a shelf past the limit is merged.

Mock only: in-memory stores and a fake router. No provider is called.
"""

from __future__ import annotations

import pytest

from sai.cognition.growth import GrowthDelta
from sai.cognition.growth_engine import GrowthOutcome
from sai.knowledge.library_reorg import LibraryReorg
from sai.vocabulary import CONFIRMED_STATUS
from tests.knowledge.test_library_reorg import FILES, FakeRouter, _html, _ok, _reply, _setup
from tests.test_world_001b import WORKSPACE, _fake_concept, _service


def _grow(formation, label: str, *sources: str) -> None:
    """One concept with this title, grown from each independent source in turn."""
    for source in sources:
        outcome = GrowthOutcome(delta=GrowthDelta(concepts_added=1), created=[_fake_concept(label)])
        formation.evaluate_source_growth(outcome, source_ref=f"doc:{source}", run_id=f"run_{source}")


def _labels(domains) -> list[str]:
    return sorted(d.label for d in domains.list_active(workspace_id=WORKSPACE))


@pytest.mark.parametrize("first, second", [
    ("酸種麵包", "酸種麵包配方"),  # shared words
    ("Sourdough Starter", "sourdough starter feeding"),
    ("人工智慧", "AI"),  # the concept-key synonym table
])
def test_a_near_synonym_grown_later_joins_the_first_domain(first, second):
    _context, _signals, domains, formation = _service()
    _grow(formation, first, "a", "b")
    _grow(formation, second, "c", "d")
    assert _labels(domains) == [first]  # no new domain
    (domain,) = domains.list_active(workspace_id=WORKSPACE)
    assert {"doc:c", "doc:d"} <= set(domain.independence_groups)


def test_a_domain_is_also_matched_by_the_words_of_its_member_concepts():
    _context, _signals, domains, formation = _service()

    def grow(label, *sources):
        for source in sources:
            concept = formation.knowledge_candidates.append(_fake_concept(label))
            outcome = GrowthOutcome(delta=GrowthDelta(concepts_added=1), created=[concept])
            formation.evaluate_source_growth(outcome, source_ref=f"doc:{source}", run_id=f"run_{source}")

    grow("Sourdough", "a", "b")
    grow("Sourdough Hydration", "c")  # joins by "sourdough" and becomes a member
    grow("Hydration Schedule", "d", "e")  # shares a word only with that member
    assert _labels(domains) == ["Sourdough"]


def test_a_word_that_several_domains_carry_does_not_pull_a_new_name_in():
    from sai.runtime.domain_candidate import DomainObservation, SupportKind

    _context, _signals, domains, formation = _service()
    for label in ("Tomato grafting protocol", "Sourdough starter protocol"):
        domains.form_or_reinforce(workspace_id=WORKSPACE, label=label, observation=DomainObservation(
            support_kind=SupportKind.SOURCE_GROUNDED_SIGNAL, observation_ref=label))
    _grow(formation, "Bacterial wilt protocol", "a", "b")  # "protocol" names no subject here
    assert "Bacterial wilt protocol" in _labels(domains)
    _grow(formation, "Tomato grafting healing", "c", "d")
    assert len(_labels(domains)) == 3


def test_distinct_names_are_both_kept_and_a_near_one_joins_the_right_domain():
    _context, _signals, domains, formation = _service()
    _grow(formation, "酸種麵包", "a", "b")
    _grow(formation, "番茄栽培", "c", "d")
    assert _labels(domains) == ["番茄栽培", "酸種麵包"]
    _grow(formation, "番茄栽培技巧", "e", "f")
    assert _labels(domains) == ["番茄栽培", "酸種麵包"]
    tomato = next(d for d in domains.list_active(workspace_id=WORKSPACE) if d.label == "番茄栽培")
    assert {"doc:e", "doc:f"} <= set(tomato.independence_groups)


def test_an_owner_confirmed_domain_gains_support_but_is_never_merged_or_renamed():
    _context, _signals, domains, formation = _service()
    _grow(formation, "酸種麵包", "a", "b")
    (mine,) = domains.list_active(workspace_id=WORKSPACE)
    domains.confirm(mine.id, by="owner")
    _grow(formation, "酸種麵包配方", "c", "d")
    after = domains.get(mine.id)
    assert _labels(domains) == ["酸種麵包"]
    assert after.lifecycle == CONFIRMED_STATUS and after.label == "酸種麵包" and after.aliases == mine.aliases
    assert after.display_name == mine.display_name


def test_reorganize_past_the_domain_limit_writes_a_merge_proposal_not_a_drop(tmp_path):
    files = {**FILES, **{f"drop/x{i}.html": _html(f"x{i}", "t") for i in range(8)}}
    library, _s, ids, _v = _setup(tmp_path, files)
    others = sorted(sid for path, sid in ids.items() if path.startswith("x"))
    names = ["醫學", "烘焙", "園藝", "理財", "程式", "健康", "行銷", "攝影"]
    for name, sid in zip(names, others):
        library.reshelve(sid, domain=name, topic="高血壓" if name == "醫學" else "t")  # Owner shelves: all 8 codes
    a, b = ids["note.html"], ids["n2.html"]
    owner_shelf = library.reshelve(b, domain="醫學", topic="糖尿病")  # the Owner decided this one
    reorg = LibraryReorg(library, router=FakeRouter(_reply(
        {"source_id": a, "domain": "護理學", "topic": "高血壓", "title": "高血壓護理", "reason": "r"},
        {"source_id": b, "domain": "內分泌", "topic": "糖尿病", "title": "糖尿病", "reason": "r"})))
    out = reorg.reorganize(consent=_ok(reorg))
    assert out["counts"]["over_limit"] == 0 and out["counts"]["merged"] == 1
    (proposal,) = out["proposals"]  # b is the Owner's: never in the catalogue, never moved
    assert proposal["source_id"] == a
    assert proposal["to"] == {"domain": "醫學", "topic": "高血壓", "title": "高血壓護理"}  # nearest, not the first
    assert proposal["merged_from"] == {"domain": "護理學", "topic": "高血壓"}
    assert reorg.accept(proposal["id"])["code"]
    assert library._current(b) == owner_shelf
    assert sorted(d["domain"] for d in library.tree()["domains"]) == sorted(names)

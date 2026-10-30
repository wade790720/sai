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
    assert proposal["reason"].startswith("併入 醫學 / 高血壓，原名 護理學 / 高血壓。")
    assert reorg.accept(proposal["id"])["code"]
    assert library._current(b) == owner_shelf
    assert sorted(d["domain"] for d in library.tree()["domains"]) == sorted(names)
    # Round 2: the Owner fixes a merged shelf with the existing actions; no new screen.
    assert library.rename(a, "護理學筆記")["shelf"]["title"] == "護理學筆記"
    moved = library.reshelve(a, domain="健康", topic="護理學")
    assert (moved["domain"], moved["topic"], moved["by"]) == ("健康", "護理學", "owner")
    assert library.code(a)


def test_a_merge_says_merged_into_x_originally_y_in_english_too(tmp_path):
    files = {**FILES, **{f"drop/x{i}.html": _html(f"x{i}", "t") for i in range(8)}}
    library, _s, ids, _v = _setup(tmp_path, files)
    others = sorted(sid for path, sid in ids.items() if path.startswith("x"))
    for i, sid in enumerate(others):
        library.reshelve(sid, domain="Cooking" if i == 0 else f"D{i}", topic="bread")
    reorg = LibraryReorg(library, router=FakeRouter(_reply(
        {"source_id": ids["note.html"], "domain": "Baking", "topic": "bread", "title": "Loaf", "reason": "fits"})))
    (proposal,) = reorg.reorganize(consent=_ok(reorg))["proposals"]
    assert proposal["to"]["domain"] == "Cooking"  # shares the topic word: the first in the tree with it
    assert proposal["reason"] == "Merged into Cooking / bread, originally Baking / bread. fits"


def test_photography_with_no_close_shelf_needs_a_shelf_and_is_never_merged_into_health(tmp_path):
    # The 2026-10-31 official run: 8 photography documents went into 健康醫療, the first domain in the tree.
    from sai.knowledge.library_reorg import ReorgError

    names = ["健康醫療", "運動健身", "烹飪烘焙", "投資理財", "園藝生活", "程式設計", "行銷", "歷史人文"]
    files = {**FILES, **{f"drop/x{i}.html": _html(f"x{i}", "t") for i in range(8)}}
    library, _s, ids, _v = _setup(tmp_path, files)
    for name, sid in zip(names, sorted(sid for path, sid in ids.items() if path.startswith("x"))):
        library.reshelve(sid, domain=name, topic="入門")
    a, b = ids["note.html"], ids["n2.html"]
    reorg = LibraryReorg(library, router=FakeRouter(_reply(
        {"source_id": a, "domain": "攝影", "topic": "攝影技巧", "title": "曝光三角", "reason": "r"},
        {"source_id": b, "domain": "攝影", "topic": "攝影構圖", "title": "三分法", "reason": "r"})))
    out = reorg.reorganize(consent=_ok(reorg))
    assert out["counts"]["over_limit"] == 0 and out["counts"]["needs_shelf"] == 2 and out["counts"]["merged"] == 0
    assert [p["source_id"] for p in out["proposals"]] == [a, b]  # never dropped
    for proposal in out["proposals"]:
        assert proposal["to"]["domain"] == "攝影" and "merged_from" not in proposal
        assert proposal["needs_shelf"] == "no_free_domain_code"
        assert proposal["reason"].startswith("需要架位：沒有相近的架位，原名 攝影 / ")
        with pytest.raises(ReorgError) as err:
            reorg.accept(proposal["id"])
        assert err.value.code == "no_free_domain_code"
    assert library._current(a)["domain"] != "健康醫療" and library._current(b)["domain"] != "健康醫療"


def test_a_full_tree_gets_no_new_growth_domain_and_the_item_needs_a_shelf():
    from sai.runtime.domain_formation import NEEDS_SHELF_REASON

    _context, signals, domains, formation = _service()
    subjects = ["酸種麵包", "番茄栽培", "指數投資", "單元測試", "跑步訓練", "電子報", "曝光三角", "港口歷史"]
    for n, label in enumerate(subjects):
        _grow(formation, label, f"s{n}a", f"s{n}b")
    assert len(_labels(domains)) == 8
    outcome = GrowthOutcome(delta=GrowthDelta(concepts_added=1), created=[_fake_concept("睡眠衛生")])
    result = formation.evaluate_source_growth(outcome, source_ref="doc:z1", run_id="run_z1")
    formation.evaluate_source_growth(outcome, source_ref="doc:z2", run_id="run_z2")
    assert len(_labels(domains)) == 8 and "睡眠衛生" not in _labels(domains)
    assert result.formed == [] and result.placements == []
    assert result.needs_shelf == [{"concept_id": outcome.created[0].id, "label": "睡眠衛生"}]
    assert result.to_dict()["needs_shelf"] and {"label": "睡眠衛生", "reason": "needs_shelf"} in result.skipped
    assert signals.find_by_label(workspace_id=WORKSPACE, label="睡眠衛生").reason == NEEDS_SHELF_REASON
    _grow(formation, "番茄栽培技巧", "y1", "y2")  # a match still joins its domain
    assert len(_labels(domains)) == 8

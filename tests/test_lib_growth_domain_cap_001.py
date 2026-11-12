"""LIB-GROWTH-DOMAIN-CAP-001: lexical join + reorg past-limit; growth candidates (CANDIDATES-001).

Mock only: in-memory stores and a fake router. No provider is called.
Existing pytest module (collected by pytest). No real data/ IO.
"""

from __future__ import annotations

import pytest

from sai.cognition.growth import GrowthDelta
from sai.cognition.growth_engine import GrowthOutcome
from sai.knowledge.library_reorg import LibraryReorg, shelf_rows, shelf_tree
from sai.vocabulary import CONFIRMED_STATUS
from tests.knowledge.test_library_reorg import FILES, FakeRouter, _html, _ok, _owner_shelf, _reply, _setup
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


def test_reorganize_past_the_domain_limit_writes_a_merge_proposal_not_a_drop(tmp_path):
    files = {**FILES, **{f"drop/x{i}.html": _html(f"x{i}", "t") for i in range(8)}}
    library, _s, ids, _v = _setup(tmp_path, files)
    others = sorted(sid for path, sid in ids.items() if path.startswith("x"))
    names = ["內科護理", "烘焙", "園藝", "理財", "程式", "健康", "行銷", "攝影"]
    for name, sid in zip(names, others):
        _owner_shelf(library, sid, name, "高血壓" if name == "內科護理" else "t")  # Owner shelves: 8 domains
    a, b = ids["note.html"], ids["n2.html"]
    owner_shelf = _owner_shelf(library, b, "內科護理", "糖尿病")  # the Owner decided this one
    reorg = LibraryReorg(library, router=FakeRouter(_reply(
        {"source_id": a, "domain": "內科護理學", "topic": "高血壓", "title": "高血壓護理", "reason": "r"},
        {"source_id": b, "domain": "內分泌", "topic": "糖尿病", "title": "糖尿病", "reason": "r"})))
    out = reorg.reorganize(consent=_ok(reorg))
    assert out["counts"]["over_limit"] == 0 and out["counts"]["merged"] == 1
    (proposal,) = out["proposals"]  # b is the Owner's: never in the catalogue, never moved
    assert proposal["source_id"] == a
    assert proposal["to"] == {"domain": "內科護理", "topic": "高血壓", "title": "高血壓護理"}
    assert proposal["merged_from"] == {"domain": "內科護理學", "topic": "高血壓"}
    assert proposal["reason"].startswith("併入 內科護理 / 高血壓，原名 內科護理學 / 高血壓。")
    assert reorg.accept(proposal["id"])["proposal"]["status"] == "ACCEPTED"
    assert library._current(b) == owner_shelf
    assert sorted(d["domain"] for d in shelf_tree(library)) == sorted(names)
    # Round 2: the Owner fixes a merged shelf with the existing actions; no new screen.
    assert library.rename(a, "護理學筆記")["shelf"]["title"] == "護理學筆記"
    from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
    from sai.runtime.domain_placement import DomainPlacementStore

    library.domains, library.placements = DomainCandidateStore(persist=False), DomainPlacementStore(persist=False)
    health = library.domains.form_or_reinforce(workspace_id=library.workspace_id, label="健康", observation=DomainObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="seed"))
    library.move_to_region(a, health.id)  # the Owner moves it to a region
    page = library.page(a)
    assert page["primary_region"] == {"id": health.id, "name": "健康"} and "code" not in page


def test_a_merge_says_merged_into_x_originally_y_in_english_too(tmp_path):
    files = {**FILES, **{f"drop/x{i}.html": _html(f"x{i}", "t") for i in range(8)}}
    library, _s, ids, _v = _setup(tmp_path, files)
    others = sorted(sid for path, sid in ids.items() if path.startswith("x"))
    for i, sid in enumerate(others):
        _owner_shelf(library, sid, "pricing" if i == 0 else f"Shelf{i}", "plans")
    reorg = LibraryReorg(library, router=FakeRouter(_reply(
        {"source_id": ids["note.html"], "domain": "Pricing", "topic": "plans", "title": "Tiers", "reason": "fits"})))
    (proposal,) = reorg.reorganize(consent=_ok(reorg))["proposals"]
    assert proposal["to"]["domain"] == "pricing"  # the same concept key
    assert proposal["reason"] == "Merged into pricing / plans, originally Pricing / plans. fits"


@pytest.mark.parametrize("topic_of, first_topic", [
    (lambda name: "入門", "攝影技巧"),  # a topic every shelf carries
    (lambda name: "基礎概念", "基礎概念"),
    (lambda name: {"健康醫療": "飲食技巧"}.get(name, "其他主題"), "拍攝技巧"),  # a shared suffix
    (lambda name: {"程式設計": "Python 筆記"}.get(name, "x"), "攝影筆記"),
])
def test_photography_with_no_close_shelf_needs_a_shelf_and_is_never_merged_into_health(tmp_path, topic_of,
                                                                                        first_topic):
    # The 2026-10-31 official run: 8 photography documents went into 健康醫療, the first domain in the tree.
    from sai.knowledge.library_reorg import ReorgError

    names = ["健康醫療", "運動健身", "烹飪烘焙", "投資理財", "園藝生活", "程式設計", "行銷", "歷史人文"]
    files = {**FILES, **{f"drop/x{i}.html": _html(f"x{i}", "t") for i in range(8)}}
    library, _s, ids, _v = _setup(tmp_path, files)
    for name, sid in zip(names, sorted(sid for path, sid in ids.items() if path.startswith("x"))):
        _owner_shelf(library, sid, name, topic_of(name))
    a, b = ids["note.html"], ids["n2.html"]
    reorg = LibraryReorg(library, router=FakeRouter(_reply(
        {"source_id": a, "domain": "攝影", "topic": first_topic, "title": "曝光三角", "reason": "r"},
        {"source_id": b, "domain": "攝影", "topic": "攝影構圖", "title": "三分法", "reason": "r"})))
    out = reorg.reorganize(consent=_ok(reorg))
    assert out["counts"]["over_limit"] == 0 and out["counts"]["needs_shelf"] == 2 and out["counts"]["merged"] == 0
    assert [p["source_id"] for p in out["proposals"]] == [a, b]  # never dropped
    for proposal in out["proposals"]:
        assert proposal["to"]["domain"] == "攝影" and "merged_from" not in proposal
        assert proposal["needs_shelf"] == "domain_full"
        assert proposal["reason"].startswith("需要架位：沒有相近的架位，原名 攝影 / ")
        with pytest.raises(ReorgError) as err:
            reorg.accept(proposal["id"])
        assert err.value.code == "domain_full"
    shelves = shelf_rows(library)
    assert shelves[a]["domain"] != "健康醫療" and shelves[b]["domain"] != "健康醫療"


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

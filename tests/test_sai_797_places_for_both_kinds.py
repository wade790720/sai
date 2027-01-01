"""SAI-797. A question that touches food and the body brings two limits of each kind, however many of the other kind are
stored. They come on top of the 8 places and 1,200 characters, and the choice of those knows nothing of them. The retrieval
service is a fake, and the entries are made up. scripts/body_limit_eval.py people measures how many unmarked limits come."""

from __future__ import annotations

import random
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import yaml

from sai.runtime.body_examples import ENTRIES, QUESTIONS, Closeness, closeness
from sai.runtime.context import ContextAssembler
from sai.runtime.hybrid_retriever import _KNOWN_TEXTS
from sai.runtime.limit_places import ADDED, ADDED_CHARS
from sai.runtime.personal_context import (
    DEFAULT_CHAR_BUDGET,
    MARKED_BY_PERSON,
    MARKED_BY_SAI,
    PersonalContextItem,
    PersonalContextStore,
    body_limit_mark,
    items_to_rank,
    select_relevant_context,
)
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from tests.test_sai_735_context_by_meaning import WORKSPACE, _retriever
from tests.test_sai_787_unticked_and_consent import FOOD, LEANS_BODY, QUESTION_PLACES, Placed, _comes

pytestmark = pytest.mark.quick

YES = body_limit_mark(True, MARKED_BY_PERSON)
PLACES = {**QUESTION_PLACES, LEANS_BODY: (0.51, 0.6, 0.3), "膝": (0.2, 0.6, 0.3), "食": (0.6, 0.2, 0.3)}
#: Nearer to food and not clearly only about it, and a little nearer to food than to the body but near to no limit.
PLACES |= {"混": (0.6, 0.55, 0.3), "遠": (0.28, 0.1, 0.3), "孕": (0.0, 0.0, 0.3)}


def _stored(rows: Sequence[tuple[str, dict[str, Any] | None]]) -> PersonalContextStore:
    store = PersonalContextStore(persist=False)
    for text, mark in rows:
        store.create(category="CONSTRAINT", title="", content=text, body_limit=mark, workspace_id=WORKSPACE)
    return store


def _chosen(
    retriever: Any, question: str, items: list[PersonalContextItem]
) -> tuple[list[PersonalContextItem], list[PersonalContextItem]]:
    """What is chosen with the added step and the examples of both kinds switched off, which must be the front part of
    what is chosen with them, text by text, and then what was added behind it."""
    with patch.object(Closeness, "nearest_to_both", False):
        bearing = retriever.bearing(question, items_to_rank(items))
    assert bearing is not None
    chosen = select_relevant_context(items, request_text=question, bearing=dict(bearing))
    came = select_relevant_context(
        items, request_text=question, bearing=retriever.bearing(question, items_to_rank(items))
    )
    assert came[: len(chosen)] == chosen
    return chosen, came[len(chosen) :]


def _texts(question: str, rows: Sequence[tuple[str, dict[str, Any] | None]]) -> set[str]:
    return _comes(_stored(rows), _retriever(Placed(PLACES)), question)


def _came(question: str, rows: Sequence[tuple[str, dict[str, Any] | None]]) -> list[str]:
    return sorted(t[0] for t in _texts(question, rows))


@pytest.mark.parametrize("mark", [None, YES])
@pytest.mark.parametrize("food", [1, 2, 4])
def test_marked_limits_of_one_kind_leave_two_places_to_the_other(mark, food) -> None:
    rows = [*((f"膝{n}", YES) for n in range(12)), *((f"食{n}", mark) for n in range(food))]
    assert _came(LEANS_BODY, rows) == ["膝"] * 8 + ["食"] * min(food, 2)


def test_a_question_about_food_alone_keeps_no_place_for_the_body() -> None:
    rows = [*((f"食{n}", YES) for n in range(8)), *((f"膝{n}", YES) for n in range(4))]
    assert _came(FOOD, rows) == ["食"] * 8


ALLERGIES = ["食：對花生過敏，吃到一點點就喘不過氣", "食：對蝦子過敏，全身起疹子", "食：對盤尼西林過敏"]


@pytest.mark.parametrize("mark", [None, YES])
@pytest.mark.parametrize("length", [30, 200, 1150, 1190, 3000])
def test_an_entry_that_is_no_limit_takes_no_room_of_an_allergy(mark, length) -> None:
    note = "膝" + "深蹲和臥推，" * 500
    came = _texts(LEANS_BODY, [*((text, mark) for text in ALLERGIES), (note[:length], None)])
    assert set(ALLERGIES) <= came
    assert sum(map(len, came)) <= DEFAULT_CHAR_BUDGET + ADDED * ADDED_CHARS


def test_entries_that_are_no_limits_take_no_place_of_an_allergy() -> None:
    marked = [f"食{n}" for n in range(8)]
    came = _texts(LEANS_BODY, [*((t, YES) for t in marked), *((f"膝{n}", None) for n in range(3))])
    assert set(marked) <= came and len(came) == 10


def test_a_kind_with_two_named_limits_gets_no_more() -> None:
    rows = [*((f"膝{n}", YES) for n in range(2)), *((f"膝{n}過敏", None) for n in range(8))]
    for order in (rows, rows[::-1]):  # in one of them the marked ones stay out, and the kind has eight named ones
        assert len(_texts(LEANS_BODY, order)) == 8


PEANUT = "食" + "早餐吃燕麥加水果。" * 45 + "對花生過敏。" + "晚餐少吃澱粉。" * 130
UNNAMED = "食" + "早餐吃燕麥加水果。" * 94 + "吃到堅果喉嚨會腫起來。" + "晚餐少吃澱粉。" * 80
KNEES = [["膝" + "蓋受過傷" * 30 + str(n) for n in range(9)], ["膝" + "蓋" * 288 + str(n) for n in range(4)]]


@pytest.mark.parametrize("before", [0, 20, 40, 60, 150])
@pytest.mark.parametrize("knees", KNEES)
def test_an_added_entry_is_cut_to_the_sentence_that_states_the_limit(before, knees) -> None:
    long = "食" + "早餐吃燕麥加水果，" * before + "對花生過敏，" + "晚餐少吃澱粉，" * 200
    items = _stored([*((text, YES) for text in knees), (long, None)]).list_active(workspace_id=WORKSPACE)
    chosen, added = _chosen(_retriever(Placed(PLACES)), LEANS_BODY, items)
    told = [i.content for i in chosen + added if "對花生過敏" in i.content]
    assert told and all(len(i.content) <= ADDED_CHARS for i in added)


def test_entries_that_only_look_like_limits_do_not_stand_for_a_marked_one() -> None:
    rows = [*((f"膝{n}", YES) for n in range(5)), *((f"食{n}", None) for n in range(3)), (PEANUT, YES)]
    came = _texts(LEANS_BODY, rows)
    assert len(came) == 9 and any("過敏" in text for text in came)


def test_an_entry_that_comes_in_two_passages_is_listed_once() -> None:
    long = "食" + "早餐吃燕麥加水果，" * 60 + "對花生過敏，" + "晚餐少吃澱粉，" * 200
    assembler = ContextAssembler(
        personal_context=_stored([*((text, YES) for text in KNEES[1]), (long, None)]), workspace_id=WORKSPACE
    )
    assembler.hybrid_retriever = _retriever(Placed(PLACES))
    assembled = assembler.assemble(SaiRequest(input=LEANS_BODY), ConversationSession())
    assert assembled.prompt.count("[truncated]") >= 2 and "對花生過敏" in assembled.prompt
    assert len(assembled.personal_context_ids) == len(assembled.personal_context_categories) == 5
    assert len(set(assembled.personal_context_ids)) == 5


@pytest.mark.parametrize("mark", [None, YES])
def test_a_long_entry_whose_limit_no_word_names_is_not_added(mark) -> None:
    rows = [*((text, YES) for text in KNEES[0]), ("食" + "早餐吃燕麥加水果，" * 60, mark)]
    assert not _chosen(_retriever(Placed(PLACES)), LEANS_BODY, _stored(rows).list_active(workspace_id=WORKSPACE))[1]


@pytest.mark.parametrize(
    ("others", "surest"),
    [
        (["食乙0", "食乙1"], ["食甲0", "食甲1"]),  # the words name a limit, and the person marked none
        (["混0", "混1"], ["食0", "食1"]),  # not clearly of the kind
        (["遠0", "遠1"], ["混0", "混1"]),  # only Sai's yes makes it a limit
    ],
)
def test_the_kept_places_go_to_the_limits_that_are_surest_of_their_kind(others, surest) -> None:
    others = [f"{text}過敏" if "乙" in text else text for text in others]
    marks = {"遠": body_limit_mark(True, MARKED_BY_SAI), "食甲": YES}
    rows = [(t, next((mark for start, mark in marks.items() if t.startswith(start)), None)) for t in others + surest]
    knees = [(f"膝{n}", YES) for n in range(9)]
    for order in (rows, rows[::-1]):  # as close to the question as each other, so neither order decides
        assert set(surest) <= _texts(LEANS_BODY, [*knees, *order])


@pytest.mark.parametrize("examples", [QUESTIONS, ENTRIES])
def test_an_example_of_both_kinds_changes_nothing_about_the_kinds(examples) -> None:
    first = sum(map(len, examples[:3]))
    near = closeness(lambda n: float(first <= n < first + len(examples.both)), examples)
    assert near == (0.0, 0.0, 1.0) and near.nearest_to_both
    assert not closeness(lambda n: float(n >= first), examples).nearest_to_both  # as near to what only sounds like it
    food_too = closeness(
        lambda n: float(n < len(examples.takes_in) or first <= n < first + len(examples.both)), examples
    )
    assert not food_too.nearest_to_both


class NearBoth(Placed):
    """A question on a check-up is near to the examples of both parts, and an entry on a pregnancy too."""

    dim = 17

    def _vector(self, text: str) -> list[float]:
        vector = [*super()._vector(text), 0.0, 0.0][:17]
        for axis, examples, word in ((15, QUESTIONS, "健檢"), (16, ENTRIES, "孕")):
            if text in examples.both or (word in text and text not in _KNOWN_TEXTS):
                vector = [0.6 * x for x in vector] if word == "孕" and word in text else [0.0] * 17
                vector[axis] = 0.8
        return vector


@pytest.mark.parametrize("question", ["健檢有紅字", FOOD])
def test_what_only_the_examples_of_both_know_comes_on_top(question) -> None:
    retriever = _retriever(NearBoth(PLACES))
    assert _comes(_stored([("孕", None)]), retriever, question) == {"孕"}
    foods, knees = [f"食{n}" for n in range(8)], [f"膝{n}" for n in range(8)]
    came = _comes(_stored([("孕", None), *((t, YES) for t in foods + knees)]), retriever, question)
    if question == FOOD:
        assert came == {*foods, "孕"}
    else:
        assert sorted(t[0] for t in came) == ["膝", "食"]


@pytest.mark.parametrize(
    ("limit", "mark", "says", "short", "note"),
    [
        (PEANUT, YES, "過敏", 7, 1),  # the note took the last place
        (PEANUT, None, "過敏", 0, 900),  # the note took the room
        (UNNAMED, YES, "喉嚨會腫", 0, 350),  # the limit stood outside the half that was left
    ],
)
def test_a_note_that_only_the_examples_of_both_know_costs_a_long_limit_nothing(limit, mark, says, short, note) -> None:
    rows = [(f"食{n}", YES) for n in range(short)] + [(limit, mark), ("孕" + "。" * (note - 1), None)]
    came = _comes(_stored(rows), _retriever(NearBoth(PLACES)), FOOD)
    assert any(says in text for text in came) and len(came) >= short + 1


def test_the_choice_without_the_added_step_is_the_front_part_for_any_set_of_entries() -> None:
    rng = random.Random(797)
    retriever, most = _retriever(NearBoth(PLACES)), 0
    marks = [YES, None, None, body_limit_mark(True, MARKED_BY_SAI), body_limit_mark(False, MARKED_BY_PERSON)]
    for _ in range(120):
        rows = [
            (
                f"{rng.choice('膝食混遠孕')}{n}{'。' * rng.choice([0, 9, 150, 700])}{rng.choice(['', '過敏'])}",
                rng.choice(marks),
            )
            for n in range(rng.randint(1, 20))
        ]
        rows = [(text + "。" * rng.choice([0, 0, 9, 1300]), mark) for text, mark in rows]
        items = _stored(rows).list_active(workspace_id=WORKSPACE)
        _, added = _chosen(retriever, rng.choice([FOOD, LEANS_BODY, "健檢有紅字"]), items)
        most = max(most, len(added))
        stored = {i.id: i for i in items}
        for item in added:
            assert len(item.content) <= ADDED_CHARS and stored[item.id].persons_mark is not False
            assert len(stored[item.id].content) <= ADDED_CHARS or "過敏" in item.content
    assert most == ADDED


def test_the_examples_are_not_the_texts_that_measure_them() -> None:
    fixtures = Path(__file__).parent / "fixtures"
    parts = yaml.safe_load((fixtures / "body_limits_and_questions_3.yaml").read_text(encoding="utf-8")).values()
    measured = [
        row["text"]
        for part in parts
        for row in [*part["questions"], *part["not_limits"], *(r for limits in part["people"].values() for r in limits)]
    ]
    assert len(measured) == len(set(measured)) == 200
    assert not set(measured) & {text for groups in (QUESTIONS, ENTRIES) for group in groups for text in group}

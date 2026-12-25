"""The measurement of scripts/context_selection_eval.py: its labelled set, its arithmetic, and no model call. The rates
themselves are not asserted, so a better select_relevant_context does not fail here."""

from __future__ import annotations

import pytest
import yaml

from sai.runtime.personal_context import DEFAULT_SELECTION_LIMIT, PersonalContextCategory
from scripts.context_selection_eval import QUESTIONS, main, rates

pytestmark = pytest.mark.quick


def test_the_set_covers_every_category_in_both_scripts_and_each_label_can_be_met() -> None:
    fixture = yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))
    items, questions = fixture["items"], fixture["questions"]
    ids = {item["id"] for item in items}
    assert (len(ids), len(items), len(questions)) == (30, 30, 20)
    assert {item["category"] for item in items} == {category.value for category in PersonalContextCategory}
    stored = "".join(item["content"] for item in items)
    assert "没有学过会计" in stored and "負責排班" in stored, "Simplified and Traditional items"
    for question in questions:
        assert set(question["want"]) <= ids and len(question["want"]) <= DEFAULT_SELECTION_LIMIT, question["id"]


def test_the_rates_count_labels_and_not_questions() -> None:
    rows = [
        {"want": ["L1", "G1", "G2"], "missed": ["G2"], "extra": ["V1"]},
        {"want": ["L1"], "missed": [], "extra": []},
    ]
    assert rates(rows) == "hit 3/4 = 75.0%, missed 1/4 = 25.0%, 1 extra"
    assert rates(rows, frozenset({"L1"})) == "hit 1/2 = 50.0%, missed 1/2 = 50.0%, 1 extra"
    assert rates(rows[1:], frozenset({"L1"})) == "no wanted item, 0 extra"


def test_a_run_reports_every_question_and_calls_no_model(capsys) -> None:
    assert main([]) == 0
    printed = capsys.readouterr().out
    assert all(f"| Q{n:02d} |" in printed for n in range(1, 21))
    assert "model calls: 0, network connections: 0" in printed

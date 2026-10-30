"""LIB-IDEAL-003 round 13: ASCII Roman numerals and concept-name numbers. The eleventh verifier's blockers."""

from __future__ import annotations

import json

import pytest

from sai.runtime import understand
from sai.runtime import understand_numbers as numbers


def _seg(text):
    return {"s1": {"id": "s1", "text": text, "page": 1, "heading": "H"}}


@pytest.mark.parametrize("claim,source", [
    ("The Phase III trial enrolled 40 patients.", "The Phase II trial enrolled 40 patients."),
    ("Type I diabetes was excluded.", "Type II diabetes was excluded."),
    ("Chapter IV covers dosing.", "Chapter VI covers dosing."),
    ("World War I ended.", "World War II ended."),
])
def test_a_different_roman_numeral_is_not_support(claim, source):
    assert not understand._cite(claim, "s1", source.rstrip("."), _seg(source))["ok"]
    assert not numbers.values_equal(claim, source)


def test_the_same_roman_numeral_is_support():
    source = "The Phase II trial enrolled 40 patients."
    assert understand._cite(source, "s1", source.rstrip("."), _seg(source))["ok"]


@pytest.mark.parametrize("text", ["I think it works.", "Vitamin C helps.", "Mix the dough.", "Part of it is I."])
def test_ordinary_words_are_not_roman_numerals(text):
    assert numbers.tokens(text) == [] and numbers.stray(text) == []


def test_a_single_numeral_counts_only_after_a_numbering_word():
    assert numbers.tokens("Phases V and more") and numbers.tokens("Class X")
    assert numbers.tokens("Grade V, and I agree.") == numbers.tokens("Grade V.")  # the pronoun I stays a word
    assert numbers.tokens("vitamin X") == []


def test_a_concept_name_number_is_checked():
    by_id = _seg("The Tier 2 discount: for large buyers.")

    def concept(name):
        answer = json.dumps({"concepts": [{"name": name, "definition": "A discount for large buyers.",
                                           "segment_id": "s1", "quote": "Tier 2 discount: for large buyers"}],
                             "claims": []})
        return understand.parse_window(answer, {"index": 0}, by_id)["concepts"][0]

    assert concept("Tier 3 discount")["label"] == understand.INSUFFICIENT
    assert concept("Tier 2 discount")["label"] == understand.SUPPORTED

"""LIB-IDEAL-003 round 9: numbers are checked against the source text the quote covers; longer tails;
"and", spaced ranges and spaced sign words. The seventh verifier's checks as repository tests. Mock only."""

from __future__ import annotations

import json

import pytest

from sai.runtime import understand
from sai.runtime import understand_numbers as numbers


def _label(source, claim, quote):
    by_id = {"s1": {"id": "s1", "text": source, "page": 1, "heading": "H"}}
    answer = json.dumps({"claims": [{"id": "a1", "text": claim, "segment_id": "s1", "quote": quote}]})
    claim_row = understand.parse_window(answer, {"index": 1}, by_id)["claims"][0]
    return claim_row["label"], claim_row["citations"][0]


# -- 1. the source text, not the model's quote ------------------------------------------------------------

@pytest.mark.parametrize("source,claim,quote", [
    ("Sales were 3.5 million units last year.", "Sales were 35 million units.", "Sales were 35 million units"),
    ("The vault is kept at -5 degrees.", "The vault is kept at 5 degrees.", "The vault is kept at 5 degrees"),
    ("Revenue reached 1,205 units in May.", "Revenue reached 205 units.", "Revenue reached 1 205 units"),
    ("成長率為3.5%，創新高。", "成長率為35%", "成長率為35%"),
    ("Revenue reached 1,205 units in May.", "Revenue reached 205 units.", "205 units"),  # starts inside 1,205
    ("本研究共有3個人參與。", "研究為期3個", "共有3個"),                                  # stops inside 3個人參與
])
def test_a_quote_with_other_number_text_is_not_support(source, claim, quote):
    label, cite = _label(source, claim, quote)
    assert label == understand.INSUFFICIENT


def test_the_citation_quote_is_the_source_text():
    label, cite = _label("Sales were 3.5 million units last year.", "Sales were 3.5 million units last year.",
                         "Sales were 35 million units last year")
    # The model's quote said 35, the source says 3.5: the source text is what is checked and saved.
    assert label == understand.SUPPORTED and cite["quote"] == "Sales were 3.5 million units last year"
    label, cite = _label("Sales were 3.5 million units last year.", "Sales were 35 million units last year.",
                         "Sales were 35 million units last year")
    assert label == understand.INSUFFICIENT and cite["quote"] == "Sales were 3.5 million units last year"


def test_an_unmappable_quote_has_no_range():
    assert understand._source_range("abc 12 units", "xyz") is None
    assert understand._source_range("Sales were 3.5 million", "sales were 35") == (0, 14)


# -- 2. tails: the Han characters (at most 4) or up to 2 ASCII words ------------------------------------------

@pytest.mark.parametrize("a,b", [("為期3個月", "共有3個人"), ("5年前完成", "5年後完成"), ("一成以上", "一成不變"),
                                 ("5 million dollars", "5 million euros")])
def test_different_tails_are_different_spans(a, b):
    assert not numbers.values_equal(a, b)


def test_tail_lengths():
    assert numbers.tokens("共有3個人參與研究") == ["3個人", "參與研究"]  # round 10: 參 is a numeral (financial 3)
    assert numbers.tokens("共有3個人做研究工作") == ["3個人做研"]          # at most 4 Han characters
    assert numbers.tokens("3個月一次") == ["3個月", "一次"]              # a numeral ends the tail
    assert numbers.tokens("5 million dollars spent") == ["5milliondollars"]  # at most 2 ASCII words


# -- 3. and, spaced ranges, spaced sign words -------------------------------------------------------------------

def test_and_joins_number_words_only_before_a_number_word():
    assert numbers.tokens("two hundred and ten people") == ["twohundredandtenpeople"]
    assert numbers.tokens("two hundred and five") == ["twohundredandfive"]
    assert numbers.tokens("two hundred and more") == ["twohundredandmore"]
    src = "Two hundred and ten people came, in groups of five."
    assert _label(src, "Attendance was two hundred and five.", src)[0] == understand.INSUFFICIENT


def test_a_spaced_hyphen_between_numbers_is_a_range():
    assert numbers.tokens("Each class has 10 - 20 people.") == ["10-20people"]
    assert numbers.tokens("The change was -20 people.") == ["-20people"]
    assert _label("Each class has 10 - 20 people.", "The change was -20 people.",
                  "Each class has 10 - 20 people")[0] == understand.INSUFFICIENT


@pytest.mark.parametrize("text", ["minus\n5", "minus    5", "minus\t\t5", "負  5"])
def test_a_sign_word_attaches_across_whitespace(text):
    assert numbers.tokens(text) != numbers.tokens("5")
    assert len(numbers.tokens(text)) == 1


def test_a_sign_word_across_a_newline_in_the_source_blocks_support():
    src = "The store room is kept at minus\n5 degrees."
    assert _label(src, "The store room is kept at 5 degrees.", "kept at minus\n5 degrees")[0] == understand.INSUFFICIENT

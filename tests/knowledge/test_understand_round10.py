"""LIB-IDEAL-003 round 10: fail closed on any numeric character; more numerals, dashes, letter tails, scale words
and number spans in concept names. The eighth verifier's checks as repository tests. Mock only."""

from __future__ import annotations

import json
import sys
import unicodedata

import pytest

from sai.runtime import understand
from sai.runtime import understand_numbers as numbers


def _label(source, claim, quote):
    by_id = {"s1": {"id": "s1", "text": source, "page": 1, "heading": "H"}}
    answer = json.dumps({"claims": [{"id": "a1", "text": claim, "segment_id": "s1", "quote": quote}]})
    row = understand.parse_window(answer, {"index": 1}, by_id)["claims"][0]
    return row["label"], row["citations"][0]


def _claim(cid, text):
    return {"id": cid, "text": text, "citations": [{"segment_id": cid}], "flags": [], "conditions": [], "because": [],
            "contradicted_by": [], "merged": [], "modality": "asserted"}


def _nfkc(ch):
    return unicodedata.normalize("NFKC", ch).lower()


# -- 1. fail closed: every character with a Unicode numeric value ------------------------------------------

NUMERIC = [chr(cp) for cp in range(0x30, sys.maxunicode + 1)
           if not 0xD800 <= cp <= 0xDFFF and unicodedata.numeric(chr(cp), None) is not None]
SAMPLE = NUMERIC[::7] + [c for c in "٣½①²壹廿两万亿兆Ⅻ௰፲" if c in NUMERIC]


def test_the_sample_is_wide():
    assert len(NUMERIC) > 1000 and len(SAMPLE) > 150


@pytest.mark.parametrize("ch", SAMPLE, ids=lambda c: f"U+{ord(c):04X}")
def test_a_numeric_character_never_gives_false_support_or_a_merge(ch):
    claim, source = f"The value is {ch} units.", "The value is 7 units."
    label, _cite = _label(source, claim, "The value is 7 units")
    if _nfkc(ch) != "7":
        assert label == understand.INSUFFICIENT
        assert not numbers.values_equal(claim, source)
    assert not numbers.values_equal(claim, "The value is units.")


def test_an_unread_numeric_character_fails_closed():
    # Ⅲ has a numeric value, but NFKC makes it the letters iii, which no span reads.
    assert numbers.stray("Chapter Ⅲ ends here") == ["Ⅲ"]
    assert numbers.missing("Chapter Ⅲ ends here", "Chapter Ⅲ ends here") == ["unread numeral Ⅲ"]
    assert not numbers.values_equal("Chapter Ⅲ ends", "Chapter ends")
    assert numbers.stray("abc 12 units") == [] and numbers.missing("12 units", "12 units") == []


# -- 2. to 5. -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("source,claim,quote", [
    ("The dose was 5 µg daily.", "The dose was 5 µL daily.", "The dose was 5 µg daily"),
    ("Overnight it fell to –5°C.", "Overnight it fell to 5°C.", "Overnight it fell to –5°C"),
    ("By 2020 we reached a million users.", "By 2020 we reached a billion users.", "we reached a million users"),
    ("本案費用壹萬元。", "本案費用伍萬元。", "本案費用壹萬元"),
    ("会议于廿五日召开。", "会议于卅五日召开。", "会议于廿五日召开"),
    ("预算为两万元。", "预算为两亿元。", "预算为两万元"),
    ("価格は5ドル。", "価格は5ユーロ。", "価格は5ドル"),
    ("가격은 5달러.", "가격은 5유로.", "가격은 5달러"),
    ("It cost one and a half million.", "It cost one and a quarter million.", "It cost one and a half million"),
])
def test_different_number_text_is_not_supported(source, claim, quote):
    assert _label(source, claim, quote)[0] == understand.INSUFFICIENT


@pytest.mark.parametrize("text,expected", [
    ("費用壹萬元", ["壹萬元"]), ("廿五日", ["廿五日"]), ("两亿元", ["两亿元"]), ("三兆元", ["三兆元"]),
    ("fell to –5°C", ["–5°c"]), ("10 – 20 people", ["10–20people"]), ("5 µg daily", ["5μgdaily"]),
    ("5ドル", ["5ドル"]), ("5달러", ["5달러"]), ("5 Ω", ["5ω"]),
    ("a million users", ["amillionusers"]), ("one and a half million", ["oneandahalfmillion"]),
    ("a cup", []),  # "a" counts only before a scale word
])
def test_round10_spans(text, expected):
    assert numbers.tokens(text) == expected


# -- 6. concept names -----------------------------------------------------------------------------------------

def test_concepts_with_different_numbers_in_the_name_never_merge():
    concepts = [{"id": "w0.k1", "name": "Tier 2 discount", "definition": "A discount for large buyers.",
                 "citations": [{"segment_id": "s1"}], "merged": []},
                {"id": "w1.k1", "name": "Tier 3 discount", "definition": "A discount for large buyers.",
                 "citations": [{"segment_id": "s2"}], "merged": []}]
    kept, _cl, _x, _ok = understand.apply_consolidation(json.dumps({"same": [["w0.k1", "w1.k1"]]}), concepts, [])
    assert len(kept) == 2


def test_the_name_key_keeps_number_spans():
    assert understand._norm_name("Tier 1.5") != understand._norm_name("Tier 15")
    assert understand._norm_name("Old Moss") == understand._norm_name("old moss")


@pytest.mark.parametrize("a,b", [("The dose was 5 µg daily.", "The dose was 5 µL daily."),
                                 ("It fell to –5°C overnight.", "It fell to 5°C overnight."),
                                 ("We reached a million users.", "We reached a billion users."),
                                 ("費用壹萬元。", "費用伍萬元。")])
def test_claims_with_different_number_text_never_merge(a, b):
    _c, kept, _x, _ok = understand.apply_consolidation(json.dumps({"same": [["w0.c1", "w1.c1"]]}), [],
                                                      [_claim("w0.c1", a), _claim("w1.c1", b)])
    assert len(kept) == 2

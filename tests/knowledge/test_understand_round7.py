"""LIB-IDEAL-003 round 7: one tokenizer, a strict merge rule and a quote-only citation check.

The fifth verifier's checks as repository tests. Mock routers only.
"""

from __future__ import annotations

import json

import pytest

from sai.runtime import understand
from sai.runtime import understand_numbers as numbers
from tests.knowledge.test_long_document_understanding import _long_source
from tests.knowledge.test_understand_round5 import _fresh, _mapper
from tests.timing import LINEAR_8X, growth


def _claim(cid, text):
    return {"id": cid, "text": text, "citations": [{"segment_id": cid, "chapter": None, "quote": text}],
            "label": understand.SUPPORTED, "modality": "asserted", "conditions": [], "ambiguous": None,
            "flags": [], "because": [], "contradicted_by": [], "merged": []}


def _concept(cid, definition):
    return {"id": cid, "name": "試驗", "definition": definition, "citations": [{"segment_id": cid, "chapter": None}],
            "label": understand.SUPPORTED, "merged": []}


# -- the tokenizer ---------------------------------------------------------------------------------------

def test_padded_digits_are_fast():
    text = (("1" + " " * 300) * 700)[:200_000]
    read = _fresh(lambda t: (numbers.tokens(t), numbers.missing(t, t)))
    ratio, small, large = growth(read, text[:len(text) // 8], text)
    assert ratio < LINEAR_8X, f"{small:.3f}s -> {large:.3f}s (x{ratio:.1f})"


def test_a_long_numeral_definition_never_raises(tmp_path):
    library, _s, sid = _long_source(tmp_path)

    def fn(p, lines):
        s, t = lines[0]
        return {"concepts": [{"name": "x", "definition": "一" * 5000 + "小時", "segment_id": s, "quote": t}],
                "claims": []}

    assert isinstance(understand.extract(library, _mapper(fn), sid), dict)


# -- merges: any differing number blocks it ----------------------------------------------------------------

DIFFERENT = [("試驗為期五週", "試驗為期三週"), ("每週兩次澆水", "每週三次澆水"), ("一週兩次", "一週三次"),
             ("三分之二的樣本變酸", "三分之一的樣本變酸"), ("第五週開始施肥", "第三週開始施肥"), ("每期兩萬元", "每期三萬元"),
             ("Fertilise in the fifth week", "Fertilise in the third week"), ("3個批次", "五批")]


@pytest.mark.parametrize("a,b", DIFFERENT)
def test_claims_with_any_different_number_never_merge(a, b):
    _k, kept, _c, _ok = understand.apply_consolidation(json.dumps({"same": [["w0.c1", "w1.c1"]]}), [],
                                                      [_claim("w0.c1", a), _claim("w1.c1", b)])
    assert len(kept) == 2


@pytest.mark.parametrize("a,b", DIFFERENT)
def test_concepts_with_any_different_number_never_merge(a, b):
    kept, _cl, _c, _ok = understand.apply_consolidation(json.dumps({"same": [["w0.k1", "w1.k1"]]}),
                                                        [_concept("w0.k1", a), _concept("w1.k1", b)], [])
    assert len(kept) == 2


# -- citation: the quote only, the same value and key ------------------------------------------------------

@pytest.mark.parametrize("claim,quote", DIFFERENT + [
    ("Steep for 12 hours.", "Batch 12 was steeped for 18 hours."),
    ("15% of participants improved.", "Of 15 participants, 12% improved."),
    ("It costs $15.", "The 15 samples cost $12."),
    ("浸泡 12 小時", "樣本 12 浸泡 18 小時"),
    ("休息 5 週", "Week 1 to Week 5: rest for 3 weeks"),
    ("1 週", "Week 1"), ("five participants", "three participants"), ("a dozen jars", "two dozen jars"),
    ("first two weeks", "first three weeks"), ("the 3rd week", "the 5th week"), ("10 to 12 days", "10 to 14 days"),
])
def test_a_different_number_in_the_quote_is_never_supported(claim, quote):
    by_id = {"s1": {"id": "s1", "text": quote, "page": None, "heading": None}}
    assert not understand._cite(claim, "s1", quote, by_id)["ok"]


def test_the_segment_outside_the_quote_does_not_count():
    segment = "步驟：\n1. 磨豆\n2. 浸泡 18 小時\n12. 裝瓶"
    by_id = {"s1": {"id": "s1", "text": segment, "page": None, "heading": None}}
    assert not understand._cite("浸泡 12 小時", "s1", "2. 浸泡 18 小時", by_id)["ok"]
    assert understand._cite("浸泡 18 小時", "s1", "2. 浸泡 18 小時", by_id)["ok"]



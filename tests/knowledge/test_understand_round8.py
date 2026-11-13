"""LIB-IDEAL-003 round 8: numbers are compared as the exact text they are written in.

No value parsing. The sixth verifier's checks, and the round 4 to 7 safety expectations in the new form.
Mock routers only.
"""

from __future__ import annotations

import json

import pytest

from sai.runtime import understand
from sai.runtime import understand_numbers as numbers
from tests.knowledge.test_long_document_understanding import _long_source
from tests.knowledge.test_understand_round5 import PARAPHRASES, _fresh, _mapper
from tests.timing import LINEAR_8X, best_of, growth


def _claim(cid, text):
    return {"id": cid, "text": text, "citations": [{"segment_id": cid, "chapter": None, "quote": text}],
            "label": understand.SUPPORTED, "modality": "asserted", "conditions": [], "ambiguous": None,
            "flags": [], "because": [], "contradicted_by": [], "merged": []}


def _concept(cid, definition, name="試驗"):
    return {"id": cid, "name": name, "definition": definition, "citations": [{"segment_id": cid, "chapter": None}],
            "label": understand.SUPPORTED, "merged": []}


# -- spans -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("Mix at 1:2:2.", ["1:2:2"]),                     # a ratio keeps its order
    ("12–18 小時", ["12–18小時"]),                      # a range is one span (round 9: the Han tail is kept)
    ("2024-10-29", ["2024-10-29"]),
    ("2024年10月29日", ["2024年", "10月", "29日"]),      # written another way: other spans
    ("Store at minus 5 °C.", ["minus5°c"]), ("冷凍溫度為零下5度。", ["零下5度"]), ("溫度為負5度。", ["負5度"]),
    ("-5 °C", ["-5°c"]), ("6℃", ["6°c"]),
    ("營收3萬元。", ["3萬元"]), ("It costs €15.", ["€15"]), ("#3 bin", ["#3bin"]),
    ("會議三點開始。", ["三點開始"]), ("會議三點半開始。", ["三點半開始"]),
    ("成本下降一成。", ["一成"]), ("價格一成不變。", ["一成不變"]),
    ("及格線是六十分。", ["六十分"]), ("稀釋到十分之一。", ["十分之一"]),
    ("Fed every twelve hours", ["twelvehours"]), ("twenty-four hours", ["twenty-fourhours"]),
    ("the 3rd week", ["3rdweek"]), ("15% of", ["15%of"]),
    ("一般", ["一般"]), ("十分重要", ["十分重要"]),       # no idiom list: a numeral in a word is a span
])
def test_number_spans(text, expected):
    assert numbers.tokens(text) == expected


def test_a_ratio_needs_numerals_on_both_sides():
    assert numbers.tokens("ratio 1:") == ["1"]
    assert numbers.tokens("a:2") == ["2"]


def test_a_long_run_is_cut_and_matches_only_itself():
    long_a, long_b = "1" * 40, "1" * 39 + "2"
    span = numbers.tokens(long_a)[0]
    assert len(span) < 60 and span.startswith("1" * 32)
    assert numbers.missing(long_a, long_a) == [] and numbers.missing(long_a, long_b) != []
    assert not numbers.values_equal(long_a, long_b)


# -- the citation check: the quote holds every span, as often ------------------------------------------------

FALSE_SUPPORTED = [
    ("The brew ratio is 1:8.", "Use a brew ratio of 8:1."), ("The ratio is 1:1.", "The ratio is 1:2."),
    ("Mix at 1:2:2.", "Mix at 2:1:2."), ("The trial started on 2024-10-09.", "The trial started on 2024-09-10."),
    ("Due 3/4.", "Due 4/3."), ("Use 2/3.", "Use 3/2."),
    ("Feed 12 hours, then rest 12 hours.", "Feed 12 hours, then rest 6 hours."),
    ("Store at 5 °C.", "Store at minus 5 °C."), ("冷凍溫度為5度。", "冷凍溫度為零下5度。"), ("溫度為5度。", "溫度為負5度。"),
    ("營收3萬元。", "成本3千元，營收1萬元。"), ("The dose is 0.00001 g.", "The dose is 0.00002 g."),
    ("It costs €15.", "It costs £15."), ("會議三點開始。", "會議三點半開始。"), ("成本下降一成。", "價格一成不變。"),
    ("Old Moss is fed every 2 hours", "Old Moss is fed every 12 hours at 1:2:2."),
    ("Old Moss 每二十四小時餵一次", "Old Moss is fed every 12 hours at 1:2:2."),
    ("Steep for 12 hours.", "Batch 12 was steeped for 18 hours."), ("休息 5 週", "Week 1 to Week 5: rest for 3 weeks"),
]


@pytest.mark.parametrize("claim,quote", FALSE_SUPPORTED)
def test_a_different_number_text_is_never_supported(claim, quote):
    assert numbers.missing(claim, quote) != []
    by_id = {"s1": {"id": "s1", "text": quote, "page": None, "heading": None}}
    assert not understand._cite(claim, "s1", quote, by_id)["ok"]


def test_the_same_number_text_is_supported_and_counted():
    assert numbers.missing("Feed 12 hours, then 12 hours.", "Feed 12 hours, rest, then 12 hours.") == []
    assert numbers.missing("Feed 12 hours, then 12 hours.", "Feed 12 hours.") == ["12hours"]


def test_only_the_quote_counts():
    segment = "步驟：\n1. 磨豆\n2. 浸泡 18 小時\n12. 裝瓶"
    by_id = {"s1": {"id": "s1", "text": segment, "page": None, "heading": None}}
    assert not understand._cite("浸泡 12 小時", "s1", "2. 浸泡 18 小時", by_id)["ok"]
    assert understand._cite("浸泡 18 小時", "s1", "2. 浸泡 18 小時", by_id)["ok"]


# -- merges: different number text never merges ---------------------------------------------------------

NO_MERGE = [("The brew ratio is 1:8.", "The brew ratio is 8:1."), ("Started 2024-10-09.", "Started 2024-09-10."),
            ("及格線是六十分。", "及格線是六分。"), ("會議三點十分開始。", "會議三點開始。"), ("稀釋到十分之一。", "稀釋到百分之一。"),
            ("Dose 0.00001 g.", "Dose 0.00002 g."), ("Stored at 5 °C.", "Stored at minus 5 °C."),
            ("fed every 12 h", "fed every 24 hours"), ("12–18 小時", "12–24 小時"), ("3個批次", "五批"),
            ("需要三張表格", "需要五張表格"), ("three pages", "five pages"), ("每十二小時", "每二十四小時")]


@pytest.mark.parametrize("a,b", NO_MERGE)
def test_different_number_text_never_merges(a, b):
    assert not numbers.values_equal(a, b)
    _k, kept, _c, _ok = understand.apply_consolidation(json.dumps({"same": [["w0.c1", "w1.c1"]]}), [],
                                                      [_claim("w0.c1", a), _claim("w1.c1", b)])
    assert len(kept) == 2
    kept, _cl, _c, _ok = understand.apply_consolidation(json.dumps({"same": [["w0.k1", "w1.k1"]]}),
                                                        [_concept("w0.k1", a), _concept("w1.k1", b)], [])
    assert len(kept) == 2


def test_the_same_number_text_or_no_numbers_may_merge():
    assert numbers.values_equal("Fed every 12 hours.", "Every 12 hours, it is fed.")
    assert numbers.values_equal("The house starter.", "A starter kept at home.")
    assert not numbers.values_equal("The house starter.", "Fed every 12 hours.")


def _merge(concepts, fits):
    merged = []
    for c in concepts:
        keep = next((m for m in merged if understand._norm_name(m["name"]) == understand._norm_name(c["name"])
                     and fits(m, c)), None)
        if keep is None:
            merged.append(c)
    return merged


def _starters(n):
    return [_concept(f"w{i // 8}.k{i % 8 + 1}", f"Fed every {i} hours, " + "x " * 180, name="Starter")
            for i in range(n)]


def test_800_same_name_concepts_merge_check_is_fast(monkeypatch):
    # 319,600 pair checks stay fast because each text is read once (cached). Count the reads, not the seconds:
    # a busy machine does not change the count, and a lost cache multiplies it by ~800.
    from sai.cognition import grounding

    concepts = _starters(800)
    for cached in (numbers._analyse, numbers._spans, understand._norm_name):
        cached.cache_clear()
    texts = len({c["name"] for c in concepts} | {c["definition"] for c in concepts})
    reads = {"scan": 0, "normalize": 0}

    def counted(name, fn):
        def wrapper(*a, **k):
            reads[name] += 1
            # Fail at the first read too many: a lost cache would otherwise run for many minutes first.
            assert reads[name] <= texts, f"{name} read more than {texts} texts: the cache is lost"
            return fn(*a, **k)
        return wrapper

    monkeypatch.setattr(numbers, "_scan", counted("scan", numbers._scan))
    monkeypatch.setattr(grounding, "normalize", counted("normalize", grounding.normalize))
    assert len(_merge(concepts, understand._concepts_fit)) == 800


def test_a_merge_pair_check_costs_a_few_cache_lookups():
    # The cost of one pair check, measured against the same loop with a check that does nothing. Both run in
    # this process on CPU time, interleaved, so machine load cancels out; a slower pair check does not.
    concepts = _starters(400)
    real, empty = best_of(lambda fits: _merge(concepts, fits), understand._concepts_fit, lambda m, c: m is c)
    assert real < 10 * empty, f"pair check {real:.3f}s, empty check {empty:.3f}s (x{real / empty:.1f})"


# -- odd input never raises; long input stays linear ----------------------------------------------------

@pytest.mark.parametrize("text", ["1" + ",000" * 200, "-" * 1000 + "5", "百分之" * 1000, "半" * 5000, "億" * 19,
                                  "1e400", "−−−7", "１２３", "²³", "٣", "①②", "Ⅻ", "one and two", "$", "#", "零下"],
                         ids=lambda t: t[:8])
def test_odd_text_never_raises(text):
    numbers.tokens(text)
    numbers.missing(text, text)
    numbers.values_equal(text, text)


@pytest.mark.parametrize("text", ["一" * 200_000, "1-" * 100_000, "one " * 50_000, "百分之" * 60_000,
                                  "第 " * 100_000, ("1" + " " * 300) * 600], ids=lambda t: str(len(t)))
def test_long_text_stays_linear(text):
    ratio, small, large = growth(_fresh(numbers.tokens), text[:len(text) // 8], text)
    assert ratio < LINEAR_8X, f"{small:.3f}s -> {large:.3f}s (x{ratio:.1f})"


def test_a_long_numeral_definition_never_raises(tmp_path):
    library, _s, sid = _long_source(tmp_path)

    def fn(p, lines):
        s, t = lines[0]
        return {"concepts": [{"name": "x", "definition": "一" * 5000 + "小時", "segment_id": s, "quote": t}],
                "claims": []}

    assert isinstance(understand.extract(library, _mapper(fn), sid), dict)


# -- the measured cost ------------------------------------------------------------------------------------

QUOTE_PROBES = [  # the verifier's 6 quote probes (v3/probe_cite.py): correct claims, other wording
    ("週二：4 × 400 m 間歇", "Week 1 週二需要進行 4 × 400 m 的間歇訓練，每趟之間慢跑 200 m。"),
    ("週六：長跑 12 km", "週六的長跑距離為 12 公里。"),
    ("每 20 分鐘補水", "比賽當天每20分鐘補水一次。"),
    ("第 7 週第一次加入節奏跑", "第7週的重點是第一次節奏跑。"),
    ("萃取時間一般為十二小時", "萃取時間通常為 12 小時。"),
    ("萃取時間一般為十二小時", "萃取時間一般為 12 小時。"),
]


def test_the_known_cost_on_paraphrases_is_measured():
    """A number written another way shows INSUFFICIENT. Measured in round 9: 15 of 16 paraphrases, 6 of 6
    quote probes (the longer tails of round 9 also split 第 7 週第一次 from 第7週的重點)."""
    assert sum(bool(numbers.missing(claim, segment)) for segment, claim in PARAPHRASES) == 15
    assert sum(bool(numbers.missing(claim, quote)) for quote, claim in QUOTE_PROBES) == 6

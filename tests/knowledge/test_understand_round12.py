"""LIB-IDEAL-003 round 12: hyphen tails, superscript signs, number-word stems, vulgar fractions, encodable rows,
unmapped quotes, and a bounded linear pair step. The tenth verifier's checks as repository tests."""

from __future__ import annotations

import itertools
import json
import random
import re
from types import SimpleNamespace

import pytest

from sai.runtime import understand
from sai.runtime import understand_numbers as numbers
from tests.timing import clock


def _seg(text):
    return {"s1": {"id": "s1", "text": text, "page": 1, "heading": "H"}}


@pytest.mark.parametrize("claim,quote,source", [
    ("The trial ran for a 4-month period.", "The trial ran for a 4-week period", "The trial ran for a 4-week period."),
    ("Patients took a 10-mg dose.", "Patients took a 10-g dose", "Patients took a 10-g dose."),
    ("It is a five-star hotel.", "It is a five-room hotel", "It is a five-room hotel."),
    ("Acceleration was 9.8 m s².", "Acceleration was 9.8 m s⁻²", "Acceleration was 9.8 m s⁻²."),
    ("The rate was 10⁺ units.", "The rate was 10 units", "The rate was 10. units"),
])
def test_no_false_support(claim, quote, source):
    assert not understand._cite(claim, "s1", quote, _seg(source))["ok"]


@pytest.mark.parametrize("a,b", [("a 4-week trial", "a 4-month trial"), ("9.8 m s⁻²", "9.8 m s²"),
                                 ("a 10-mg dose", "a 10-g dose"), ("¼ mile", "1 4 mile"), ("10⁻³ g", "10³ g")])
def test_different_number_text_never_merges(a, b):
    assert not numbers.values_equal(a, b)


def test_span_text():
    assert numbers.tokens("a 4-week trial") == ["4-weektrial"]
    assert numbers.tokens("10⁻³ g") == ["10^-3g"]
    assert numbers.tokens("¼ mile") == ["1/4mile"]
    assert numbers.values_equal("a 4-week trial", "the 4-week trial")  # the same text still matches


@pytest.mark.parametrize("word", ["twentyone", "halves", "zeroes", "fourscore", "firstly", "fortnight",
                                  "twelvemonth", "tenths", "sixties", "fourfold", "thirtyish"])
def test_no_number_word_escapes(word):
    text = f"They counted {word} on the board."
    assert numbers.tokens(text) or numbers.stray(text), word
    assert not understand._cite(text, "s1", text, _seg(text))["ok"] or numbers.tokens(text)


def test_the_stem_allowlist_is_short_and_holds_no_number_word():
    assert len(numbers.STEM_ALLOWLIST) <= 80  # measured words only (see the report)
    assert not numbers.STEM_ALLOWLIST & numbers._WORDS
    assert numbers.stray("Someone often sent money over the network.") == []
    assert numbers.stray("the eighteenth batch") or numbers.tokens("the eighteenth batch")


def test_unmapped_quote_is_saved_empty_and_insufficient():
    c = understand._cite("Old Moss is fed daily.", "s1", "Old Moss is fed hourly by robots",
                         _seg("Old Moss is fed every 12 hours."))
    assert not c["ok"] and c["quote"] is None and c.get("unmapped") is True
    found = understand._cite("Old Moss is fed every 12 hours.", "s1", "Old Moss is fed every 12 hours",
                             _seg("Old Moss is fed every 12 hours."))
    assert found["ok"] and "unmapped" not in found


def _library(tmp_path, segs):
    return SimpleNamespace(file=str(tmp_path / "shelves.jsonl"), page=lambda sid: {"title": "T", "content_hash": "h"},
                           segments=lambda sid: segs)


def _all_rows_encode(tmp_path):
    for line in (tmp_path / "understand.jsonl").read_bytes().splitlines():
        json.loads(line.decode("utf-8"))  # strict UTF-8: a lone surrogate would fail here


def test_lone_surrogates_in_usage_and_source_never_raise(tmp_path):
    segs = [{"id": "segment.0001", "text": "Old Moss \udcff is fed every 12 hours.", "page": 1, "heading": "H\ud800"}]

    class Router:
        providers: dict = {}

        def generate_request(self, request, **kw):
            body = json.dumps({"claims": [{"id": "a1", "text": "Old Moss is fed every 12 hours.",
                                           "segment_id": "segment.0001", "quote": "is fed every 12 hours"}],
                               "concepts": []})
            return SimpleNamespace(status="ok", provider=kw.get("provider"), text=body,
                                   usage=json.loads('{"prompt_tokens": 5, "note": "\\ud800"}'))

    library = _library(tmp_path, segs)
    understand.preview(library, ("mock", None), "src")
    result = understand.extract(library, Router(), "src", provider="mock", force=True)
    json.dumps(result, ensure_ascii=False).encode("utf-8")
    assert result["claims"]
    _all_rows_encode(tmp_path)


def test_name_finder_matches_a_plain_search():
    rng = random.Random(3)
    names = {"".join(rng.choice("abc ") for _ in range(rng.randint(2, 6))).strip() or "ab" for _ in range(80)}
    names = {n for n in names if len(n) >= 2}
    finder = understand._NameFinder(names)
    for _ in range(200):
        text = "".join(rng.choice("abc ") for _ in range(rng.randint(0, 40)))
        assert finder.find(text) == {n for n in names if n in text}
    assert understand._NameFinder(set()).find("anything") == set()


def test_candidate_pairs_score_at_most_max_candidates(monkeypatch):
    claims = [{"id": f"w{i}.c1", "text": f"shared common words appear here {i}", "citations": [{"chapter": None}]}
              for i in range(600)]
    assert len(understand.candidate_pairs(claims, [])) == understand.MAX_PAIRS
    monkeypatch.setattr(understand, "MAX_CANDIDATES", 3)
    assert len(understand.candidate_pairs(claims, [])) <= 3


_LINE = re.compile(r"^\[(segment\.\d{4})[^\]]*\] (.*)$", re.M)


def _run(tmp_path, size):
    rng = random.Random(7)
    vocab = ["".join(rng.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(rng.randint(4, 9))) for _ in range(3000)]
    words = []
    for _ in itertools.count():
        words.append(rng.choice(vocab) if rng.random() > 0.1 else str(rng.randint(1, 999)))
        if sum(map(len, words)) + len(words) >= size:
            break
    text = " ".join(words)[:size]
    segs = [{"id": f"segment.{n:04d}", "text": text[p:p + 480], "page": 1 + n // 10, "heading": f"Ch {n // 40}"}
            for n, p in enumerate(range(0, len(text), 480))]
    counter = [0]

    class Router:
        providers: dict = {}

        def generate_request(self, request, **kw):
            p = request.prompt
            if p.startswith("ITEMS"):
                return SimpleNamespace(status="ok", provider=kw.get("provider"), text='{"same": []}')
            if p.startswith("PAIRS"):
                ids = re.findall(r"^(p\d+)$", p, re.M)
                return SimpleNamespace(status="ok", provider=kw.get("provider"),
                                       text=json.dumps({"pairs": [{"pair": i, "relation": "none"} for i in ids]}))
            lines = _LINE.findall(p)
            joined = " ".join(b for _s, b in lines)
            claims = [{"id": f"a{n}", "text": (joined[n * 150:n * 150 + 400] or lines[n % len(lines)][1])[:400],
                       "segment_id": lines[n % len(lines)][0], "quote": lines[n % len(lines)][1][:60]}
                      for n in range(20)]
            concepts = []
            for n in range(8):
                counter[0] += 1
                sid, body = lines[(n + 3) % len(lines)]
                k = 2 + (counter[0] * 7) % 119  # many distinct name lengths
                concepts.append({"name": (joined * 2)[n * 30:n * 30 + k], "definition": body[:50],
                                 "segment_id": sid, "quote": body[:50]})
            return SimpleNamespace(status="ok", provider=kw.get("provider"),
                                   text=json.dumps({"concepts": concepts, "claims": claims}))

    (tmp_path / str(size)).mkdir()
    start = clock()  # CPU time where the clock allows: other processes on a busy machine do not count
    result = understand.extract(_library(tmp_path / str(size), segs), Router(), "src", provider="mock", force=True)
    assert result["ok"]
    return clock() - start


def test_400k_characters_grow_near_linearly(tmp_path):
    small = _run(tmp_path, 100_000)
    big = _run(tmp_path, 400_000)
    assert big < 8 * small + 10  # linear is 4x; a loose bound so a slow machine does not flake

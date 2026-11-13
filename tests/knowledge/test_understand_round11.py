"""LIB-IDEAL-003 round 11: superscripts, plural and ordinal number words, decimal separators, lone surrogates,
linear pair and quote steps, and the concept merge ruling. The ninth verifier's checks as repository tests."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from sai.runtime import understand
from sai.runtime import understand_numbers as numbers
from tests.timing import LINEAR_8X, growth


def _seg(text):
    return {"s1": {"id": "s1", "text": text, "page": 1, "heading": "H"}}


@pytest.mark.parametrize("claim,quote,source", [
    ("The plot is 102 m.", "The plot is 10² m", "The plot is 10² m."),
    ("Each jar costs 51 dollars.", "Each jar costs 5¹ dollars", "Each jar costs 5¹ dollars."),
    ("Thousands of users joined.", "hundreds of users joined", "Last year hundreds of users joined."),
    ("It began in the twentieth century.", "in the nineteenth century", "It began in the nineteenth century."),
])
def test_no_false_support(claim, quote, source):
    assert not understand._cite(claim, "s1", quote, _seg(source))["ok"]


@pytest.mark.parametrize("a,b", [("10² cells", "102 cells"), ("rate ٣٫٥", "rate ٥٫٣"), ("rate 3·5", "rate 5·3"),
                                 ("rate 3‧5", "rate 5‧3"), ("hundreds of jars", "thousands of jars"),
                                 ("thirteenth batch", "fourteenth batch"), ("once a day", "twice a day"),
                                 ("H₂O", "H₃O")])
def test_different_number_text_never_merges(a, b):
    assert not numbers.values_equal(a, b)


def test_superscripts_and_subscripts_are_marked():
    assert numbers.tokens("10² m") == ["10^2m"]
    assert numbers.tokens("x₂ = 5") == ["_2", "5"]  # the subscript 2 is read and keeps its mark (round 12)


def test_words_built_on_a_number_word_fail_closed():
    assert numbers.stray("about tenths of a gram") == ["tenths"]
    assert numbers.stray("in the sixties") == ["sixties"]
    by_id = _seg("about tenths of a gram")
    assert not understand._cite("about tenths of a gram", "s1", "about tenths of a gram", by_id)["ok"]
    assert numbers.stray("the tenant") == []  # on the measured allowlist (round 12: "tense" now fails closed)


def test_concept_names_and_definitions_are_compared_separately():
    def concept(cid, name, definition):
        return {"id": cid, "name": name, "definition": definition, "label": "SUPPORTED", "merged": [],
                "citations": [{"segment_id": "s", "quote": "q", "chapter": None}]}

    swapped = [concept("w0.k1", "Tier 2", "Applies after week 3."), concept("w1.k1", "Tier 3", "Applies after week 2.")]
    kept, _cl, _c, _ok = understand.apply_consolidation(json.dumps({"same": [["w0.k1", "w1.k1"]]}), swapped, [])
    assert len(kept) == 2
    same = [concept("w0.k1", "Tier 2", "Applies after week 3."), concept("w1.k1", "Tier 2", "From week 3 on.")]
    kept, _cl, _c, _ok = understand.apply_consolidation(json.dumps({"same": [["w0.k1", "w1.k1"]]}), same, [])
    assert len(kept) == 2  # "week 3" and "3 on" are different number text
    same[1]["definition"] = "It applies after week 3."
    kept, _cl, _c, _ok = understand.apply_consolidation(json.dumps({"same": [["w0.k1", "w1.k1"]]}), same, [])
    assert len(kept) == 1


def _surrogate_library(tmp_path):
    segs = [{"id": "segment.0001", "text": "Old Moss is fed every 12 hours.", "page": 1, "heading": "H"}]
    return SimpleNamespace(file=str(tmp_path / "shelves.jsonl"), page=lambda sid: {"title": "T", "content_hash": "h"},
                           segments=lambda sid: segs)


class SurrogateRouter:
    providers: dict = {}

    def __init__(self, escaped=True):
        self.escaped = escaped

    def generate_request(self, request, **kw):
        if request.prompt.startswith(("ITEMS", "PAIRS")):
            return SimpleNamespace(status="ok", provider=kw.get("provider"), text="{}")
        bad = "\\ud800" if self.escaped else "\ud800"
        body = ('{"claims": [{"id": "a1", "text": "Old Moss ' + bad + ' is fed every 12 hours.", '
                '"segment_id": "segment.0001", "quote": "Old Moss is fed every 12 hours"}], "concepts": []}')
        return SimpleNamespace(status="ok", provider=kw.get("provider"), text=body)


@pytest.mark.parametrize("escaped", [True, False], ids=["escape", "raw"])
def test_a_lone_surrogate_is_a_bad_answer_and_never_raises(tmp_path, escaped):
    library = _surrogate_library(tmp_path)
    result = understand.extract(library, SurrogateRouter(escaped), "src", provider="mock", force=True)
    assert result["windows_failed"] == [0] and not result["claims"]
    assert not understand.answer_ok("map:0", '{"claims": [{"text": "\\ud800"}]}')
    rows = understand._rows(library)
    assert any(r.get("bad") for r in rows if r.get("type") == "answer")


def test_an_unwritable_result_is_stored_as_failed(tmp_path, monkeypatch):
    library = _surrogate_library(tmp_path)
    real = understand._append

    def append(lib, row):
        if row.get("type") == "result" and row["result"].get("ok"):
            raise UnicodeEncodeError("utf-8", "x", 0, 1, "surrogates not allowed")
        real(lib, row)

    monkeypatch.setattr(understand, "_append", append)

    class Good(SurrogateRouter):
        def generate_request(self, request, **kw):
            if request.prompt.startswith(("ITEMS", "PAIRS")):
                return SimpleNamespace(status="ok", provider=kw.get("provider"), text="{}")
            return SimpleNamespace(status="ok", provider=kw.get("provider"), text=json.dumps({"claims": [
                {"id": "a1", "text": "Old Moss is fed every 12 hours.", "segment_id": "segment.0001",
                 "quote": "Old Moss is fed every 12 hours"}], "concepts": []}))

    result = understand.extract(library, Good(), "src", provider="mock", force=True)
    assert result["ok"] is False and result["error"] == "result_not_encodable"
    assert not understand._RUNNING


# -- performance: generous bounds, so a slow machine does not flake ------------------------------------------

def _claims(n):
    return [{"id": f"w{i // 20}.c{i % 20 + 1}", "text": f"Batch {i} rested {i % 9} hours with flour and water jars",
             "citations": [{"chapter": None}]} for i in range(n)]


def test_candidate_pairs_grows_near_linearly():
    concepts = [{"name": f"Batch {i}"} for i in range(800)]
    ratio, small, big = growth(lambda args: understand.candidate_pairs(*args),
                               (_claims(400), concepts[:100]), (_claims(3200), concepts))
    assert ratio < LINEAR_8X, f"{small:.3f}s -> {big:.3f}s (x{ratio:.1f})"


def test_200k_characters_with_wrong_segment_quotes_stay_fast(tmp_path, monkeypatch):
    from sai.cognition import grounding

    sentence = "Batch {i} rested 1{j} hours at 2{k} C and used 3,{i:03d} g of flour with seventy-two jars. "
    text = "".join(sentence.format(i=i, j=i % 10, k=i % 7) for i in range(2300))[:200_000]
    segs = [{"id": f"segment.{n:04d}", "text": text[p:p + 480], "page": 1 + n // 10, "heading": f"Ch {n // 40}"}
            for n, p in enumerate(range(0, len(text), 480))]
    by_id = {s["id"]: s for s in segs}
    # The fallback stays linear because each segment is normalized once per run (cached). Count normalize
    # calls, not seconds: a busy machine does not change the count, and a lost cache multiplies it by ~2000.
    understand._located.cache_clear()
    calls = [0]
    real = grounding.normalize

    def counted(text):
        calls[0] += 1
        return real(text)

    monkeypatch.setattr(grounding, "normalize", counted)
    for n in range(2000):
        body = segs[(n * 7) % len(segs)]["text"]
        quote = body[(n * 37) % 300:(n * 37) % 300 + 60]
        understand._cite(quote, "segment.9999", quote, by_id)  # a wrong segment: the fallback searches them all
    # _located normalizes a segment one character at a time; each quote is normalized at most 3 times.
    assert calls[0] <= len(text) + 3 * 2000, calls[0]

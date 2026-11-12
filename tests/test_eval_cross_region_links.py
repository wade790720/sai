"""The cross-region link harness: corpus rules and the scoring that needs no model."""

from __future__ import annotations

import os
from collections import Counter

import pytest

from scripts import eval_cross_region_links as h


@pytest.fixture(scope="module")
def corpus():
    return h.load_corpus()


def test_corpus_meets_the_ticket(corpus):
    per_region = Counter(s["region"] for s in corpus["sources"])
    assert len(per_region) >= 3 and all(3 <= n <= 5 for n in per_region.values())
    assert "chess" in per_region
    assert sorted(corpus["order"]) == sorted(corpus["by_source"])
    region = corpus["passage_region"]
    assert len(corpus["expected_links"]) >= 10 and len(corpus["must_not_link"]) >= 10
    for e in corpus["expected_links"]:
        assert region[e["a"]] != region[e["b"]], e["id"]
    expected = {h.link_key(e["a"], e["b"]) for e in corpus["expected_links"]}
    for a, b in corpus["must_not_link"]:
        assert a in region and b in region and h.link_key(a, b) not in expected


def test_a_quote_finds_its_passage(corpus):
    assert h.locate("少了一個兵看得見，多出來的時間卻看不見", corpus) == "chess-1#P2"
    assert h.locate("not in the corpus at all", corpus) is None
    assert h.quote_of({"support": "corpus:chess-1: 少了一個兵看得見"}) == "少了一個兵看得見"


def _concept(cid, passage, region):
    return {"id": cid, "name": cid, "description": "", "quote": "q" if passage else "", "passage": passage,
            "region": region}


def _graph():
    concepts = {
        "a": _concept("a", "chess-2#P2", "chess"),
        "b": _concept("b", "psych-1#P2", "psych"),
        "c": _concept("c", "psych-1#P3", "psych"),
        "d": _concept("d", "stoic-2#P2", "stoic"),
        "e": _concept("e", None, "game"),
        "f": _concept("f", "chess-1#P1", "chess"),
        "g": _concept("g", "chess-3#P1", "chess"),
    }
    rel = lambda i, s, t, typ="APPLIES_TO": {"id": i, "source": s, "target": t, "type": typ, "notes": "",  # noqa: E731
                                             "status": "HYPOTHESIZED"}
    return {"concepts": concepts, "relations": [
        rel("r1", "a", "b"),          # expected E1
        rel("r2", "c", "d"),          # must-not pair
        rel("r3", "a", "e"),          # hypothesis: e has no passage
        rel("r4", "b", "g", "RELATED_TO"),  # unlisted, judged by hand
        rel("r5", "a", "f"),          # same region: not cross
    ]}


def test_scoring_follows_section_3(corpus):
    judgments = {f"{h.link_key('psych-1#P2', 'chess-3#P1')}|RELATED_TO": {"correct": False, "why": "unrelated"}}
    s = h.score_links(_graph(), corpus, judgments)
    verdicts = {r["id"]: r["verdict"] for r in s["rows"]}
    assert verdicts == {"r1": "expected:E1", "r2": "violation", "r3": "hypothesis", "r4": "judged",
                        "r5": "unjudged"}
    assert s["cross_total"] == 4 and s["cross_correct"] == 1 and s["precision"] == 0.25
    assert s["violations"] == 1 and s["cross_hypotheses"] == 1 and s["cross_unjudged"] == 0
    assert s["expected_found"] == ["E1"] and s["recall"] == round(1 / 12, 3)


def test_an_unjudged_link_blocks_a_pass(corpus):
    s = h.score_links(_graph(), corpus, {})
    assert s["cross_unjudged"] == 1
    answers = [{"cited_regions": ["chess", "psych"]}] * 5
    assert h.verdict(s, answers)["checks"]["precision"] is False


def test_only_real_note_numbers_count():
    notes = [{"regions": ["chess"]}, {"regions": ["psych", "stoic"]}]
    assert h.cited_regions("先這樣 [K1]，再那樣 [K2]，還有 [K9]。", notes) == ["chess", "psych", "stoic"]
    assert h.cited_regions("沒有引用。", notes) == []


def test_the_walk_goes_two_steps_and_skips_hypotheses():
    g = _graph()
    notes = h.walk_notes(["c"], g)
    refs = [n["ref"] for n in notes]
    # c -r2-> d (one step); nothing past d. a, b are not reachable from c.
    assert refs == ["c", "r2", "d"]
    notes = h.walk_notes(["g"], g)
    refs = [n["ref"] for n in notes]
    # g -r4-> b, then b -r1-> a; r3 (to e, no passage) is never walked.
    assert refs[:5] == ["g", "r4", "b", "r1", "a"] and "r3" not in refs
    assert len(h.walk_notes(["a"], g, cap=2)) == 2


@pytest.mark.real_provider
def test_the_baseline_runs_on_qwen(tmp_path):
    """Runs the production path on the corpus with Qwen. Needs SAI_TEST_REAL_PROVIDERS=1 and
    SAI392_ENV_FILE pointing at a dotenv with DASHSCOPE_API_KEY."""
    env_file = os.environ.get("SAI392_ENV_FILE")
    if not env_file:
        pytest.skip("set SAI392_ENV_FILE")
    assert h.main(["run", "--approach", "baseline", "--env-file", env_file, "--out", str(tmp_path)]) == 0
    summary = h.score(tmp_path, h.load_corpus(), None)
    assert summary["baseline"]["usage_total"]["calls"] >= len(h.load_corpus()["order"])

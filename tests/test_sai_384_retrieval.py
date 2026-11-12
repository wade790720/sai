"""The SAI-384 retrieval harness: status rules, the walk, scoring. A fake embedder; no model calls."""

from __future__ import annotations

import hashlib
import json

import pytest

from scripts import eval_claims_links_retrieval as h
from scripts import eval_cross_region_links as ref


@pytest.fixture(scope="module")
def corpus():
    return ref.load_corpus()


@pytest.fixture(scope="module")
def fixture():
    return h.load_fixture()


@pytest.fixture()
def world(corpus, fixture):
    return h.build_world(corpus, fixture)


# ------------------------------------------------------------ fixture

def test_fixture_names_real_passages_and_questions(corpus, fixture):
    passages = set(corpus["passage_region"])
    assert set(fixture["relevant"]) == {q["id"] for q in corpus["questions"]}
    for qid, rel in fixture["relevant"].items():
        assert rel and set(rel) <= passages, qid
    assert len(fixture["unrelated"]) == 17 and len(set(fixture["unrelated"])) == 17
    spec = fixture["claims"]
    named = spec["confirmed"] + list(spec["disputed"]) + spec["rejected"] + spec["stale_rev"] + spec["no_rev"] \
        + list(spec["refined_support"])
    assert set(named) <= passages
    assert set(spec["withdrawn_sources"]) <= set(corpus["by_source"])


def test_one_claim_per_passage_whose_quote_finds_its_passage(corpus, world):
    assert len(world["claims"]) == len(corpus["passages"])
    for claim in world["claims"].values():
        ev = claim["evidence"][0]
        assert ref.locate(ev["quote"], corpus) == ev["passage"], claim["id"]


# ------------------------------------------------------------ status rules

def test_rule1_confirmed_is_owner_adopted_not_true(world):
    note, why = h.gate_claim(world["claims"]["clm-stoic-1#P2"], world)
    assert why is None and note["stance"] == "owner_adopted"
    assert not {"true", "verified", "is_true"} & set(note)
    assert "真" not in note["text"].split("：")[0]


def test_rule2_disputed_brings_its_counter(world):
    note, _ = h.gate_claim(world["claims"]["clm-psych-1#P1"], world)
    assert note["stance"] == "disputed"
    assert [c["source_id"] for c in note["counters"]] == ["counter-1"]
    assert note["counters"][0]["quote"].startswith("有研究認為")


def test_rule3_candidate_is_unconfirmed(world, corpus):
    note, _ = h.gate_claim(world["claims"]["clm-chess-1#P2"], world)
    assert note["stance"] == "unconfirmed"
    concept = {"id": "c1", "name": "棄兵", "description": "", "quote": "x", "passage": "chess-1#P2",
               "region": "chess", "status": "CANDIDATE"}
    cnote, _ = h.gate_concept(concept, world)
    assert cnote["stance"] == "unconfirmed" and cnote["role"] == "evidence"


@pytest.mark.parametrize("status", sorted(h.OFF_STATUSES))
def test_rule4_rejected_retired_archived_never_reach_notes(world, status):
    claim = dict(world["claims"]["clm-chess-1#P2"], status=status)
    assert h.gate_claim(claim, world) == (None, status)


def test_rule4_withdrawn_source_drops_the_claim_and_the_concept(world):
    assert h.gate_claim(world["claims"]["clm-game-2#P1"], world) == (None, "withdrawn_source")
    concept = {"id": "c2", "name": "囚徒困境", "description": "", "quote": "x", "passage": "game-2#P1",
               "region": "game", "status": "CANDIDATE"}
    assert h.gate_concept(concept, world) == (None, "withdrawn_source")


def test_rule5_a_link_is_a_clue_never_evidence(world):
    graph = {"concepts": {"a": {"id": "a", "name": "A", "region": "chess", "passage": "chess-1#P1"},
                          "b": {"id": "b", "name": "B", "region": "psych", "passage": "psych-1#P1"}},
             "relations": [{"id": "r", "source": "a", "target": "b", "type": "SUPPORTS", "notes": "",
                            "status": "HYPOTHESIZED"}]}
    note = h.link_note(graph["relations"][0], graph)
    assert note["role"] == "clue" and note["evidence"] == []
    bad = dict(note, role="evidence")
    assert h.gate_violations([bad], world) == ["r: a link as evidence"]


def test_rule6_refined_document_is_not_an_independent_source(world):
    note, _ = h.gate_claim(world["claims"]["clm-stoic-1#P3"], world)
    keys = [e["independence_key"] for e in note["evidence"]]
    assert keys == ["stoic-1", None]
    assert note["regions"] == ["stoic"]
    only_refined = dict(world["claims"]["clm-stoic-1#P3"])
    only_refined["evidence"] = [e for e in only_refined["evidence"] if e["source_id"] == "refined-stoic"]
    assert h.gate_claim(only_refined, world) == (None, "sai_refined_only")


@pytest.mark.parametrize("passage", [None, "refined-stoic#P1"])
def test_rule6_a_concept_from_a_refined_document_is_a_clue(world, passage):
    concept = {"id": "c3", "name": "看法", "description": "", "quote": "x", "passage": passage,
               "source": "refined-stoic", "region": "stoic", "status": "CANDIDATE"}
    note, why = h.gate_concept(concept, world)
    assert why is None and note["role"] == "clue" and note["evidence"] == []


def test_source_check_follows_sai_388(world):
    states = {cid: h.gate_claim(world["claims"][cid], world)[0]["evidence"][0]["source_check"]
              for cid in ("clm-chess-1#P1", "clm-chess-1#P3", "clm-psych-3#P2")}
    assert states["clm-chess-1#P1"] == {"state": "current", "reason": None}
    assert states["clm-chess-1#P3"] == {"state": "needs_review", "reason": "hash_mismatch"}
    assert states["clm-psych-3#P2"] == {"state": "unknown", "reason": None}


def test_gate_violations_catch_each_broken_rule(world):
    good, _ = h.gate_claim(world["claims"]["clm-psych-1#P1"], world)
    assert h.gate_violations([good], world) == []
    lines = h.gate_violations([dict(good, stance="owner_adopted", counters=[]),
                               dict(good, ref="clm-psych-2#P2"),
                               dict(good, ref="clm-chess-1#P2", stance="owner_adopted", counters=[])], world)
    assert any("disputed without" in v for v in lines)
    assert any("rejected claim" in v for v in lines)
    assert any("candidate shown as owner_adopted" in v for v in lines)


# ------------------------------------------------------------ the walk

def _graph(corpus):
    def c(cid, passage):
        return {"id": cid, "name": cid, "description": "", "status": "CANDIDATE",
                "quote": next(p["text"] for p in corpus["passages"] if p["id"] == passage)[:20],
                "passage": passage, "region": corpus["passage_region"][passage]}
    concepts = {"k1": c("k1", "chess-2#P2"), "k2": c("k2", "psych-1#P2"), "k3": c("k3", "stoic-1#P1"),
                "k4": c("k4", "game-2#P1")}
    rels = [{"id": "r1", "source": "k1", "target": "k2", "type": "APPLIES_TO", "notes": "", "status": "HYPOTHESIZED"},
            {"id": "r2", "source": "k2", "target": "k3", "type": "RELATED_TO", "notes": "", "status": "HYPOTHESIZED"},
            {"id": "r3", "source": "k3", "target": "k4", "type": "RELATED_TO", "notes": "", "status": "HYPOTHESIZED"}]
    return {"concepts": concepts, "relations": rels}


def test_walk_reaches_two_steps_attaches_claims_and_gates(corpus, world):
    graph = _graph(corpus)
    got = h.semantic_walk({"k1": 0.8, "k4": 0.1, "clm-psych-2#P2": 0.7}, graph, world, floor=0.45)
    assert [s["ref"] for s in got["seeds"]] == ["k1", "clm-psych-2#P2"]
    kinds = [(n["kind"], n["ref"]) for n in got["notes"]]
    assert ("concept", "k3") in kinds  # two steps out
    assert ("link", "r1") in kinds and ("link", "r2") in kinds
    assert ("claim", "clm-chess-2#P2") in kinds  # attached by passage
    assert {"ref": "clm-psych-2#P2", "reason": "rejected"} in got["excluded"]
    assert h.gate_violations(got["notes"], world) == []


def test_nothing_over_the_floor_brings_nothing(corpus, world):
    got = h.semantic_walk({"k1": 0.44, "clm-chess-1#P1": 0.3}, _graph(corpus), world, floor=0.45)
    assert got == {"seeds": [], "notes": [], "excluded": []}


def test_chat_recall_uses_the_production_recall(corpus, world):
    graph = _graph(corpus)
    graph["concepts"]["k1"]["name"] = "連續失誤 棋手 冒險"
    store, owner, back = h.recall_store(graph)
    got = h.chat_recall("棋手為什麼連續失誤之後會冒險", graph, world, store, owner, back)
    assert any(n["ref"] == "k1" for n in got["notes"])
    assert h.chat_recall("天氣好熱", graph, world, store, owner, back)["notes"] == []


# ------------------------------------------------------------ scoring

def test_score_question_counts_evidence_only(corpus, world):
    note, _ = h.gate_claim(world["claims"]["clm-chess-2#P2"], world)
    link = {"kind": "link", "ref": "r", "role": "clue", "regions": ["stoic"], "evidence": [], "counters": []}
    s = h.score_question({"notes": [note, link]}, ["chess-2#P2", "psych-1#P2"], corpus)
    assert s["recall"] == 0.5 and s["claim_recall"] == 0.5 and s["concept_recall"] == 0.0
    assert s["integrity"] == 1.0 and s["relevance"] == 1.0 and s["regions"] == ["chess"]
    empty = h.score_question({"notes": []}, ["chess-2#P2"], corpus)
    assert empty["integrity"] is None and empty["recall"] == 0.0


def _run(recall, relevance=0.6, regions=2.4, multi=4, unrelated=0, violations=0):
    return {"recall": recall, "concept_recall": recall, "claim_recall": 0.0, "integrity": 1.0,
            "relevance": relevance, "mean_regions": regions, "multi_region": multi,
            "unrelated_with_notes": unrelated, "violations": violations}


def test_verdict_uses_the_median_and_needs_three_runs():
    runs = [_run(0.6), _run(0.2), _run(0.7)]
    v = h.arm_verdict(runs, baseline_recall=0.0)
    assert v["median"]["recall"] == 0.6 and v["pass"]
    assert not h.arm_verdict(runs, baseline_recall=0.6)["pass"]  # must beat chat recall
    assert h.arm_verdict(runs[:2], 0.0)["blocked"] and not h.arm_verdict(runs[:2], 0.0)["pass"]
    assert not h.arm_verdict([_run(0.6, unrelated=2)] * 3, 0.0)["pass"]
    assert not h.arm_verdict([_run(0.6, violations=1)] * 3, 0.0)["pass"]
    none_rel = [dict(_run(0.6), relevance=None)] * 3
    assert h.arm_verdict(none_rel, 0.0)["median"]["relevance"] == 0


def test_decide_prefers_fewer_unrelated_notes():
    arms = {"semantic_walk": {"pass": True, "median": {"unrelated_with_notes": 1, "recall": 0.9}},
            "semantic_walk_strict": {"pass": True, "median": {"unrelated_with_notes": 0, "recall": 0.6}}}
    assert h.decide(arms) == {"go": True, "arm": "semantic_walk_strict"}
    assert h.decide({"semantic_walk": {"pass": False}}) == {"go": False, "arm": None}


class FakeEmbedder:
    """MOCK: a bag of characters, so texts that share characters are close."""
    embedding_model, dim = "fake", 64

    def embed(self, texts):
        vecs = []
        for t in texts:
            v = [0.0] * self.dim
            for ch in t:
                v[int(hashlib.md5(ch.encode()).hexdigest(), 16) % self.dim] += 1.0
            vecs.append(v)
        return type("E", (), {"vectors": vecs, "tokens": sum(len(t) for t in texts)})()


def test_run_and_score_end_to_end_with_a_fake_embedder(tmp_path, corpus, fixture, monkeypatch):
    monkeypatch.setattr(h, "PRIMARY", ("candidate-r1", "candidate-r2", "candidate-r3"))
    monkeypatch.setattr(h, "SECONDARY", ())
    for g in h.PRIMARY:
        result = h.run(g, tmp_path, corpus, fixture, FakeEmbedder())
        assert set(result["arms"]) == set(h.ARMS)
        assert len(result["arms"]["chat_recall"]["unrelated"]) == 17
    summary = h.score(tmp_path, corpus, fixture)
    part = summary["primary"]
    assert {a: v["runs"] for a, v in part["arms"].items()} == dict.fromkeys(h.ARMS, 3)
    assert all(r["violations"] == 0 for runs in part["runs"].values() for r in runs)
    assert json.loads((tmp_path / "score.json").read_text(encoding="utf-8"))["primary"]["decision"] is not None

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


def test_a_mechanism_relation_needs_its_mechanism_and_a_quote_from_each_passage():
    src = {"quote": "少了一個兵看得見，多出來的時間卻看不見。"}
    tgt = {"quote": "損失帶來的痛苦大約是收穫的兩倍。"}
    ok = {"mechanism": "損失比收穫更有感", "source_quote": "少了一個兵 看得見", "target_quote": "損失帶來的痛苦"}
    assert h.quote_problem(ok, src, tgt) is None  # spacing and punctuation are folded
    assert h.quote_problem({**ok, "mechanism": " "}, src, tgt) == "no mechanism"
    assert h.quote_problem({**ok, "source_quote": "棄兵很好"}, src, tgt) == "source quote not in passage"
    assert h.quote_problem({**ok, "target_quote": ""}, src, tgt) == "target quote not in passage"


def _run(approach, tag, graph, *, cited=("chess", "psych")):
    answers = [{"id": f"Q{i}", "answer": "[K1]", "notes": [{"regions": list(cited)}]} for i in range(5)]
    passes = [{"rejected": [{"kind": "relation", "reason": "unknown relation_type 'CAUSES'"}],
               "link": {"rejected": [{"reason": "source quote not in passage"}]}}]
    return {"approach": approach, "run": tag, "model": "m", "graph": graph, "answers": answers,
            "passes": passes, "usage": {"growth": {"calls": 1}}, "sources": 12}


def _write_runs(tmp_path, runs):
    import json
    for r in runs:
        (tmp_path / f"{r['approach']}-{r['run']}.json").write_text(json.dumps(r), encoding="utf-8")


def test_the_judging_sheet_is_blind_and_judges_each_link_once(tmp_path, corpus):
    g = _graph()
    for rel in g["relations"]:
        rel["by"] = "link"
    _write_runs(tmp_path, [_run("candidate", "r1", g), _run("rerank", "r1", g), _run("mechanism", "r2", g)])
    rows = h.judging_sheet(tmp_path, corpus, seed=1)
    # r4 is the only unjudged cross-region link; three runs of three arms make one item.
    assert [r["key"] for r in rows] == [f"{h.link_key('psych-1#P2', 'chess-3#P1')}|RELATED_TO"]
    text = repr(rows)
    assert not any(a in text for a in ("candidate", "rerank", "mechanism", "r1", "r2"))
    assert rows[0]["passage_1"]["text"] and rows[0]["passage_2"]["text"] and rows[0]["id"] == "J001"


def test_an_arm_passes_on_the_median_of_three_runs(tmp_path, corpus):
    good = {"concepts": _graph()["concepts"], "relations": [
        {"id": "r1", "source": "a", "target": "b", "type": "APPLIES_TO", "notes": "", "by": "link"}]}
    empty = {"concepts": _graph()["concepts"], "relations": []}
    _write_runs(tmp_path, [_run("candidate", "r1", good), _run("candidate", "r2", empty),
                           _run("candidate", "r3", good), _run("rerank", "r1", good)])
    s = h.score(tmp_path, corpus, None)
    cand, rerank = s["arms"]["candidate"], s["arms"]["rerank"]
    assert cand["values"]["precision"] == [1.0, 0.0, 1.0]  # no cross link counts as 0
    assert cand["median"]["precision"] == 1.0 and cand["range"]["recall"] == [0.0, round(1 / 12, 3)]
    assert cand["checks"]["precision"] and cand["checks"]["regions"] and not cand["checks"]["recall"]
    assert rerank["complete"] is False and rerank["pass"] is False  # one run decides nothing
    assert s["runs"]["candidate-r1"]["rejections"] == {
        "growth": {"relation: unknown type": 1}, "link": {"relation: source quote not in passage": 1}}


def test_the_sheet_order_is_fixed_and_hides_prompt_ids(tmp_path, corpus):
    g = _graph()
    g["relations"].append({"id": "r6", "source": "d", "target": "f", "type": "SUPPORTS",
                           "notes": "X1 與 N2 共享同一機制，V3 亦然；NX12 不是編號", "status": "HYPOTHESIZED"})
    _write_runs(tmp_path, [_run("verified", "r1", g)])
    rows = h.judging_sheet(tmp_path, corpus)
    assert rows == h.judging_sheet(tmp_path, corpus)  # SHEET_SEED, not a fresh shuffle
    statement = next(s for r in rows for s in r["statements"] if "SUPPORTS" in s)
    assert statement.endswith("該概念 與 該概念 共享同一機制，該概念 亦然；NX12 不是編號")


class _Store:
    """The bits of KnowledgeCandidateStore that drop_growth_cross touches."""

    def __init__(self, ids):
        import threading
        self._lock, self._by_id, self._order = threading.Lock(), dict.fromkeys(ids), list(ids)


def test_growth_cross_region_relations_leave_the_store(monkeypatch, corpus):
    g = _graph()
    monkeypatch.setattr(h, "snapshot", lambda *_a: g)
    store = _Store([r["id"] for r in g["relations"]])
    # r1 (chess-psych) and r3 (chess-game, one end without a passage) are cross-region; r5 is not;
    # r2 is cross-region but was not written by this growth pass.
    dropped = h.drop_growth_cross(store, None, corpus, ["r1", "r3", "r5"])
    assert [d["id"] for d in dropped] == ["r1", "r3"]
    assert store._order == ["r2", "r4", "r5"] and set(store._by_id) == {"r2", "r4", "r5"}


def test_the_verified_arm_writes_only_relations_that_pass_the_strict_check(monkeypatch, corpus):
    import json
    import types

    import sai.cognition.capabilities as caps

    concepts = {f"c{i}": {"id": f"c{i}", "name": f"c{i}", "description": "", "quote": f"原文{i}。",
                          "passage": "chess-1#P1", "region": "chess"} for i in range(13)}
    monkeypatch.setattr(h, "snapshot", lambda *_a: {"concepts": concepts, "relations": []})
    written = []

    class Plane:
        def __init__(self, *_a, **_k):
            pass

        def propose_relation(self, **kw):
            written.append(kw)

    monkeypatch.setattr(caps, "CognitivePlane", Plane)
    replies = iter([
        json.dumps({"relations": [
            {"source": "N1", "target": f"X{i}", "relation_type": "SUPPORTS", "notes": "proposer", "rationale": "r"}
            for i in range(1, 6)] + [{"source": "N1", "target": "X99", "rationale": "r"}]}),
        json.dumps({"checks": [
            {"id": "V1", "mechanism": "同一機制", "source_quote": "原文0", "target_quote": "原文1"},
            {"id": "V2", "mechanism": "", "source_quote": "原文0", "target_quote": "原文2"},
            {"id": "V3", "mechanism": "m", "source_quote": "原文0", "target_quote": "不在原文"},
            {"id": "V4", "mechanism": "m", "source_quote": "原文0", "target_quote": "原文4"}]}),
    ])
    prompts = []

    def chat(_router, _model, system, prompt, **_k):
        prompts.append((system, prompt))
        return next(replies)

    monkeypatch.setattr(h, "chat", chat)
    emb = types.SimpleNamespace(vectors=lambda texts: [[1.0, float(i)] for i, _t in enumerate(texts)])
    service = types.SimpleNamespace(candidates=None, ref=None, growth=None)
    out = h.link_pass(service, None, "m", emb, corpus, "chess-9", ["c0"], h.APPROACHES["verified"])
    assert out["shown"] == 10  # the verified arm's pool, not the candidate's 5
    assert prompts[0][0] == h.LINK_SYSTEM and prompts[1][0] == h.VERIFY_SYSTEM
    assert "proposer" not in prompts[1][1]  # the verifier never sees the proposer's notes
    assert [w["notes"] for w in written] == ["同一機制", "m"]
    assert sorted(r["reason"] for r in out["rejected"]) == [
        "unknown id or no rationale", "verify: no mechanism", "verify: no verify entry",
        "verify: target quote not in passage"]
    assert out["verify"]["passed"] == 2


def test_an_unreadable_link_answer_is_asked_once_more_then_the_source_is_marked_failed(monkeypatch, corpus):
    import json
    import types

    import sai.cognition.capabilities as caps

    concepts = {f"c{i}": {"id": f"c{i}", "name": f"c{i}", "description": "", "quote": f"原文{i}。",
                          "passage": "chess-1#P1", "region": "chess"} for i in range(3)}
    monkeypatch.setattr(h, "snapshot", lambda *_a: {"concepts": concepts, "relations": []})
    written = []
    monkeypatch.setattr(caps, "CognitivePlane", lambda *_a, **_k: types.SimpleNamespace(
        propose_relation=lambda **kw: written.append(kw)))
    good = json.dumps({"relations": [{"source": "N1", "target": "X1", "relation_type": "SUPPORTS",
                                      "notes": "n", "rationale": "r"}]})
    two_objects = '{"relations": []} {"relations": []}'  # the SAI-409 G-r1 answer: "Extra data"
    emb = types.SimpleNamespace(vectors=lambda texts: [[1.0, float(i)] for i, _t in enumerate(texts)])
    service = types.SimpleNamespace(candidates=None, ref=None, growth=None)

    def link(replies, arm):
        it = iter(replies)
        monkeypatch.setattr(h, "chat", lambda *_a, **_k: next(it))
        return h.link_pass(service, None, "m", emb, corpus, "chess-9", ["c0"], h.APPROACHES[arm])

    out = link(["not json", good], "candidate")  # the retry reads: written as usual
    assert out["written"] == 1 and out["parse_retries"] == ["not json"] and "link_failed" not in out
    out = link([two_objects, "still not json"], "candidate")
    assert out["link_failed"] == "proposal" and out["written"] == 0 and len(written) == 1
    checks = json.dumps({"checks": [{"id": "V1", "mechanism": "m", "source_quote": "原文0", "target_quote": "原文1"}]})
    out = link([good, "bad", "bad again"], "verified")  # the verify answer fails twice
    assert out["link_failed"] == "verify" and out["written"] == 0 and len(written) == 1
    out = link([good, "bad", checks], "verified")
    assert out["written"] == 1 and out["verify"]["parse_retries"] == ["bad"]


@pytest.mark.real_provider
def test_the_baseline_runs_on_qwen(tmp_path):
    """Runs the production path on the corpus with Qwen. Needs SAI_TEST_REAL_PROVIDERS=1 and
    SAI392_ENV_FILE pointing at a dotenv with DASHSCOPE_API_KEY."""
    env_file = os.environ.get("SAI392_ENV_FILE")
    if not env_file:
        pytest.skip("set SAI392_ENV_FILE")
    assert h.main(["run", "--approach", "baseline", "--env-file", env_file, "--out", str(tmp_path)]) == 0
    summary = h.score(tmp_path, h.load_corpus(), None)
    assert summary["runs"]["baseline"]["usage_total"]["calls"] >= len(h.load_corpus()["order"])


def test_a_run_stopped_by_the_provider_keeps_the_sources_it_grew(monkeypatch, tmp_path, corpus):
    import types

    import sai.runtime.growth_service as gs

    stop_at = corpus["order"][2]

    class Service:
        def __init__(self, **_k):
            self.candidates = self.ref = None

        def existing_context(self, _text):
            return []

        def from_activated_source(self, *, run_id, **_k):
            if run_id.endswith(stop_at):
                raise SystemExit("provider failed (growth): QUOTA_EXHAUSTED")
            return types.SimpleNamespace(ok=True, ran=True, created=[], model="m", rejected=[], downgraded=[])

    monkeypatch.setattr(gs, "GrowthService", Service)
    monkeypatch.setattr(h, "counted_router", lambda _m: None)
    monkeypatch.setattr(h, "snapshot", lambda *_a: {"concepts": {}, "relations": []})
    with pytest.raises(SystemExit):
        h.run("baseline", "m", tmp_path, corpus, "r1")
    import json

    partial = json.loads((tmp_path / "baseline-r1.partial.json").read_text(encoding="utf-8"))
    assert partial["complete"] is False and partial["model"] == "m"
    assert [p["source"] for p in partial["passes"]] == corpus["order"][:2]
    assert not (tmp_path / "baseline-r1.json").exists()
    assert h.run_files(tmp_path) == []  # scoring never reads a partial run


def test_the_thinking_switch_reaches_every_qwen_call_of_its_phase(monkeypatch):
    import types

    import sai.models.routing as routing
    from sai.models.schema import ModelRequest, ModelResponse

    sent = []

    class Router:
        health = types.SimpleNamespace(get=lambda *_a: None)

        def generate_request(self, request, **_k):
            sent.append((request.metadata or {}).get("extra_body"))
            return ModelResponse(text="{}", provider="qwen", model="m", usage={
                "completion_tokens": 9, "completion_tokens_details": {"reasoning_tokens": 7}})

    monkeypatch.setattr(routing, "ModelRouter", Router)
    monkeypatch.setattr(h, "THINKING", {"growth": True, "link": False, "answer": None})
    meter = h.Meter()
    router = h.counted_router(meter)
    for phase in ("growth", "link", "answer"):
        meter.phase = phase
        router.generate_request(ModelRequest(prompt="p", metadata={"extra_body": {"enable_thinking": False}}))
    # growth overrides production's off; link sends off; answer keeps what the caller sent
    assert [e["enable_thinking"] for e in sent] == [True, False, False]
    assert meter.rows["growth"]["reasoning_tokens"] == 7


def test_one_sheet_covers_several_folders(tmp_path, corpus):
    g = _graph()
    for rel in g["relations"]:
        rel["by"] = "link"
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _write_runs(tmp_path / "b", [_run("candidate", "on-r1", g)])  # only the second folder has runs
    rows = h.judging_sheet([tmp_path / "a", tmp_path / "b"], corpus, seed=1)
    assert rows and rows == h.judging_sheet(tmp_path / "b", corpus, seed=1)

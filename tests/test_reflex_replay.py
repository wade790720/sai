"""scripts/reflex_agreement.py replay over the labeled set: fake provider and fake ledger, no model calls."""

from __future__ import annotations

import csv
import importlib.util
import json
from pathlib import Path

import pytest

from sai.runtime.reflex import MAX_DOMAINS

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("reflex_agreement", REPO / "scripts" / "reflex_agreement.py")
ra = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ra)

ROUTES = {"GENERAL", "REASONING", "CODING", "KNOWLEDGE_EXTRACTION", "VISUAL_DESIGN"}
RELATIONS = {"SUPPORTS", "CONTRADICTS", "INSUFFICIENT"}


def write_set(tmp_path: Path) -> Path:
    """Baseline classify_capability: 'python bug' -> CODING, 'hello' -> GENERAL, 'draw a logo' -> GENERAL."""
    d = tmp_path / "set"
    d.mkdir()
    sets = {
        "model_route": [
            {"id": "mr-1", "text": "fix this python bug", "expected": "CODING", "lang": "en"},
            {"id": "mr-2", "text": "hello", "expected": "GENERAL", "lang": "en"},
            {"id": "mr-3", "text": "draw a logo", "expected": "VISUAL_DESIGN", "lang": "en"},
        ],
        "evidence": [
            {"id": "ev-1", "claim": "A has 5", "evidence": "A has 5", "expected": "SUPPORTS", "lang": "en"},
            {"id": "ev-2", "claim": "A has 5", "evidence": "A has 9", "expected": "CONTRADICTS", "lang": "zh-TW"},
        ],
        "domain_placement": [
            {"id": "dp-1", "title": "t", "summary": "s", "lang": "en", "touched": ["a", "b"], "expected": ["a"],
             "domains": [{"id": "a", "label": "A", "description": "x"}, {"id": "b", "label": "B", "description": "y"}]},
        ],
    }
    for kind, rows in sets.items():
        (d / f"{kind}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return d


class FakeJev:
    name = "jev"
    model = "fake-jev"

    def __init__(self, fail_on: str = "") -> None:
        self.fail_on = fail_on
        self.states: list = []
        self.last_usage = None

    def ask(self, state, questions):
        self.states.append(state)
        self.last_usage = None  # as JevProvider: a failed call leaves no usage behind
        if self.fail_on and self.fail_on in str(state):
            raise TimeoutError("down")
        self.last_usage = {"input_tokens": 100, "output_tokens": 10}
        if "route" in questions:
            return {"route": {"choice": "VISUAL_DESIGN" if "logo" in state else "CODING", "confidence": 0.95}}
        if "relation" in questions:
            return {"relation": {"choice": "SUPPORTS", "confidence": 0.5}}
        return {"a": {"noul": 0.97}, "b": {"noul": 0.05}}


def test_replay_measures_jev_and_current_path_against_expected(tmp_path):
    s = write_set(tmp_path)
    out = tmp_path / "out"
    ledger = lambda system, prompt: '{"entries": [{"claim": "c", "relation": "CHALLENGES"}]}'  # noqa: E731
    jev = FakeJev()
    ra.replay(out, jev, ledger, set_dir=s)
    r = ra.replay_report(out, set_dir=s)

    assert r["status"].startswith("候選門檻"), "a replay never reads as an approved standard"
    acc = r["accuracy"]["model_route"]
    assert acc["jev"]["correct"] == 2 and acc["current_path"]["correct"] == 2 and acc["items"] == 3
    assert acc["jev_wrong"] == {"GENERAL->CODING": 1}
    assert r["agreement"]["model_route"]["agreed"] == 1 and r["agreement"]["model_route"]["decided"] == 3

    ev = r["accuracy"]["evidence"]
    assert ev["jev"]["correct"] == 1 and ev["current_path"]["correct"] == 1, "CHALLENGES maps to CONTRADICTS"
    assert ev["supports_precision"] == {"n": 2, "correct": 1, "share": 0.5, "ci95": ra.wilson(1, 2)}
    assert ev["high_conf"]["n"] == 0 and ev["high_conf"]["coverage"] == 0.0
    assert ev["jev_by_lang"]["zh-TW"]["n"] == 1

    dp = r["accuracy"]["domain_placement"]
    sim = dp["current_simulated_from_turn_shape"]
    assert dp["jev"]["correct"] == 1 and sim["correct"] == 0, "b was touched but is not relevant"
    assert "current_path" not in dp and "current_pairs" not in dp, "an authored field is never called the current path"
    assert dp["jev_pairs"]["correct"] == 2 and dp["current_pairs_simulated_from_turn_shape"]["wrong_add"] == 1
    assert "模擬" in dp["current_path_note"] and "domain_placement_vs_simulated" in r["agreement"]
    assert "domain_placement" not in r["agreement"]
    assert r["divergence_examples"]["domain_placement"][0]["current_simulated"] == ["a", "b"]
    assert r["spend"]["input_tokens"] == 600 and r["spend"]["output_tokens"] == 60
    assert r["spend"]["estimated_usd_at_r001_rate"] == round(660 * ra.USD_PER_INPUT_TOKEN, 5)
    assert "input and output" in r["spend"]["rate"]
    mix = acc["class_mix"]
    assert mix["current_path"]["general_recall"]["correct"] == 1 and mix["current_path"]["non_general_recall"]["n"] == 2
    assert mix["current_path"]["label_misses"] == 1 and mix["current_path"]["label_misses_same_provider_order"] == 0
    assert mix["jev"]["accuracy_at_50pct_general"] == 0.5 * 0 + 0.5 * 1.0, "mr-2 GENERAL is Jev's miss; CODING and design recall 1/2"
    assert r["divergence_examples"]["model_route"][0]["id"] == "mr-2"
    assert "fix this python bug" not in (out / "replay.jsonl").read_text(encoding="utf-8"), "only hashes in the run log"


def test_without_a_ledger_evidence_agreement_stays_empty_not_invented(tmp_path):
    s = write_set(tmp_path)
    out = tmp_path / "out"
    ra.replay(out, FakeJev(), None, set_dir=s)
    r = ra.replay_report(out, set_dir=s)
    assert r["agreement"]["evidence"]["decided"] == 0 and r["agreement"]["evidence"]["agreement"] is None
    assert r["accuracy"]["evidence"]["jev"]["n"] == 2, "Jev is still scored against the expected labels"
    assert r["accuracy"]["evidence"]["current_path_missing"] == 2
    assert r["accuracy"]["evidence"]["current_path"]["share"] is None


def test_a_failed_jev_call_is_a_counted_error_and_the_run_continues(tmp_path):
    s = write_set(tmp_path)
    out = tmp_path / "out"
    ra.replay(out, FakeJev(fail_on="hello"), None, set_dir=s)
    acc = ra.replay_report(out, set_dir=s)["accuracy"]["model_route"]
    assert acc["errors"] == {"TimeoutError": 1} and acc["decided"] == 2
    assert acc["error_rate"] == round(1 / 3, 3)


def test_replay_refuses_an_existing_run_instead_of_truncating_it(tmp_path):
    s = write_set(tmp_path)
    out = tmp_path / "out"
    ra.replay(out, FakeJev(), None, set_dir=s)
    before = (out / "replay.jsonl").read_text(encoding="utf-8")
    with pytest.raises(SystemExit, match="exists"):
        ra.replay(out, FakeJev(), None, set_dir=s)
    assert (out / "replay.jsonl").read_text(encoding="utf-8") == before


def test_a_failed_call_leaves_no_usage_to_count_twice(tmp_path):
    out, s = tmp_path / "out", write_set(tmp_path)
    ra.replay(out, FakeJev(fail_on="hello"), None, set_dir=s)
    rows = {r["item_id"]: r for r in map(json.loads, (out / "replay.jsonl").read_text(encoding="utf-8").splitlines())}
    assert rows["mr-2"]["usage"] is None and rows["mr-1"]["usage"]["input_tokens"] == 100
    assert ra.replay_report(out, set_dir=s)["spend"]["input_tokens"] == 500


def test_ledger_relation_uses_the_production_prompt_and_retries_once():
    from sai.runtime.research import BUDGET, LEDGER_SYSTEM, REPAIR_NOTE

    seen = []

    def flaky(system, prompt):
        seen.append((system, prompt))
        return "not json" if len(seen) == 1 else '{"entries": [{"claim": "A has 5", "relation": "CHALLENGES"}]}'

    assert ra.ledger_relation("A has 5", "A has 9", flaky) == "CHALLENGES"
    assert len(seen) == 1 + BUDGET["max_repairs"] and seen[0][0] == LEDGER_SYSTEM
    assert "<<<S1\nA has 9\nS1>>>" in seen[0][1] and "(authority=UNKNOWN)" in seen[0][1]
    assert seen[1][1] == seen[0][1] + REPAIR_NOTE
    assert ra.ledger_relation("c", "q", lambda s_, p: "not json") is None


def test_ledger_relation_applies_the_ledger_figure_downgrade():
    answer = lambda system, prompt: '{"entries": [{"claim": "c", "relation": "SUPPORTS"}]}'  # noqa: E731
    assert ra.ledger_relation("A has 5 rooms", "A has 5 rooms", answer) == "SUPPORTS"
    assert ra.ledger_relation("A has 5 rooms", "A has several rooms", answer) == "INSUFFICIENT"
    assert ra.ledger_relation("c", "q", lambda s, p: "not json") is None, "an unusable answer is no answer"


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def mark(path, marks):
    rows = read_csv(path)
    for r in rows:
        r["who_right"] = marks.get(r["id"], r["who_right"])
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, ra.LABEL_COLUMNS)
        w.writeheader()
        w.writerows(rows)


def test_labels_file_is_blind_and_computes_jev_share_from_owner_marks(tmp_path):
    s = write_set(tmp_path)
    out = tmp_path / "out"
    ra.replay(out, FakeJev(), lambda system, prompt: '{"entries": [{"claim": "c", "relation": "CHALLENGES"}]}', set_dir=s)
    path = out / "labels.csv"
    rows = read_csv(path)
    assert {r["kind"] for r in rows} == {"model_route", "evidence", "domain_placement"}
    assert all(r["who_right"] == "" for r in rows), "the script never fills the Owner's column"
    assert "expected" not in rows[0], "the review stays blind to the set's label"

    mark(path, {"mr-2": "current", "mr-3": "jev", "ev-1": "both", "ev-2": "maybe", "dp-1": "jev"})
    out_labels = ra.owner_labels(path)
    mr = out_labels["model_route"]
    assert (mr["labelled"], mr["jev_right"], mr["jev_right_share"], mr["unlabelled"]) == (2, 1, 0.5, 0)
    assert out_labels["evidence"]["invalid"] == 1 and out_labels["evidence"]["jev_right"] == 1, "both counts for Jev"


def test_rerun_keeps_owner_marks_and_backs_the_file_up(tmp_path):
    s = write_set(tmp_path)
    out = tmp_path / "out"
    ra.replay(out, FakeJev(), None, set_dir=s)
    mark(out / "labels.csv", {"mr-2": "current"})
    (out / "replay.jsonl").rename(out / "replay.first.jsonl")
    ra.replay(out, FakeJev(), None, set_dir=s)
    by_id = {r["id"]: r for r in read_csv(out / "labels.csv")}
    assert by_id["mr-2"]["who_right"] == "current"
    assert len(list(out.glob("labels.*.bak.csv"))) == 1


def test_replay_refuses_the_real_data_folder_and_a_missing_key(tmp_path, monkeypatch):
    from sai.paths import get_data_dir

    with pytest.raises(SystemExit, match="outside the real data"):
        ra._replay_main(["--replay", "--out", str(get_data_dir() / "x")])
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="nothing was sent"):
        ra._replay_main(["--replay", "--out", str(tmp_path / "out")])


def test_committed_set_has_enough_valid_items_of_each_judgment():
    sets = ra.load_set()
    for kind, items in sets.items():
        assert len(items) >= 200, kind
        assert len({i["id"] for i in items}) == len(items), kind
        assert all(i["lang"] in ("zh-TW", "en") and i["source"] == "synthetic" for i in items), kind
    assert {i["expected"] for i in sets["model_route"]} == ROUTES
    assert {i["expected"] for i in sets["evidence"]} == RELATIONS
    for i in sets["domain_placement"]:
        ids = {d["id"] for d in i["domains"]}
        assert len(ids) <= MAX_DOMAINS and i["touched"] and set(i["touched"]) | set(i["expected"]) <= ids, i["id"]


def test_chain_generate_skips_exhausted_models_and_raises_on_other_errors():
    from types import SimpleNamespace as NS

    answers = {"a": NS(status="error", error_code="QUOTA_EXHAUSTED", text=""),
               "b": NS(status="ok", error_code=None, text="fine"),
               "c": NS(status="error", error_code="AUTH_FAILED", text="")}
    make = lambda model: NS(generate=lambda prompt, **kw: answers[model])  # noqa: E731
    gen = ra.chain_generate(["a", "b"], make)
    assert gen("sys", "p") == "fine" and gen.models == {"b"}
    with pytest.raises(RuntimeError):
        ra.chain_generate(["c", "b"], make)("sys", "p")
    with pytest.raises(RuntimeError):
        ra.chain_generate(["a"], make)("sys", "p")


def test_chain_generate_retries_one_timeout_on_the_same_model():
    from types import SimpleNamespace as NS

    replies = iter([NS(status="error", error_code="TIMEOUT", text=""), NS(status="ok", error_code=None, text="ok")])
    gen = ra.chain_generate(["a"], lambda model: NS(generate=lambda prompt, **kw: next(replies)))
    assert gen("sys", "p") == "ok"
    twice = NS(generate=lambda prompt, **kw: NS(status="error", error_code="TIMEOUT", text=""))
    with pytest.raises(RuntimeError):
        ra.chain_generate(["a", "b"], lambda model: twice)("sys", "p")


def test_a_timed_out_ledger_is_recorded_and_resume_runs_only_missing_items(tmp_path):
    s = write_set(tmp_path)
    out = tmp_path / "out"

    def slow(system, prompt):
        raise ra.LedgerTimeout("qwen x: TIMEOUT")

    rows = ra.replay(out, FakeJev(), slow, set_dir=s)
    ev = [r for r in rows if r["reflex_type"] == "evidence"]
    assert ev and all(r["baseline"] is None and r["baseline_error"] == "TIMEOUT" for r in ev)
    assert all(r["decision"] for r in ev), "Jev still answers when the current path timed out"

    before = (out / "replay.jsonl").read_text(encoding="utf-8")
    jev = FakeJev()
    again = ra.replay(out, jev, slow, set_dir=s, resume=True)
    assert len(again) == len(rows) and (out / "replay.jsonl").read_text(encoding="utf-8") == before
    with pytest.raises(SystemExit):
        ra.replay(out, jev, slow, set_dir=s)

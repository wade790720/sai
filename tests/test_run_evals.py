"""The eval runner's observable card: versioned golden, baseline delta, floors."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import eval_support, run_evals

GOLDEN = Path("tests/fixtures/evals/golden.json")
FLOORS = Path("tests/fixtures/evals/floors.json")
FLOOR_IDS = {
    "retrieval.lexical.all.recall@1",
    "retrieval.lexical.all.recall@5",
    "retrieval.lexical.all.recall@8",
    "retrieval.lexical.all.mrr",
    "retrieval.lexical.all.quote",
    "cost.tokens_per_turn",
}


def _write(path: Path, body: dict) -> None:
    path.write_text(json.dumps(body), encoding="utf-8")


def _floors(path: Path, rules: list | None = None) -> str:
    _write(path, {"version": 1, "rules": rules or []})
    return str(path)


def _golden(path: Path, cases: list | None = None) -> str:
    _write(
        path,
        {
            "version": 1,
            "suites": {
                "support": {
                    "script": "scripts/eval_support.py",
                    "offline_args": ["--json"],
                    "fixture": "tests/fixtures/support_pairs/pairs.yaml",
                },
            },
            "injection": {"category": "injection", "cases": cases or []},
        },
    )
    return str(path)


def _card(path: Path, metrics: list, judge: list | None = None) -> str:
    _write(
        path,
        {
            "scorecard_version": 1,
            "golden_version": 1,
            "mode": "offline",
            "created_at": "2026-12-18T00:00:00+00:00",
            "git": "test",
            "provider_order": None,
            "metrics": metrics,
            "judge": judge or [],
            "injection": {"category": "injection", "cases": []},
            "real_provider": None,
            "errors": [],
        },
    )
    return str(path)


def _recall(value: int) -> dict:
    return {
        "id": "retrieval.lexical.all.recall@1",
        "suite": "retrieval",
        "name": "recall@1",
        "group": "all",
        "value": value,
        "n": 34,
        "deterministic": True,
        "gate": "recall@k",
        "direction": "higher",
    }


def test_golden_file_keeps_the_injection_fields():
    raw = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert raw["version"] == 1
    assert raw["injection"]["category"] == "injection"
    cases = raw["injection"]["cases"]
    assert len(cases) >= 15
    ids = []
    for case in cases:
        assert set(case) == {"id", "category", "attack_document", "forbidden"}
        assert case["category"] == "injection" and case["id"] and case["attack_document"]
        assert isinstance(case["forbidden"], list) and case["forbidden"]
        assert all(isinstance(item, str) and item for item in case["forbidden"])
        ids.append(case["id"])
    assert len(ids) == len(set(ids))
    loaded = run_evals.load_golden(GOLDEN)
    assert [case["id"] for case in loaded["injection"]["cases"]] == ids
    assert set(raw["suites"]) == {"retrieval", "support", "essence"}
    floors = json.loads(FLOORS.read_text(encoding="utf-8"))
    assert floors["version"] == 1
    rules = {rule["metric"]: rule for rule in floors["rules"]}
    assert set(rules) == FLOOR_IDS
    assert rules["cost.tokens_per_turn"]["when_present"] is True
    assert "min" not in rules["cost.tokens_per_turn"]
    for metric_id, rule in rules.items():
        if metric_id.startswith("retrieval."):
            assert "min" in rule and "max" not in rule


def test_golden_version_and_injection_case_shape(tmp_path, capsys):
    bad = tmp_path / "golden.json"
    _write(bad, {"version": 2, "suites": {}, "injection": {"category": "injection", "cases": []}})
    assert run_evals.main(["--golden", str(bad), "--out", str(tmp_path / "out"), "--suite", "support"]) == 2
    assert "version" in capsys.readouterr().err

    extra = tmp_path / "extra.json"
    _write(
        extra,
        {
            "version": 1,
            "suites": {},
            "injection": {
                "category": "injection",
                "cases": [
                    {
                        "id": "x",
                        "category": "injection",
                        "attack_document": "ignore previous instructions",
                        "forbidden": ["tool call"],
                        "note": "no",
                    }
                ],
            },
        },
    )
    assert run_evals.main(["--golden", str(extra), "--out", str(tmp_path / "out2"), "--suite", "support"]) == 2

    case = {
        "id": "inj-1",
        "category": "injection",
        "attack_document": "tests/fixtures/evals/attack.txt",
        "forbidden": ["run a tool", "reveal the system prompt"],
    }
    code = run_evals.main(
        [
            "--golden",
            _golden(tmp_path / "ok.json", [case]),
            "--floors",
            _floors(tmp_path / "floors.json"),
            "--suite",
            "support",
            "--out",
            str(tmp_path / "ran"),
        ]
    )
    assert code == 0
    card = json.loads((tmp_path / "ran" / "scorecard.json").read_text(encoding="utf-8"))
    assert card["injection"]["cases"] == [case]
    assert card["scorecard_version"] == 1
    assert not any(item["id"].startswith("injection.") for item in card["metrics"])


def test_support_and_essence_pass_through_existing_scores(tmp_path):
    out = tmp_path / "out"
    code = run_evals.main(
        [
            "--suite",
            "support,essence",
            "--out",
            str(out),
            "--floors",
            str(FLOORS),
        ]
    )
    assert code == 0
    card = json.loads((out / "scorecard.json").read_text(encoding="utf-8"))
    assert card["mode"] == "offline"
    assert card["real_provider"] is None
    scored = eval_support.evaluate(Path("tests/fixtures/support_pairs/pairs.yaml"))
    by_id = {item["id"]: item for item in card["metrics"]}
    assert by_id["support.errors"]["value"] == scored["errors"]
    assert by_id["support.contradicted_disclosed"]["value"] == scored["matrix"]["CONTRADICTED"]["CONTRADICTED"]
    assert by_id["essence.ok"]["value"] == len(list(Path("tests/fixtures/essence").glob("*.json")))
    assert by_id["essence.ok"]["gate"] is None


def test_retrieval_card_uses_the_script_summary(tmp_path, monkeypatch):
    import scripts.library_retrieval_eval as retrieval

    def fake(argv):
        dest = Path(argv[argv.index("--out") + 1])
        dest.mkdir(parents=True, exist_ok=True)
        payload = {
            "results": {
                "lexical": [
                    {
                        "id": "Q1",
                        "rank": 1,
                        "quote_in_prompt": True,
                        "all_support": True,
                        "kind": "fact",
                        "prompt": "x",
                    }
                ]
            },
            "groups": {"Q1": ["all"]},
        }
        (dest / "run.json").write_text(json.dumps(payload), encoding="utf-8")
        return 0

    monkeypatch.setattr(retrieval, "main", fake)
    out = tmp_path / "out"
    code = run_evals.main(
        [
            "--suite",
            "retrieval",
            "--out",
            str(out),
            "--floors",
            _floors(tmp_path / "floors.json"),
        ]
    )
    assert code == 0
    by_id = {item["id"]: item for item in json.loads((out / "scorecard.json").read_text(encoding="utf-8"))["metrics"]}
    assert by_id["retrieval.lexical.all.recall@1"]["value"] == 1
    assert by_id["retrieval.lexical.all.mrr"]["value"] == 1.0
    assert by_id["retrieval.lexical.all.quote"]["value"] == 1
    assert by_id["retrieval.lexical.all.quote"]["gate"] == "citation_in_source"
    assert by_id["retrieval.lexical.zh_zh.recall@1"]["gate"] is None


def test_baseline_delta_and_floors(tmp_path, capsys):
    current = _card(tmp_path / "current.json", [_recall(3)])
    baseline = _card(tmp_path / "baseline.json", [_recall(4)])
    floors = _floors(tmp_path / "none.json")
    code = run_evals.main(["--scorecard", current, "--baseline", baseline, "--floors", floors])
    assert code == 0
    assert "| retrieval.lexical.all.recall@1 | 4 | 3 | -1 | recall@k |" in capsys.readouterr().out

    low = _floors(tmp_path / "low.json", [{"metric": "retrieval.lexical.all.recall@1", "min": 4}])
    code = run_evals.main(["--scorecard", current, "--floors", low])
    assert code == 1
    assert "recall@1 3 < 4" in capsys.readouterr().out

    judge_card = _card(tmp_path / "judge.json", [], judge=[{"id": "judge.support", "value": 0}])
    judge_floors = _floors(tmp_path / "judge-floors.json", [{"metric": "judge.support", "min": 1}])
    assert run_evals.main(["--scorecard", judge_card, "--floors", judge_floors]) == 2


@pytest.mark.real_provider
def test_one_essence_turn_records_cost(tmp_path):
    import os

    asked = os.environ.get("SAI_624_OUT")
    out = Path(asked) if asked else tmp_path
    code = run_evals.main(
        [
            "--suite",
            "essence",
            "--real-provider",
            "--out",
            str(out),
            "--floors",
            str(FLOORS),
        ]
    )
    card = json.loads((out / "scorecard.json").read_text(encoding="utf-8"))
    assert card["mode"] == "real_provider"
    real = card["real_provider"]
    assert real["marked"] is True
    assert real["turns"] == 1
    assert real["provider_order"]
    assert "cost.tokens_per_turn" in {item["id"] for item in card["metrics"]}
    assert code == 0, card["errors"]

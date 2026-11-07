"""scripts/reflex_agreement.py: divergence per shadow decision type and the proposed go-live gate."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("reflex_agreement", REPO / "scripts" / "reflex_agreement.py")
ra = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ra)


def rec(kind, decision, baseline, *, conf=0.95, day=1, latency=400.0, error=None):
    return {"reflex_type": kind, "timestamp": f"2026-11-{day:02d}T08:00:00+00:00", "model": "jev-1.14.0",
            "decision": decision, "confidence": conf, "baseline": baseline,
            "agreed": None if decision is None else decision == baseline, "latency_ms": latency,
            "accepted": False, "error": error}


def write(tmp_path: Path, rows) -> Path:
    p = tmp_path / "shadow.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows) + "not json\n", encoding="utf-8")
    return p


def test_counts_disagreements_errors_and_promotions(tmp_path):
    rows = [
        rec("model_route", "GENERAL", "GENERAL", day=1),
        rec("model_route", "CODING", "GENERAL", conf=0.6, day=2, latency=900.0),
        rec("model_route", None, "GENERAL", error="TimeoutError"),
        rec("evidence", "SUPPORTS", "INSUFFICIENT"),
        rec("evidence", "INSUFFICIENT", "SUPPORTS"),
        rec("domain_placement", ["d1"], ["d1"], conf={"d1": 0.97, "d2": 0.02}),
    ]
    out = ra.report(write(tmp_path, rows))
    assert out["read_stats"]["skipped_lines"] == 1, "a malformed line is skipped, not fatal"
    mr = out["by_type"]["model_route"]
    assert (mr["records"], mr["decided"], mr["agreed"], mr["agreement"]) == (3, 2, 1, 0.5)
    assert mr["errors"] == {"TimeoutError": 1}
    assert mr["disagreements"] == {"GENERAL->CODING": 1}
    assert mr["high_conf"] == {"n": 1, "coverage": 0.5, "agreement": 1.0}
    assert mr["days"] == 2 and mr["latency_ms"]["p95"] == 900.0
    ev = out["by_type"]["evidence"]
    assert ev["jev_promotes_to_supports"] == 1, "only the SUPPORTS-adding disagreement counts"
    dp = out["by_type"]["domain_placement"]
    assert dp["pairs"]["pairs"] == 2 and dp["pairs"]["pair_agreement"] == 1.0
    assert set(out["go_live"]) == {"model_route", "evidence"}


def test_gate_met_on_a_healthy_log_and_names_each_failure_on_a_thin_one(tmp_path):
    healthy = [rec("model_route", "GENERAL", "GENERAL", day=1 + i % 7) for i in range(200)]
    healthy += [rec("evidence", "SUPPORTS", "SUPPORTS", day=1 + i % 7) for i in range(170)]
    healthy += [rec("evidence", "CONTRADICTS", "INSUFFICIENT", day=1 + i % 7) for i in range(30)]
    gate = ra.report(write(tmp_path, healthy))["go_live"]
    assert gate["model_route"] == {"met": True, "failed": {},
                                   "not_checked_here": "Owner-labelled review of disagreements"}
    assert gate["evidence"]["met"] is True

    thin = [rec("model_route", "GENERAL", "GENERAL", day=5 + i % 2) for i in range(3)]
    thin += [rec("evidence", "SUPPORTS", "CONTRADICTS", conf=0.5, latency=2000.0, day=1 + i % 7)
             for i in range(200)]
    thin += [rec("evidence", None, "SUPPORTS", error="HTTPStatusError") for _ in range(10)]
    gate = ra.report(write(tmp_path, thin))["go_live"]
    assert gate["model_route"]["failed"] == {"min_decided": 3, "min_days": 2}
    assert set(gate["evidence"]["failed"]) == {"max_error_rate", "max_p95_latency_ms",
                                               "min_high_conf_coverage", "min_agreement"}


def test_missing_log_reports_zero_and_fails_the_gate(tmp_path):
    out = ra.report(tmp_path / "absent.jsonl")
    assert out["rows"] == 0
    assert not out["go_live"]["model_route"]["met"] and not out["go_live"]["evidence"]["met"]


def test_wilson_interval_is_wide_on_tiny_samples():
    assert ra.wilson(3, 3) == [0.438, 1.0]
    lo, hi = ra.wilson(180, 200)
    assert hi - lo < 0.09

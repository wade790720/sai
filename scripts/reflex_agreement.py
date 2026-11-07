#!/usr/bin/env python
"""Measure Jev-vs-baseline divergence in a Reflex shadow log and check the proposed go-live gate.

Usage: python scripts/reflex_agreement.py [shadow.jsonl]   (default: data/reflex/shadow.jsonl)

Read-only. Agreement with the baseline is not accuracy: the model_route baseline (classify_capability)
was 25% accurate in R-001, so a high agreement there would mean Jev adds little, not that it is right.
The gate only checks what the log can show; the reviewed-disagreement condition needs a labelled set.
"""

from __future__ import annotations

import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from sai.jsonl_store import read_jsonl_safe
from sai.runtime.reflex import YES_MIN, default_path, placement_agreement

TYPES = ("model_route", "evidence", "domain_placement")

# Proposed go-live conditions (docs/reports/2026-11-08-sai-314-reflex-divergence.md). Not approved yet.
GATE = {
    "min_decided": 200,  # Wilson 95% half-width <= ~4 points at 90% agreement
    "min_days": 7,  # distinct UTC days with a decision, so one session cannot fill the sample
    "max_error_rate": 0.02,
    "max_p95_latency_ms": 750,  # R-001 target; a formal route decision would sit in the turn
    "min_high_conf_coverage": 0.70,  # R-001 measured 77-82% at confidence >= 0.90
}
# Only evidence has a baseline good enough for agreement to flag a broken side.
MIN_AGREEMENT = {"evidence": 0.80}
GATED = ("model_route", "evidence")  # domain_placement is outside the formal-mode scope


def wilson(k: int, n: int, z: float = 1.96) -> list[float] | None:
    if not n:
        return None
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)]


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, math.ceil(q * len(s)) - 1)]


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for kind in TYPES:
        recs = [r for r in rows if r.get("reflex_type") == kind]
        decided = [r for r in recs if r.get("decision") is not None]
        agreed = sum(1 for r in decided if r.get("agreed"))
        s: dict[str, Any] = {
            "records": len(recs),
            "decided": len(decided),
            "errors": dict(Counter(r.get("error") or "no_decision" for r in recs if r.get("decision") is None)),
            "agreed": agreed,
            "agreement": round(agreed / len(decided), 3) if decided else None,
            "agreement_ci95": wilson(agreed, len(decided)),
            "days": len({str(r.get("timestamp", ""))[:10] for r in decided}),
            "models": sorted({str(r.get("model")) for r in recs}),
            "latency_ms": {"p50": _pct([r["latency_ms"] for r in decided], 0.5),
                           "p95": _pct([r["latency_ms"] for r in decided], 0.95)},
        }
        if kind == "domain_placement":
            s["pairs"] = placement_agreement(recs)
        else:
            high = [r for r in decided if float(r.get("confidence") or 0) >= YES_MIN]
            s["high_conf"] = {"n": len(high),
                              "coverage": round(len(high) / len(decided), 3) if decided else None,
                              "agreement": round(sum(1 for r in high if r.get("agreed")) / len(high), 3)
                              if high else None}
            # baseline -> Jev, the shape of each disagreement
            s["disagreements"] = dict(Counter(f"{r['baseline']}->{r['decision']}"
                                              for r in decided if not r.get("agreed")))
        if kind == "evidence":
            # Jev saying SUPPORTS where the ledger did not would add a citation; the reverse only removes one.
            s["jev_promotes_to_supports"] = sum(1 for r in decided if not r.get("agreed")
                                                and r["decision"] == "SUPPORTS")
        out[kind] = s
    return out


def gate(summary: dict[str, Any]) -> dict[str, Any]:
    result = {}
    for kind in GATED:
        s = summary[kind]
        n = s["decided"]
        err_rate = (s["records"] - n) / s["records"] if s["records"] else None
        checks = {
            "min_decided": (n >= GATE["min_decided"], n),
            "min_days": (s["days"] >= GATE["min_days"], s["days"]),
            "max_error_rate": (err_rate is not None and err_rate <= GATE["max_error_rate"],
                               None if err_rate is None else round(err_rate, 3)),
            "max_p95_latency_ms": (s["latency_ms"]["p95"] is not None
                                   and s["latency_ms"]["p95"] <= GATE["max_p95_latency_ms"],
                                   s["latency_ms"]["p95"]),
            "min_high_conf_coverage": (s["high_conf"]["coverage"] is not None
                                       and s["high_conf"]["coverage"] >= GATE["min_high_conf_coverage"],
                                       s["high_conf"]["coverage"]),
        }
        if kind in MIN_AGREEMENT:
            checks["min_agreement"] = (s["agreement"] is not None and s["agreement"] >= MIN_AGREEMENT[kind],
                                       s["agreement"])
        result[kind] = {"met": all(ok for ok, _ in checks.values()),
                        "failed": {name: value for name, (ok, value) in checks.items() if not ok},
                        "not_checked_here": "Owner-labelled review of disagreements"}
    return result


def report(path: Path) -> dict[str, Any]:
    rows, stats = read_jsonl_safe(path)
    summary = summarize(rows)
    return {"source": str(path), "rows": len(rows), "read_stats": stats, "by_type": summary,
            "gate": GATE, "go_live": gate(summary)}


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--divergence"]
    path = Path(args[0]) if args else default_path()
    if "--divergence" in sys.argv[1:]:
        print(json.dumps(report(path), indent=2, ensure_ascii=False, default=str))
    else:
        rows, _stats = read_jsonl_safe(path)
        print(json.dumps(placement_agreement(rows), indent=2))

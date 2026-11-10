#!/usr/bin/env python
"""Measure Jev-vs-baseline divergence in a Reflex shadow log and check the proposed go-live gate.

Usage: python scripts/reflex_agreement.py [shadow.jsonl]   (default: data/reflex/shadow.jsonl)

Read-only. Agreement with the baseline is not accuracy: the model_route baseline (classify_capability)
was 25% accurate in R-001, so a high agreement there would mean Jev adds little, not that it is right.
The gate only checks what the log can show; the reviewed-disagreement condition needs a labelled set.

Replay (manual, paid, never in CI): sends only tests/fixtures/reflex_replay text to TypeSafe.

  python scripts/reflex_agreement.py --replay --out DIR [--limit N]   writes replay.jsonl, labels.csv; prints the report
  python scripts/reflex_agreement.py --replay-report DIR              recomputes the report; no model calls

The evidence baseline is a model (the ledger prompt on Qwen). Without a DashScope key the replay still
measures Jev against the expected labels and leaves evidence agreement empty rather than inventing it.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import shutil
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Optional

from sai.jsonl_store import read_jsonl_safe
from sai.runtime.reflex import (YES_MIN, DecisionProvider, JevProvider, ReflexShadow, default_path,
                                placement_agreement)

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


SET_DIR = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "reflex_replay"
WHO_RIGHT = ("jev", "current", "both", "neither")
LABEL_COLUMNS = ("kind", "id", "input", "current_path", "jev", "jev_confidence", "who_right", "note")
# R-001 paid US$0.0048 for 115k input tokens and published no output rate, so output tokens are priced
# at the input rate too. An estimate: TypeSafe's invoice is the real figure.
USD_PER_INPUT_TOKEN = 0.0048 / 115_000
USD_PER_TOKEN_NOTE = "US$0.0048 / 115k input tokens (R-001), applied to input and output tokens alike"
DOMAIN_SIMULATED = "模擬（由 turn_shape 決定）：現行路徑的答案是題目作者寫的 touched 欄位，沒有執行現行的放置程式，不是量測值"
EVIDENCE_BASELINE = {
    "baseline": "approximate",
    "same_as_production": "LEDGER_SYSTEM, the ledger prompt and <<<S1 wrapper (research.ledger_prompt), the repair retry, "
                          "the qwen GENERAL chain from config/models.yaml, moving on when a model's free quota is exhausted, max_tokens 1800, the figure downgrade",
    "differs": "called on the qwen provider directly (no router, no fallback chain, no deadline or call budget); "
               "one claim and one source with an empty title and UNKNOWN authority; the quote is the whole source, "
               "so the quote-found check is not exercised",
}
GENERAL_SHARES = (0.5, 0.7)
EXAMPLES_PER_TYPE = 12


def load_set(set_dir: Path = SET_DIR) -> dict[str, list[dict[str, Any]]]:
    return {kind: [json.loads(line) for line in (set_dir / f"{kind}.jsonl").read_text(encoding="utf-8").splitlines()
                   if line.strip()] for kind in TYPES}


def ledger_relation(claim: str, quote: str, generate: Callable[[str, str], str]) -> Optional[str]:
    """What the research ledger would record for one claim and quote (EVIDENCE_BASELINE says what differs)."""
    from sai.cognition.grounding import SourceMaterial
    from sai.runtime.research import (BUDGET, LEDGER_SYSTEM, REPAIR_NOTE, _RELATIONS, _detail_in_quote,
                                      ledger_prompt, parse_json)

    prompt = ledger_prompt({"research_question": "Is this claim true?", "claims_to_examine": [claim]},
                           [SourceMaterial(id="S1", ref="S1", title="", authority="UNKNOWN", kind="web", text=quote)])
    data = None
    for _ in range(1 + BUDGET["max_repairs"]):
        data = parse_json(generate(LEDGER_SYSTEM, prompt))
        if data is not None:
            break
        prompt += REPAIR_NOTE
    entries = [e for e in (data or {}).get("entries") or [] if isinstance(e, dict) and str(e.get("claim") or "").strip()]
    said = str(entries[0].get("relation") or "").strip().upper() if entries else ""
    said = "CONTEXT_ONLY" if said == "CONTEXT" else said
    if said not in _RELATIONS:
        return None
    return "INSUFFICIENT" if said == "SUPPORTS" and not _detail_in_quote(claim, quote) else said


def _qwen_generate() -> Optional[Callable[[str, str], str]]:
    from sai.models.providers.openai_compatible import OpenAICompatibleProvider
    from sai.models.secrets import get_api_keys
    from sai.paths import load_models_config

    keys = get_api_keys("DASHSCOPE_API_KEY") or get_api_keys("QWEN_API_KEY")
    if not keys:
        return None
    from sai.models.provider_settings import ProviderSettingsStore, default_path

    qwen = load_models_config()["providers"]["qwen"]
    # Same order as ModelRouter.model_chain: the model picked in Settings (else env, else config) leads GENERAL.
    # The store only reads here; it writes only on a setter.
    head = (ProviderSettingsStore(default_path()).get("qwen").get("model") or os.environ.get("QWEN_MODEL")
            or qwen["model"])
    chain = [head] + [m for m in qwen["model_chain"]["GENERAL"] if m != head]
    return chain_generate(chain, lambda model: OpenAICompatibleProvider(
        "qwen", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", model, api_keys=keys,
        timeout=180.0))  # a thinking model takes ~25 s and sometimes > 60 s; 180 s is the chat deadline


class LedgerTimeout(RuntimeError):
    """The current path gave no answer in time: a real outcome of that item, recorded, not a crash."""


TIMED_OUT = "TIMEOUT"


def chain_generate(chain: list[str], make: Callable[[str], Any]) -> Callable[[str, str], str]:
    """Walk the GENERAL chain like production does when a model's free quota runs out.

    Any other failure raises: a swallowed error once turned 210 evidence answers into silent blanks."""
    from sai.models.provider_chain import CHAIN_SWITCH

    state = {"i": 0, "provider": make(chain[0])}

    def generate(system: str, prompt: str) -> str:
        timeouts = 0
        while True:
            response = state["provider"].generate(prompt, system=system, max_tokens=1800)
            if response.status == "ok":
                generate.models.add(chain[state["i"]])
                return response.text or ""
            code = getattr(response.error_code, "value", response.error_code)
            if code == "TIMEOUT":
                if timeouts < 1:
                    timeouts += 1
                    continue
                raise LedgerTimeout(f"qwen {chain[state['i']]}: {code}")
            if code not in CHAIN_SWITCH or state["i"] + 1 >= len(chain):
                raise RuntimeError(f"qwen {chain[state['i']]}: {code}")
            state["i"] += 1
            state["provider"] = make(chain[state["i"]])

    generate.models = set()  # which chain models answered, for the report
    return generate


def _input_text(kind: str, item: dict[str, Any]) -> str:
    if kind == "model_route":
        return item["text"]
    if kind == "evidence":
        return f"主張：{item['claim']}\n引文：{item['evidence']}"
    groups = "、".join(f"{d['id']}（{d['label']}）" for d in item["domains"])
    return f"{item['title']}\n{item['summary']}\n可選分類：{groups}"


class _AllSwitchesOn:
    """The Settings switches gate real turns. This run is explicit, and sends only the evaluation set."""

    @staticmethod
    def get_reflex() -> dict[str, bool]:
        return {"jev_shadow": True, "jev_domain_shadow": True}


def replay(out_dir: Path, provider: DecisionProvider, ledger: Optional[Callable[[str, str], str]],
           set_dir: Path = SET_DIR, limit: Optional[int] = None, resume: bool = False) -> list[dict[str, Any]]:
    """Each item once through the current path and once through the production shadow request.

    resume=True keeps the rows already in replay.jsonl and runs only the missing items (a full run takes ~90 min)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "replay.jsonl"
    if path.exists() and not resume:
        raise SystemExit(f"{path} exists: move it away first, or pass --resume (labels.csv marks carry over)")
    rows: list[dict[str, Any]] = ([json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
                                   if line.strip()] if path.exists() else [])
    done = {(r["reflex_type"], r["item_id"]) for r in rows}
    shadow = ReflexShadow(settings=_AllSwitchesOn(), provider=provider, configured=lambda: True)
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        for kind, items in load_set(set_dir).items():
            for item in items[:limit]:
                if (kind, item["id"]) in done:
                    continue
                baseline = _replay_one(shadow, kind, item, ledger)
                shadow.flush()
                rec = dict(shadow.records[-1])
                if kind == "evidence" and baseline in (None, TIMED_OUT):
                    rec.update(baseline=None, agreed=None)
                    if baseline == TIMED_OUT:
                        rec["baseline_error"] = TIMED_OUT
                row = {**rec, "item_id": item["id"], "lang": item["lang"],
                       "expected": sorted(item["expected"]) if kind == "domain_placement" else item["expected"],
                       "shape": item.get("shape") or item.get("turn_shape"),
                       "usage": getattr(provider, "last_usage", None)}
                rows.append(row)
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                stream.flush()
    write_labels(out_dir, rows, set_dir)
    return rows


def _replay_one(shadow: ReflexShadow, kind: str, item: dict[str, Any],
                ledger: Optional[Callable[[str, str], str]]) -> Any:
    from sai.runtime.classify import classify_capability

    if kind == "model_route":
        baseline = classify_capability(item["text"])
        shadow.model_route(item["text"], baseline)
    elif kind == "evidence":
        try:
            baseline = ledger_relation(item["claim"], item["evidence"], ledger) if ledger else None
        except LedgerTimeout:
            baseline = TIMED_OUT
        # Jev still answers; the caller clears the baseline when there is none.
        shadow.evidence(item["claim"], item["evidence"], "INSUFFICIENT" if baseline in (None, TIMED_OUT) else baseline)
    else:
        baseline = sorted(item["touched"])  # the current path places a Concept in every Domain its turn touched
        shadow.domain_placement(item["title"], item["summary"],
                                [SimpleNamespace(display_name=d["label"], **d) for d in item["domains"]], baseline)
    return baseline


def _read_label_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _label_key(row: dict[str, str]) -> tuple[str, str, str, str]:
    return row["kind"], row["id"], row["current_path"], row["jev"]


def _plain(value: Any) -> str:
    return "；".join(value) if isinstance(value, list) else str(value)


def write_labels(out_dir: Path, rows: list[dict[str, Any]], set_dir: Path = SET_DIR) -> Path:
    """One row per divergence for the Owner, without the expected label so the review stays blind.

    Hashed order: a partly filled file is still a fair sample. Marks carry over only while the
    divergence is unchanged, and any file holding marks is copied aside before it is rewritten."""
    path = out_dir / "labels.csv"
    old = _read_label_rows(path)
    if any(r.get("who_right", "").strip() for r in old):
        shutil.copy2(path, out_dir / f"labels.{datetime.now(timezone.utc):%Y%m%dT%H%M%S}.bak.csv")
    marks = {_label_key(r): (r.get("who_right", ""), r.get("note", "")) for r in old}
    items = {(k, i["id"]): i for k, lst in load_set(set_dir).items() for i in lst}
    new = []
    for r in sorted((r for r in rows if r.get("agreed") is False),
                    key=lambda r: hashlib.sha256(r["item_id"].encode()).hexdigest()):
        row = {"kind": r["reflex_type"], "id": r["item_id"], "input": _input_text(r["reflex_type"],
                                                                                 items[(r["reflex_type"], r["item_id"])]),
               "current_path": _plain(r["baseline"]), "jev": _plain(r["decision"]),
               "jev_confidence": "" if r["reflex_type"] == "domain_placement" else r["confidence"]}
        row["who_right"], row["note"] = marks.get(_label_key(row), ("", ""))
        new.append(row)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as stream:  # BOM: Excel otherwise garbles Chinese
        writer = csv.DictWriter(stream, LABEL_COLUMNS)
        writer.writeheader()
        writer.writerows(new)
    os.replace(tmp, path)
    return path


def owner_labels(path: Path) -> dict[str, Any]:
    """Jev's correct share among divergences the Owner marked. `both` counts for Jev; `neither` against."""
    out: dict[str, Any] = {}
    rows = _read_label_rows(path)
    for kind in TYPES:
        recs = [r for r in rows if r["kind"] == kind]
        marks = [r.get("who_right", "").strip().lower() for r in recs]
        valid = [m for m in marks if m in WHO_RIGHT]
        right = sum(m in ("jev", "both") for m in valid)
        out[kind] = {"divergences": len(recs), "labelled": len(valid), "unlabelled": marks.count(""),
                     "invalid": len(marks) - len(valid) - marks.count(""), "marks": dict(Counter(valid)),
                     "jev_right": right, "jev_right_share": round(right / len(valid), 3) if valid else None,
                     "jev_right_ci95": wilson(right, len(valid))}
    return out


def _share(k: int, n: int) -> dict[str, Any]:
    return {"n": n, "correct": k, "share": round(k / n, 3) if n else None, "ci95": wilson(k, n)}


def _choice_accuracy(decided: list[dict[str, Any]]) -> dict[str, Any]:
    high = [r for r in decided if float(r.get("confidence") or 0) >= YES_MIN]
    s: dict[str, Any] = {
        "high_conf": {**_share(sum(r["decision"] == r["expected"] for r in high), len(high)),
                      "coverage": round(len(high) / len(decided), 3) if decided else None},
        "jev_wrong": dict(Counter(f"{r['expected']}->{r['decision']}" for r in decided
                                  if r["decision"] != r["expected"])),
    }
    said_supports = [r for r in decided if r["decision"] == "SUPPORTS"]
    if said_supports:
        s["supports_precision"] = _share(sum(r["expected"] == "SUPPORTS" for r in said_supports), len(said_supports))
    return s


def _placement_accuracy(decided: list[dict[str, Any]], with_base: list[dict[str, Any]]) -> dict[str, Any]:
    def pairs(recs: list[dict[str, Any]], placed: Callable[[dict[str, Any], str], bool]) -> dict[str, Any]:
        n = wrong_add = wrong_miss = 0
        for r in recs:
            for d in r["confidence"]:
                hit = placed(r, d)
                n += 1
                wrong_add += hit and d not in r["expected"]
                wrong_miss += not hit and d in r["expected"]
        return {**_share(n - wrong_add - wrong_miss, n), "wrong_add": wrong_add, "wrong_miss": wrong_miss}

    return {"jev_pairs": pairs(decided, lambda r, d: r["confidence"][d] >= YES_MIN),
            "current_pairs": pairs([r for r in with_base if r.get("confidence")], lambda r, d: d in r["baseline"])}


def _class_mix(decided: list[dict[str, Any]]) -> dict[str, Any]:
    """model_route accuracy by class. The set is 20% GENERAL; the current path answers GENERAL for almost
    everything, so its overall share moves with the mix. Reweighting changes the share, never a recall."""
    from sai.models.routing import CAPABILITY_ROUTES

    out: dict[str, Any] = {}
    for name, pick in (("jev", lambda r: r["decision"]), ("current_path", lambda r: r["baseline"])):
        recs = [r for r in decided if pick(r) is not None]
        general = [r for r in recs if r["expected"] == "GENERAL"]
        other = [r for r in recs if r["expected"] != "GENERAL"]
        g, o = (_share(sum(pick(r) == r["expected"] for r in part), len(part)) for part in (general, other))
        misses = [r for r in recs if pick(r) != r["expected"]]
        out[name] = {
            "general_share_in_set": round(len(general) / len(recs), 3) if recs else None,
            "general_recall": g, "non_general_recall": o,
            **{f"accuracy_at_{round(w * 100)}pct_general": round(w * g["share"] + (1 - w) * o["share"], 3)
               for w in GENERAL_SHARES if g["share"] is not None and o["share"] is not None},
            "label_misses": len(misses),
            # REASONING and GENERAL share one provider order: such a miss changes no provider choice.
            "label_misses_same_provider_order": sum(
                pick(r) in CAPABILITY_ROUTES and r["expected"] in CAPABILITY_ROUTES
                and CAPABILITY_ROUTES[pick(r)] == CAPABILITY_ROUTES[r["expected"]] for r in misses)}
    return out


def accuracy(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Against the set's expected labels. Item accuracy for placement means the exact set of Domains."""
    out: dict[str, Any] = {}
    for kind in TYPES:
        recs = [r for r in rows if r.get("reflex_type") == kind]
        decided = [r for r in recs if r.get("decision") is not None]
        with_base = [r for r in recs if r.get("baseline") is not None]
        latency = [r["latency_ms"] for r in decided]
        s: dict[str, Any] = {
            "items": len(recs), "decided": len(decided),
            "errors": dict(Counter(r.get("error") or "no_decision" for r in recs if r.get("decision") is None)),
            "error_rate": round((len(recs) - len(decided)) / len(recs), 3) if recs else None,
            "current_path_missing": len(recs) - len(with_base),
            "jev": _share(sum(r["decision"] == r["expected"] for r in decided), len(decided)),
            "current_path": _share(sum(r["baseline"] == r["expected"] for r in with_base), len(with_base)),
            "latency_ms": {name: _pct(latency, q) for name, q in
                           (("p50", 0.5), ("p90", 0.9), ("p95", 0.95), ("p99", 0.99), ("max", 1.0))},
            "jev_by_lang": {lang: _share(sum(r["decision"] == r["expected"] for r in decided if r["lang"] == lang),
                                         sum(r["lang"] == lang for r in decided))
                            for lang in sorted({r["lang"] for r in decided})},
        }
        s.update(_placement_accuracy(decided, with_base) if kind == "domain_placement" else _choice_accuracy(decided))
        if kind == "model_route":
            s["class_mix"] = _class_mix(decided)
        if kind == "domain_placement":
            # No current-path code ran: the baseline is the item's own touched field, so it is not a measurement.
            s["current_simulated_from_turn_shape"] = s.pop("current_path")
            s["current_pairs_simulated_from_turn_shape"] = s.pop("current_pairs")
            s["current_path_note"] = DOMAIN_SIMULATED
        out[kind] = s
    return out


def replay_report(out_dir: Path, set_dir: Path = SET_DIR) -> dict[str, Any]:
    rows, stats = read_jsonl_safe(out_dir / "replay.jsonl")
    items = {(k, i["id"]): i for k, lst in load_set(set_dir).items() for i in lst}
    usage = [r.get("usage") or {} for r in rows]
    tin, tout = sum(u.get("input_tokens", 0) for u in usage), sum(u.get("output_tokens", 0) for u in usage)
    agreement = summarize([r for r in rows if r.get("baseline") is not None])
    # Agreement with an authored field is not agreement with a path.
    agreement["domain_placement_vs_simulated"] = agreement.pop("domain_placement")
    examples = {kind: [{"id": r["item_id"], "input": _input_text(kind, items[(kind, r["item_id"])]),
                        ("current_simulated" if kind == "domain_placement" else "current_path"): r["baseline"],
                        "jev": r["decision"], "expected": r["expected"]}
                       for r in rows if r.get("reflex_type") == kind and r.get("agreed") is False][:EXAMPLES_PER_TYPE]
                for kind in TYPES}
    return {"status": "候選門檻的量測，不是已批准的放行標準",
            "rows": len(rows), "read_stats": stats, "models": sorted({str(r.get("model")) for r in rows}),
            # Rows with no current-path answer are left out: agreement on them would be invented.
            "agreement": agreement, "evidence_baseline": EVIDENCE_BASELINE,
            "accuracy": accuracy(rows), "divergence_examples": examples,
            "owner_labels": owner_labels(out_dir / "labels.csv"),
            "spend": {"calls": len(rows), "input_tokens": tin, "output_tokens": tout,
                      "rate": USD_PER_TOKEN_NOTE,
                      "estimated_usd_at_r001_rate": round((tin + tout) * USD_PER_INPUT_TOKEN, 5)}}


def _replay_main(argv: list[str]) -> None:
    from sai.models.secrets import load_dotenv_once
    from sai.paths import get_data_dir

    parser = argparse.ArgumentParser(description="Replay the labeled set through the current path and Jev.")
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--replay-report", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    if args.replay:
        if args.out is None:
            parser.error("--replay needs --out DIR")
        if args.out.resolve().is_relative_to(get_data_dir().resolve()):
            raise SystemExit("--out must be outside the real data folder")
        load_dotenv_once()
        if not JevProvider.configured():
            raise SystemExit("TYPESAFE_API_KEY is not set: nothing was sent")
        ledger = _qwen_generate()
        if ledger is None:
            print("No DashScope key: evidence gets no current-path answer, so no evidence agreement.", file=sys.stderr)
        else:
            print("evidence current-path baseline: approximate; " + EVIDENCE_BASELINE["differs"], file=sys.stderr)
        replay(args.out, JevProvider(), ledger, limit=args.limit, resume=args.resume)
        if ledger is not None:
            print(f"evidence current path answered by: {sorted(ledger.models)}", file=sys.stderr)
    sys.stdout.reconfigure(encoding="utf-8")  # the report holds Chinese; a Windows redirect defaults to cp950
    print(json.dumps(replay_report(args.out if args.replay else args.replay_report), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    if {"--replay", "--replay-report"} & set(sys.argv[1:]):
        _replay_main(sys.argv[1:])
        raise SystemExit(0)
    args = [a for a in sys.argv[1:] if a != "--divergence"]
    path = Path(args[0]) if args else default_path()
    if "--divergence" in sys.argv[1:]:
        print(json.dumps(report(path), indent=2, ensure_ascii=False, default=str))
    else:
        rows, _stats = read_jsonl_safe(path)
        print(json.dumps(placement_agreement(rows), indent=2))

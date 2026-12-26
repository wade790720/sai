#!/usr/bin/env python3
"""What do turns cost? Summarise the model call log (<data>/usage/calls.jsonl).

  python scripts/turn_cost.py                  # every logged call
  python scripts/turn_cost.py --since 2026-11-02
  python scripts/turn_cost.py --run RUN_ID     # one turn, stage by stage
  python scripts/turn_cost.py --turn TURN_ID   # one chat turn as a tree: every stage and model call
  python scripts/turn_cost.py --file PATH      # another log (e.g. from a backup)

Reads only. Prints per-turn averages, a stage table, a provider table and the
facts behind the prompt-caching decision (cached input tokens per provider).
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sai.models.call_log import default_path, summarize


def load(path: Path, kinds: tuple[str, ...] = ("model_call/",)) -> list[dict]:
    rows: list[dict] = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("schema", "").startswith(kinds):
            rows.append(row)
    return rows


def _fmt(n: float) -> str:
    return f"{n:,.0f}" if abs(n) >= 10 else f"{n:,.1f}"


def report(rows: list[dict], out=print) -> dict:
    real = [r for r in rows if not r.get("mock")]
    runs = defaultdict(list)
    for r in real:
        if r.get("run_id"):
            runs[r["run_id"]].append(r)
    total = summarize(real)
    out(f"Calls: {total['calls']} real ({total['failed']} failed), {len(rows) - len(real)} mock left out; "
        f"{len(runs)} runs with a run id")
    result: dict = {"total": total, "runs": len(runs)}
    if runs:
        per = [summarize(v) for v in runs.values()]
        avg = {k: sum(p[k] for p in per) / len(per) for k in ("calls", "tokens", "latency_ms", "failed")}
        result["per_run"] = avg
        out(f"Per run (average): {_fmt(avg['calls'])} calls, {_fmt(avg['tokens'])} tokens, "
            f"{_fmt(avg['latency_ms'] / 1000)} s of model time, {_fmt(avg['failed'])} failed attempts")
    out("")
    out(f"{'stage':28s} {'calls':>6s} {'failed':>6s} {'tokens':>10s} {'share':>6s} {'avg ms':>8s}")
    for stage, b in sorted(total["by_stage"].items(), key=lambda kv: -kv[1]["tokens"]):
        share = b["tokens"] / total["tokens"] * 100 if total["tokens"] else 0
        avg_ms = b["latency_ms"] / b["calls"] if b["calls"] else 0
        out(f"{stage:28s} {b['calls']:>6d} {b['failed']:>6d} {b['tokens']:>10,d} {share:>5.0f}% {avg_ms:>8,.0f}")
    out("")
    providers: dict[str, list[dict]] = defaultdict(list)
    for r in real:
        providers[str(r.get("provider"))].append(r)
    caching = {}
    out(f"{'provider':24s} {'calls':>6s} {'failed':>6s} {'input':>10s} {'cached':>10s} {'cached %':>8s}")
    for name, items in sorted(providers.items()):
        b = summarize(items)
        pct = b["cached_tokens"] / b["input_tokens"] * 100 if b["input_tokens"] else 0
        caching[name] = {"input_tokens": b["input_tokens"], "cached_tokens": b["cached_tokens"], "cached_pct": pct}
        out(f"{name:24s} {b['calls']:>6d} {b['failed']:>6d} {b['input_tokens']:>10,d} {b['cached_tokens']:>10,d} {pct:>7.0f}%")
    result["caching"] = caching
    out("")
    out("Prompt caching: a provider with cached % above 0 already caches repeated prompt prefixes; one at 0%")
    out("either does not support it or never saw the same prefix twice. Caching pays when the answer stage")
    out("sends a large, stable prefix on every turn; compare its input tokens per call with the cached share.")
    errors: dict[tuple[str | None, str | None], int] = defaultdict(int)
    for r in real:
        if not r.get("ok"):
            errors[(r.get("provider"), r.get("error_code"))] += 1
    if errors:
        out("")
        out("Failed attempts by provider and code:")
        for (prov, code), n in sorted(errors.items(), key=lambda kv: -kv[1]):
            out(f"  {prov} {code}: {n}")
    result["errors"] = {f"{p}:{c}": n for (p, c), n in errors.items()}
    return result


def _started(row: dict) -> float:
    return datetime.fromisoformat(row["at"]).timestamp() - float(row.get("latency_ms") or 0) / 1000


def tree(rows: list[dict], out=print) -> None:
    """One turn's rows, each under its parent, in the order they started. A row whose parent is missing is a root."""
    known = {r["span_id"] for r in rows}
    under = defaultdict(list)
    for r in sorted(rows, key=_started):
        under[r["parent_id"] if r["parent_id"] in known else None].append(r)

    def show(parent: str | None, depth: int) -> None:
        for r in under[parent]:
            call = "provider" in r
            name = f"{r['stage']} {r['provider']}:{r['model']}" if call else r["stage"]
            how = r.get("outcome") or ("ok" if r["ok"] else "failed")
            tokens = summarize([r])["tokens"] if call else r["total_tokens"]
            code = f" {r['error_code']}" if r["error_code"] else ""
            out(f"{'  ' * depth + name:52s} {float(r['latency_ms'] or 0):>10,.1f} ms {tokens:>8,d} tokens  {how}{code}")
            show(r["span_id"], depth + 1)

    show(None, 0)


def main(argv=None) -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--file", type=Path)
    parser.add_argument("--since", help="ISO date or time; rows at or after it")
    parser.add_argument("--run", help="one run id")
    parser.add_argument("--turn", help="one turn id (or the run id of a turn), shown as a tree")
    args = parser.parse_args(argv)
    path = args.file or default_path()
    if args.turn:
        both = load(path, ("model_call/", "turn_span/"))
        rows = [r for r in both if r.get("turn_id") and args.turn in (r["turn_id"], r["run_id"])]
        if not rows:
            print(f"no turn {args.turn} in {path}")
        tree(rows)
        return 0
    rows = load(path)
    if args.since:
        rows = [r for r in rows if str(r.get("at", "")) >= args.since]
    if args.run:
        rows = [r for r in rows if r.get("run_id") == args.run]
    if not rows:
        print(f"no model calls logged in {path}" + (" for that filter" if (args.since or args.run) else ""))
        return 0
    report(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

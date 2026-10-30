"""LIB-IDEAL-004: score the local support checks against the hand-labelled pairs. No model, no network.

    python scripts/eval_support.py [--fixture tests/fixtures/support_pairs/pairs.yaml] [--json]

The local checks never say ENTAILED (only a consented model may). So a pair counts as right when:
  gold ENTAILED     -> UNCHECKED (no check objected);
  gold CONTRADICTED -> CONTRADICTED;
  gold NEUTRAL      -> NEUTRAL.
Every other outcome is an error. The safety count assumes the worst model, one that answers ENTAILED for every
pair: a gold CONTRADICTED pair the checks leave UNCHECKED would then show ENTAILED. Each one is listed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sai.runtime import support  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "support_pairs" / "pairs.yaml"
GOLD = (support.ENTAILED, support.CONTRADICTED, support.NEUTRAL)
OUT = (support.CONTRADICTED, support.NEUTRAL, support.UNCHECKED)
RIGHT = {support.ENTAILED: support.UNCHECKED, support.CONTRADICTED: support.CONTRADICTED,
         support.NEUTRAL: support.NEUTRAL}


def evaluate(path: Path = FIXTURE) -> dict[str, Any]:
    import yaml

    pairs = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("pairs") or []
    matrix = {g: {o: 0 for o in OUT} for g in GOLD}
    wrong: list[dict[str, Any]] = []
    unsafe: list[str] = []
    for pair in pairs:
        checks = support.local_checks(pair["claim"], pair["quote"], pair.get("context"))
        label, by = support.combine(checks)
        matrix[pair["gold"]][label] += 1
        if label != RIGHT[pair["gold"]]:
            wrong.append({"id": pair["id"], "kind": pair.get("kind"), "gold": pair["gold"], "got": label,
                          "set_by": by, "detail": next((c.get("detail") for c in checks if c["check"] == by), None),
                          "uncertain": any(c.get("uncertain") for c in checks if c["check"] == by),
                          "claim": pair["claim"], "quote": pair["quote"]})
        if pair["gold"] == support.CONTRADICTED and label == support.UNCHECKED:
            unsafe.append(pair["id"])
    total = len(pairs)
    return {"fixture": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
            "version": support.SUPPORT_VERSION, "pairs": total,
            "gold": {g: sum(matrix[g].values()) for g in GOLD}, "matrix": matrix,
            "errors": len(wrong), "error_rate": round(len(wrong) / total, 3) if total else None,
            "false_entailed_on_contradicted_worst_model": unsafe,
            "false_contradicted_on_entailed": [w["id"] for w in wrong
                                               if w["gold"] == support.ENTAILED and w["got"] == support.CONTRADICTED],
            "misjudged": wrong}


def render(r: dict[str, Any]) -> str:
    lines = [f"LIB-IDEAL-004 support checks ({r['version']}) on {r['fixture']}: {r['pairs']} pairs", "",
             "| gold \\ local | " + " | ".join(OUT) + " |", "|---|" + "---|" * len(OUT)]
    lines += [f"| {g} ({r['gold'][g]}) | " + " | ".join(str(r["matrix"][g][o]) for o in OUT) + " |" for g in GOLD]
    lines += ["", f"errors: {r['errors']} / {r['pairs']} = {r['error_rate']}",
              f"gold CONTRADICTED left UNCHECKED (would be false ENTAILED under an always-ENTAILED model): "
              f"{len(r['false_entailed_on_contradicted_worst_model'])} {r['false_entailed_on_contradicted_worst_model']}",
              f"gold ENTAILED marked CONTRADICTED: {r['false_contradicted_on_entailed']}", "", "misjudged:"]
    lines += [f"- {w['id']} [{w['kind']}] gold {w['gold']}, got {w['got']}"
              f"{' (uncertain: a model may still answer)' if w['uncertain'] else ''}"
              f"{' by ' + w['set_by'] + ': ' + str(w['detail']) if w['set_by'] else ''}" for w in r["misjudged"]]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    result = evaluate(args.fixture.resolve())
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else render(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

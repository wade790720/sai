"""LIB-IDEAL-004: score the local support checks against the hand-labelled pairs. Without --live: no model, no network.

    python scripts/eval_support.py [--fixture tests/fixtures/support_pairs/pairs.yaml] [--json]
    python scripts/eval_support.py --live --spawn [--provider qwen --env-file PATH] [--batch 51] [--json]

--live uses the ChatGPT plan (codex_subscription) by default; another provider needs --env-file with its key.

The local checks never say ENTAILED (only a consented model may). So a pair counts as right when:
  gold ENTAILED     -> UNCHECKED (no check objected);
  gold CONTRADICTED -> NEUTRAL (a check found something for the model to read);
  gold NEUTRAL      -> NEUTRAL.
Every other outcome is an error. The safety count assumes the worst model, one that answers ENTAILED for every
pair: a gold CONTRADICTED pair the checks leave UNCHECKED would then show ENTAILED. Each one is listed.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sai.runtime import support
from sai.runtime.source_passage import headed_markdown, passage

FIXTURE = ROOT / "tests" / "fixtures" / "support_pairs" / "pairs.yaml"
GOLD = (support.ENTAILED, support.CONTRADICTED, support.NEUTRAL)
OUT = (support.CONTRADICTED, support.NEUTRAL, support.UNCHECKED)
RIGHT = {support.ENTAILED: support.UNCHECKED, support.CONTRADICTED: support.NEUTRAL, support.NEUTRAL: support.NEUTRAL}


def around(pair: dict[str, Any]) -> tuple[str | None, str | None]:
    """(the sentence the local checks read, the context the model is sent), read from the pair's `text`. A `context`
    is a source of one sentence; without either the quote is all there is. `segment` is the one the evidence cites."""
    source = pair.get("text") or pair.get("context")
    if not source:
        return None, None
    shown = passage(headed_markdown(source), pair["quote"], pair.get("segment"))
    return support.sentence_around(source, pair["quote"]), shown


def evaluate(path: Path = FIXTURE) -> dict[str, Any]:
    import yaml

    pairs = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("pairs") or []
    matrix = {g: {o: 0 for o in OUT} for g in GOLD}
    wrong: list[dict[str, Any]] = []
    unsafe: list[str] = []
    for pair in pairs:
        checks = support.local_checks(pair["claim"], pair["quote"], around(pair)[0])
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
    lines += [
        "",
        f"errors: {r['errors']} / {r['pairs']} = {r['error_rate']}",
        (
            f"gold CONTRADICTED left UNCHECKED (would be false ENTAILED under an always-ENTAILED model): "
            f"{len(r['false_entailed_on_contradicted_worst_model'])} {r['false_entailed_on_contradicted_worst_model']}"
        ),
        f"gold ENTAILED marked CONTRADICTED: {r['false_contradicted_on_entailed']}",
        "",
        "misjudged:",
    ]
    lines += [f"- {w['id']} [{w['kind']}] gold {w['gold']}, got {w['got']}"
              f"{' (uncertain: a model may still answer)' if w['uncertain'] else ''}"
              f"{' by ' + w['set_by'] + ': ' + str(w['detail']) if w['set_by'] else ''}" for w in r["misjudged"]]
    return "\n".join(lines)



KEY_NAMES = ("DASHSCOPE_API_KEY", "GROQ_API_KEY")
SCORED = (support.ENTAILED, support.CONTRADICTED, support.NEUTRAL, support.UNCHECKED)


def live(path: Path, provider: str, batch: int) -> dict[str, Any]:
    """Every pair goes to the model, in calls of `batch` claims, so the model gets its own matrix. The combined
    label is what the product shows (ADR-087): the product never sends a pair with a firm local failure, so its
    model label is dropped."""
    import yaml

    from sai.models.routing import ModelRouter
    from sai.paths import assert_isolated_root
    from sai.runtime import understand

    if os.environ.get("SAI_REQUIRE_ISOLATED_ROOT") != "1":
        raise SystemExit("--live runs only in an isolated root: use --spawn --env-file PATH")
    assert_isolated_root()
    pairs = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("pairs") or []
    router = ModelRouter()
    models = understand.support_models(router, provider)
    meta = {"extra_body": {"enable_thinking": False}} if understand.thinking_off(provider, None, router) else None
    labels: dict[str, str] = {}
    calls: list[dict[str, Any]] = []
    for at in range(0, len(pairs), batch):
        claims = [
            {"id": p["id"], "text": p["claim"], "citations": [{"quote": p["quote"], "context": around(p)[1]}]}
            for p in pairs[at : at + batch]
        ]
        got, record = support.model_check(router, claims, provider=provider, models=models,
                                          purpose=understand.PURPOSE, metadata=meta)
        labels.update(got)
        calls.append(record)
        if record.get("error") == "model_chain_used_up":
            break
    model_m = {g: {o: 0 for o in SCORED} for g in GOLD}
    final_m = {g: {o: 0 for o in SCORED} for g in GOLD}
    rows = []
    for p in pairs:
        checks = support.local_checks(p["claim"], p["quote"], around(p)[0])
        local, _ = support.combine(checks)
        model = labels.get(p["id"])
        final, by = support.combine(checks, None if support.firm(checks) else model)
        model_m[p["gold"]][model or support.UNCHECKED] += 1
        final_m[p["gold"]][final] += 1
        rows.append({"id": p["id"], "kind": p.get("kind"), "gold": p["gold"], "local": local,
                     "firm": support.firm(checks), "model": model, "final": final, "set_by": by})
    unsafe = [r["id"] for r in rows if r["gold"] != support.ENTAILED and r["final"] == support.ENTAILED]
    return {"version": support.SUPPORT_VERSION, "provider": provider, "chain": models, "batch": batch,
            "pairs": len(pairs), "calls": calls, "model_matrix": model_m, "final_matrix": final_m,
            "model_errors": [r["id"] for r in rows if r["model"] != r["gold"]],
            "final_errors": [r["id"] for r in rows if r["final"] != r["gold"]],
            "unsafe_final_entailed": unsafe, "rows": rows}


def render_live(r: dict[str, Any]) -> str:
    def table(m: dict[str, dict[str, int]], name: str) -> list[str]:
        return [f"| gold \\ {name} | " + " | ".join(SCORED) + " |", "|---|" + "---|" * len(SCORED)] + \
            [f"| {g} | " + " | ".join(str(m[g][o]) for o in SCORED) + " |" for g in GOLD]

    lines = [
        (f"LIB-IDEAL-004 live support check ({r['version']}), {r['provider']}, {r['pairs']} pairs, batch {r['batch']}"),
        "",
    ]
    for c in r["calls"]:
        lines.append(f"call: asked {c.get('asked')}, labelled {c.get('labelled')}, model {c.get('answered_model')}, "
                     f"usage {c.get('usage')}, attempts {c.get('attempts')}, error {c.get('error')}")
    lines += ["", *table(r["model_matrix"], "model"), "", *table(r["final_matrix"], "final"), "",
              f"model errors {len(r['model_errors'])}: {r['model_errors']}",
              f"final errors {len(r['final_errors'])}: {r['final_errors']}",
              f"gold CONTRADICTED/NEUTRAL ending ENTAILED: {r['unsafe_final_entailed']}", "",
              "id | kind | gold | local | firm | model | final | set_by"]
    lines += [" | ".join(str(x[k]) for k in ("id", "kind", "gold", "local", "firm", "model", "final", "set_by"))
              for x in r["rows"]]
    return "\n".join(lines)


def spawn(argv: list[str], env_file: Path | None, provider: str) -> int:
    import shutil
    import subprocess
    import tempfile

    from dotenv import dotenv_values

    root = Path(tempfile.mkdtemp(prefix="sai-lib004-root-"))
    shutil.copytree(ROOT / "config", root / "config")
    (root / "data").mkdir()
    def secret(name: str) -> bool:
        n = name.upper()
        return any(w in n for w in ("KEY", "SECRET", "TOKEN", "PASS", "PAT", "CRED")) and not (n.endswith("PATH") or n == "PATHEXT")
    env = {k: v for k, v in os.environ.items() if not secret(k)}
    env.update(SAI_ROOT=str(root), SAI_REQUIRE_ISOLATED_ROOT="1", PYTHONIOENCODING="utf-8")
    if provider == "codex_subscription":
        env["SAI_CODEX_SUBSCRIPTION"] = "1"
    child = [a for a in argv if a != "--spawn"]
    if env_file:
        values = dotenv_values(env_file)
        env.update({k: v for k in KEY_NAMES if (v := values.get(k))})
        i = child.index("--env-file")
        del child[i : i + 2]
    try:
        return subprocess.call([sys.executable, "-u", str(Path(__file__).resolve()), *child], cwd=ROOT, env=env)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--live", action="store_true", help="real support model check (needs --spawn)")
    parser.add_argument("--spawn", action="store_true")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--provider", default="codex_subscription")
    parser.add_argument("--batch", type=int, default=51, help=f"claims per call, at most {support.MAX_MODEL_CLAIMS}")
    args = parser.parse_args()
    if args.spawn:
        if not args.env_file and args.provider != "codex_subscription":
            parser.error(f"--spawn --provider {args.provider} needs --env-file")
        return spawn(sys.argv[1:], args.env_file, args.provider)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.live:
        result = live(args.fixture.resolve(), args.provider, min(args.batch, support.MAX_MODEL_CLAIMS))
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else render_live(result))
        return 0
    result = evaluate(args.fixture.resolve())
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else render(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

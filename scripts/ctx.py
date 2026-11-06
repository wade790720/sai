#!/usr/bin/env python3
"""Read one part of Sai's canonical docs instead of a whole file (DOCS-CONTEXT-BUDGET-001).

  python scripts/ctx.py brief [--write | --check]   Tier-0 summary (docs/source/BRIEF.md)
  python scripts/ctx.py spec                        list SPEC sections with sizes
  python scripts/ctx.py spec <key>                  one SPEC section, with its file
  python scripts/ctx.py state                       list CURRENT_STATE parts
  python scripts/ctx.py state <key>                 one part; systems.<name> for one system
  python scripts/ctx.py state systems               every system with its status, one line each
  python scripts/ctx.py adr [--all]                 list decisions in effect (--all: also retired ones)
  python scripts/ctx.py adr <id>                    one decision
  (spec, state and adr print the index line of a retired part and where its content is in git history)
  python scripts/ctx.py log [--n 5] [--task ID] [--full]
  python scripts/ctx.py budget                      reading budget table
  python scripts/ctx.py reindex                     rebuild DECISIONS.json rows from decisions/*.json
  python scripts/ctx.py retire spec <key> --title TEXT [--replaced-by TEXT] [--on DATE]
  python scripts/ctx.py retire state <key> --title TEXT [--replaced-by TEXT] [--on DATE]   (systems.<name> for one system)
  python scripts/ctx.py retire adr <id> [--replaced-by TEXT] [--on DATE]
      retire deletes the file and leaves one line in the index; --replaced-by defaults to "nothing"
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sai import docs_source as ds  # noqa: E402

SOURCE = ROOT / "docs" / "source"


def _out(text: str) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)


def cmd_brief(args) -> int:
    text = ds.build_brief(SOURCE)
    path = SOURCE / ds.BRIEF_FILE
    if args.write:
        path.write_text(text, encoding="utf-8", newline="\n")
        _out(f"wrote {path.relative_to(ROOT).as_posix()} (~{ds.estimate_tokens(text)} tokens)")
        return 0
    if args.check:
        current = path.read_text(encoding="utf-8") if path.is_file() else ""
        if current != text:
            _out("BRIEF.md is out of date: python scripts/ctx.py brief --write")
            return 1
        _out("BRIEF.md is current")
        return 0
    _out(text)
    return 0


def _retired(kind: str, name: str) -> bool:
    """Print the index line of a retired part. False when `name` was never retired."""
    line = ds.retired_index(SOURCE)[kind].get(name)
    if line is not None:
        _out(ds.retired_note(kind, name, line))
    return line is not None


def cmd_spec(args) -> int:
    spec_path = SOURCE / ds.SPEC_FILE
    sections = ds.spec_sections(spec_path)
    if not args.key:
        for key, rel in sections:
            tokens = ds.estimate_tokens((SOURCE / rel).read_text(encoding="utf-8"))
            _out(f"{key:40s} ~{tokens:>5} tok  docs/source/{rel}")
        return 0
    hits = [(k, rel) for k, rel in sections if k == args.key]
    if not hits:
        if _retired("spec", args.key):
            return 0
        _out(f"no SPEC section '{args.key}' (python scripts/ctx.py spec lists them)")
        return 1
    for key, rel in hits:
        if len(hits) > 1:
            _out(f"# NOTE: '{key}' appears {len(hits)} times; the last one wins when SPEC is parsed")
        _out(f"# docs/source/{rel}")
        _out((SOURCE / rel).read_text(encoding="utf-8").rstrip("\n"))
    return 0


def _status(value) -> str:
    raw = value.get("status", "") if isinstance(value, dict) else value
    return " ".join(str(raw).split())[:110]


def cmd_state(args) -> int:
    state_path = SOURCE / ds.STATE_FILE
    index = json.loads(state_path.read_text(encoding="utf-8"))
    files = ds.state_part_files(state_path)
    if not args.key:
        for key, value in index.items():
            if key.startswith("_"):
                continue
            if isinstance(value, dict) and "$dir" in value:
                _out(f"{key:28s} {len(value.get('order') or [])} files in docs/source/{value['$dir']}/")
            elif isinstance(value, dict) and "$file" in value:
                tokens = ds.estimate_tokens((SOURCE / value["$file"]).read_text(encoding="utf-8"))
                _out(f"{key:28s} ~{tokens:>5} tok  docs/source/{value['$file']}")
            else:
                _out(f"{key:28s} inline: {json.dumps(value, ensure_ascii=False)}")
        return 0
    if args.key == "systems":
        state = ds.load_state(state_path)
        for name, value in (state.get("systems") or {}).items():
            _out(f"{name:40s} {_status(value)}")
        return 0
    if args.key in files:
        path = files[args.key]
        _out(f"# {path.relative_to(ROOT).as_posix()}")
        _out(path.read_text(encoding="utf-8").rstrip("\n"))
        return 0
    if args.key in index and not args.key.startswith("_"):
        _out(f"# inline in docs/source/{ds.STATE_FILE}")
        _out(json.dumps(index[args.key], ensure_ascii=False, indent=2))
        return 0
    if _retired("state", args.key):
        return 0
    _out(f"no CURRENT_STATE part '{args.key}' (python scripts/ctx.py state lists them)")
    return 1


def cmd_adr(args) -> int:
    rows = json.loads((SOURCE / ds.DECISIONS_FILE).read_text(encoding="utf-8"))
    if not args.id:
        for row in rows:
            if "file" in row:
                _out(f"{row.get('id', ''):10s} {row.get('status', ''):10s} {row.get('title', '')}")
            elif args.all:
                _out(f"{row.get('id', ''):10s} {'retired':10s} {row.get('title', '')}")
        return 0
    wanted = args.id.upper() if args.id.upper().startswith("ADR-") else f"ADR-{args.id.zfill(3)}"
    for row in rows:
        if str(row.get("id", "")).upper() == wanted:
            if "file" not in row:
                return 0 if _retired("adr", row["id"]) else 1
            path = SOURCE / row["file"]
            _out(f"# docs/source/{row['file']}")
            _out(path.read_text(encoding="utf-8").rstrip("\n"))
            return 0
    _out(f"no decision {wanted}")
    return 1


def cmd_log(args) -> int:
    rows = ds.log_tail(SOURCE / ds.LOG_FILE, n=args.n, task=args.task)
    for row in rows:
        _out(json.dumps(row, ensure_ascii=False, indent=2) if args.full else ds.log_line(row))
    return 0


def cmd_budget(args) -> int:
    rows = ds.budget_report(ROOT)
    over = [r for r in rows if r["tokens"] > r["limit"] and r["name"] not in ds.BUDGET_EXEMPT]
    shown = rows if args.all else sorted(rows, key=lambda r: -r["tokens"])[:15]
    for r in shown:
        flag = "ok" if r["tokens"] <= r["limit"] else "EXEMPT" if r["name"] in ds.BUDGET_EXEMPT else "OVER"
        _out(f"{flag:6s} ~{r['tokens']:>6} / {r['limit']:<6} {r['name']}")
    _out(f"{len(rows)} checked, {len(over)} over budget" + ("" if args.all else " (largest 15 shown; --all for every file)"))
    return 1 if over else 0


def cmd_reindex(args) -> int:
    path = SOURCE / ds.DECISIONS_FILE
    rows = json.loads(path.read_text(encoding="utf-8"))
    by_file = {row["file"] for row in rows if "file" in row}
    out = []
    for row in rows:
        if "file" not in row:
            out.append(row)  # a retired line has no file to rebuild it from
            continue
        target = SOURCE / row["file"]
        if target.is_file():
            out.append(ds.decision_index_row(json.loads(target.read_text(encoding="utf-8")), row["file"]))
        else:
            _out(f"dropped {row.get('id')}: {row['file']} is missing")
    for target in sorted((SOURCE / "decisions").glob("*.json")):
        rel = f"decisions/{target.name}"
        if rel not in by_file:
            out.append(ds.decision_index_row(json.loads(target.read_text(encoding="utf-8")), rel))
            _out(f"added {rel}")
    path.write_text(ds.dump_decision_index(out), encoding="utf-8", newline="\n")
    _out(f"DECISIONS.json: {len(out)} rows")
    return 0


def cmd_retire(args) -> int:
    from datetime import date

    on = args.on or date.today().isoformat()
    if args.kind == "adr":
        ds.retire_adr(SOURCE, args.name, on, args.replaced_by)
    elif not args.title:
        _out(f"retire {args.kind} needs --title: a few plain words that say what the part was")
        return 1
    elif args.kind == "spec":
        ds.retire_spec_section(SOURCE, args.name, args.title, on, args.replaced_by)
    else:
        ds.retire_state(SOURCE, args.name, args.title, on, args.replaced_by)
    _out(f"retired {args.kind} {args.name}: file deleted, one line kept in the index")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Read one part of docs/source.", usage=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("brief")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    p.set_defaults(func=cmd_brief)
    p = sub.add_parser("spec")
    p.add_argument("key", nargs="?")
    p.set_defaults(func=cmd_spec)
    p = sub.add_parser("state")
    p.add_argument("key", nargs="?")
    p.set_defaults(func=cmd_state)
    p = sub.add_parser("adr")
    p.add_argument("id", nargs="?")
    p.add_argument("--all", action="store_true")
    p.set_defaults(func=cmd_adr)
    p = sub.add_parser("log")
    p.add_argument("--n", type=int, default=5)
    p.add_argument("--task")
    p.add_argument("--full", action="store_true")
    p.set_defaults(func=cmd_log)
    p = sub.add_parser("budget")
    p.add_argument("--all", action="store_true")
    p.set_defaults(func=cmd_budget)
    p = sub.add_parser("reindex")
    p.set_defaults(func=cmd_reindex)
    p = sub.add_parser("retire")
    p.add_argument("kind", choices=["spec", "state", "adr"])
    p.add_argument("name")
    p.add_argument("--title", help="spec and state only; an ADR keeps its own title")
    p.add_argument("--replaced-by", default="nothing")
    p.add_argument("--on", help="date, default today")
    p.set_defaults(func=cmd_retire)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:  # output piped into head and closed early
        import os

        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        raise SystemExit(0)

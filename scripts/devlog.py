#!/usr/bin/env python3
"""
Sai development log helper (Living Docs).

Append-only writer for:
  - docs/source/LOG.jsonl   (canonical)
  - data/dev/executions.jsonl (mirror; only when it already exists)

Never truncates existing history.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


sys.path.insert(0, str(project_root()))
from sai import docs_source  # noqa: E402  (SPEC.yaml may be an index; DOCS-CONTEXT-BUDGET-001)


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def ensure_files(root: Path) -> tuple[Path, Path]:
    canon = root / "docs" / "source" / "LOG.jsonl"
    mirror = root / "data" / "dev" / "executions.jsonl"
    canon.parent.mkdir(parents=True, exist_ok=True)
    if not canon.exists():
        canon.write_text("", encoding="utf-8")
    # The mirror is untracked machine data. A new one-row mirror in a fresh
    # checkout would hide the frozen fixture that verify_log_corrections.py
    # falls back to, so only an existing full mirror is appended to.
    return canon, mirror


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    text = str(value).strip()
    if not text:
        return []
    if "\n" in text:
        return [line.strip("- ").strip() for line in text.splitlines() if line.strip()]
    return [text]


def canonical_spec_version(spec_path: Path | None = None) -> str:
    """Read system.version from SPEC.yaml. Fail closed: never guess a version."""
    spec_path = spec_path or project_root() / "docs" / "source" / "SPEC.yaml"
    try:
        version = docs_source.load_spec(spec_path)["system"]["version"]
    except Exception as exc:
        raise SystemExit(f"Cannot read canonical spec version from {spec_path}: {exc!r}")
    if not isinstance(version, str) or not version.strip():
        raise SystemExit(f"Canonical spec version in {spec_path} is not a non-empty string: {version!r}")
    return version.strip()


def resolve_spec_version(requested: Any, spec_path: Path | None = None, allow_override: bool = False) -> str:
    canonical = canonical_spec_version(spec_path)
    if not requested:
        return canonical
    requested = str(requested)
    if requested != canonical and not allow_override:
        raise SystemExit(
            f"spec_version '{requested}' does not match canonical SPEC {canonical}. "
            "Omit it, or pass --allow-spec-version-override for a deliberate historical record."
        )
    return requested


def normalize_entry(
    raw: dict[str, Any], spec_path: Path | None = None, allow_spec_override: bool = False
) -> dict[str, Any]:
    result = str(raw.get("result") or "PARTIAL").upper()
    allowed = {"SUCCESS", "PARTIAL", "FAILED", "ROLLED_BACK"}
    if result not in allowed:
        raise SystemExit(f"Invalid result '{result}'. Use one of: {sorted(allowed)}")

    verification = raw.get("verification") or raw.get("tests") or []
    if isinstance(verification, list):
        norm_ver = []
        for item in verification:
            if isinstance(item, dict):
                norm_ver.append(item)
            else:
                norm_ver.append({"command": str(item), "result": "REPORTED"})
        verification = norm_ver
    else:
        verification = [{"command": str(verification), "result": "REPORTED"}]

    return {
        "timestamp": raw.get("timestamp") or now_iso(),
        "task_id": str(raw.get("task") or raw.get("task_id") or "UNNAMED"),
        "agent": raw.get("agent"),
        "model": raw.get("model"),
        "objective": raw.get("objective") or "",
        "starting_state": raw.get("starting_state") or "",
        "changes": _as_list(raw.get("changes") or raw.get("files_changed")),
        "verification": verification,
        "result": result,
        "successes": _as_list(raw.get("successes")),
        "failures": _as_list(raw.get("failures")),
        "lessons": _as_list(raw.get("lessons") or raw.get("learned")),
        "technical_debt": _as_list(raw.get("technical_debt")),
        "next_action": raw.get("next_action") or "",
        "spec_impact": raw.get("spec_impact") or "NONE",
        "verified": bool(raw.get("verified", False)),
        "files_changed": _as_list(raw.get("files_changed") or raw.get("changes")),
        "tests": _as_list(raw.get("tests")),
        "spec_version": resolve_spec_version(raw.get("spec_version"), spec_path, allow_spec_override),
    }


def append_entry(entry: dict[str, Any], root: Path | None = None) -> None:
    canon, mirror = ensure_files(root or project_root())
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    with canon.open("a", encoding="utf-8") as f:
        f.write(line)
    print(f"Appended: [{entry['timestamp']}] {entry['task_id']}")
    print(f"  → {canon}")
    if mirror.is_file():
        with mirror.open("a", encoding="utf-8") as f:
            f.write(line)
        print(f"  → {mirror}")
    else:
        print(f"  (no {mirror.name} here; mirror skipped)")


def cmd_add(args: argparse.Namespace) -> None:
    override = args.allow_spec_version_override
    if args.from_json:
        raw = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
    else:
        raw = {
            "task": args.task,
            "agent": args.agent,
            "model": args.model,
            "objective": args.objective,
            "starting_state": args.starting_state,
            "changes": args.changes,
            "verification": args.verification,
            "result": args.result,
            "successes": args.successes,
            "failures": args.failures,
            "lessons": args.learned,
            "technical_debt": args.technical_debt,
            "next_action": args.next_action,
            "spec_impact": args.spec_impact,
            "verified": args.verified,
            "spec_version": args.spec_version,
        }
        if not raw.get("task"):
            raw["task"] = input("task_id: ").strip() or "UNNAMED"
        if not raw.get("objective"):
            raw["objective"] = input("objective: ").strip()
        if not raw.get("result"):
            raw["result"] = input("result [SUCCESS|PARTIAL|FAILED|ROLLED_BACK]: ").strip() or "PARTIAL"
        if not raw.get("agent"):
            raw["agent"] = input("agent [Cursor]: ").strip() or "Cursor"

    append_entry(normalize_entry(raw, allow_spec_override=override))


def cmd_tail(args: argparse.Namespace) -> None:
    """Read the end of LOG.jsonl instead of the whole file."""
    sys.stdout.reconfigure(encoding="utf-8")
    log_path = project_root() / "docs" / "source" / "LOG.jsonl"
    for row in docs_source.log_tail(log_path, n=args.n, task=args.task):
        print(json.dumps(row, ensure_ascii=False, indent=2) if args.full else docs_source.log_line(row))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Append Sai structured development log (append-only).")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="Append one execution record")
    add.add_argument("--from-json")
    add.add_argument("--task")
    add.add_argument("--agent")
    add.add_argument("--model")
    add.add_argument("--objective")
    add.add_argument("--starting-state")
    add.add_argument("--changes", action="append", default=None)
    add.add_argument("--verification", action="append", default=None)
    add.add_argument("--result", choices=["SUCCESS", "PARTIAL", "FAILED", "ROLLED_BACK"])
    add.add_argument("--successes", action="append", default=None)
    add.add_argument("--failures", action="append", default=None)
    add.add_argument("--learned", action="append", default=None)
    add.add_argument("--technical-debt", action="append", default=None)
    add.add_argument("--next-action")
    add.add_argument("--spec-impact", default="NONE")
    add.add_argument("--verified", action="store_true")
    add.add_argument("--spec-version", help="Default: system.version from docs/source/SPEC.yaml")
    add.add_argument("--allow-spec-version-override", action="store_true", help="Accept a --spec-version / JSON spec_version that differs from SPEC.yaml")
    add.set_defaults(func=cmd_add)
    tail = sub.add_parser("tail", help="Show the last entries (one line each) instead of reading the whole log")
    tail.add_argument("--n", type=int, default=5)
    tail.add_argument("--task", help="Only entries whose task_id contains this text")
    tail.add_argument("--full", action="store_true", help="Print whole entries as JSON")
    tail.set_defaults(func=cmd_tail)
    args = parser.parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

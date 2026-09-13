#!/usr/bin/env python3
"""
Sai development log helper.

Append-only writer for:
  - docs/LOG.md
  - data/dev/executions.jsonl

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


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def ensure_files(root: Path) -> tuple[Path, Path]:
    log_path = root / "docs" / "LOG.md"
    jsonl_path = root / "data" / "dev" / "executions.jsonl"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    if not log_path.exists():
        log_path.write_text(
            "# Sai Development Log\n\n"
            "THIS FILE IS APPEND-ONLY.\n\n"
            "Never delete or rewrite previous entries.\n\n"
            "Corrections must be added as a new entry.\n\n---\n",
            encoding="utf-8",
        )
    if not jsonl_path.exists():
        jsonl_path.write_text("", encoding="utf-8")
    return log_path, jsonl_path


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value]
    text = str(value).strip()
    if not text:
        return []
    if "\n" in text:
        return [line.strip("- ").strip() for line in text.splitlines() if line.strip()]
    return [text]


def render_markdown(entry: dict[str, Any]) -> str:
    def block(title: str, body: str | list[str] | None) -> str:
        if body is None or body == "" or body == []:
            body = "(none)"
        if isinstance(body, list):
            if not body:
                body_text = "(none)"
            else:
                body_text = "\n".join(f"- {item}" for item in body)
        else:
            body_text = str(body)
        return f"### {title}\n\n{body_text}\n"

    lines = [
        f"## [{entry['timestamp']}] {entry['task_id']}",
        "",
        "### Agent",
        "",
        entry.get("agent") or "(unspecified)",
        "",
    ]
    if entry.get("model"):
        lines.extend([f"Model: {entry['model']}", ""])

    lines.extend(
        [
            block("Objective", entry.get("objective")),
            block("Starting State", entry.get("starting_state")),
            block("Changes", entry.get("changes")),
            block("Verification", entry.get("verification")),
            f"### Result\n\n{entry.get('result', 'PARTIAL')}\n",
            block("Successful Findings", entry.get("successes")),
            block("Failed Attempts", entry.get("failures")),
            block("Learned", entry.get("learned")),
            block("Technical Debt", entry.get("technical_debt")),
            block("Next Recommended Action", entry.get("next_action")),
            f"### Spec Impact\n\n{entry.get('spec_impact', 'NONE')}\n",
            "---\n",
        ]
    )
    return "\n".join(lines)


def normalize_entry(raw: dict[str, Any]) -> dict[str, Any]:
    result = str(raw.get("result") or "PARTIAL").upper()
    allowed = {"SUCCESS", "PARTIAL", "FAILED", "ROLLED_BACK"}
    if result not in allowed:
        raise SystemExit(f"Invalid result '{result}'. Use one of: {sorted(allowed)}")

    return {
        "timestamp": raw.get("timestamp") or now_iso(),
        "task_id": str(raw.get("task") or raw.get("task_id") or "UNNAMED"),
        "agent": raw.get("agent"),
        "model": raw.get("model"),
        "objective": raw.get("objective") or "",
        "starting_state": raw.get("starting_state") or raw.get("startingState") or "",
        "changes": _as_list(raw.get("changes") or raw.get("files_changed")),
        "verification": _as_list(raw.get("verification") or raw.get("tests")),
        "result": result,
        "successes": _as_list(raw.get("successes") or raw.get("successful_findings")),
        "failures": _as_list(raw.get("failures") or raw.get("failed_attempts")),
        "learned": _as_list(raw.get("learned") or raw.get("lessons")),
        "technical_debt": _as_list(raw.get("technical_debt")),
        "next_action": raw.get("next_action") or "",
        "spec_impact": raw.get("spec_impact") or "NONE",
        "verified": bool(raw.get("verified", False)),
        "spec_version": str(raw.get("spec_version") or "0.1"),
        "files_changed": _as_list(raw.get("files_changed") or raw.get("changes")),
        "tests": _as_list(raw.get("tests") or raw.get("verification")),
        "lessons": _as_list(raw.get("lessons") or raw.get("learned")),
    }


def append_entry(entry: dict[str, Any]) -> None:
    root = project_root()
    log_path, jsonl_path = ensure_files(root)
    md = render_markdown(entry)
    with log_path.open("a", encoding="utf-8") as f:
        f.write("\n" + md)
    json_obj = {
        "timestamp": entry["timestamp"],
        "task_id": entry["task_id"],
        "agent": entry.get("agent"),
        "model": entry.get("model"),
        "objective": entry.get("objective"),
        "result": entry.get("result"),
        "verified": entry.get("verified", False),
        "files_changed": entry.get("files_changed", []),
        "tests": entry.get("tests", []),
        "lessons": entry.get("lessons", []),
        "spec_version": entry.get("spec_version", "0.1"),
    }
    with jsonl_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(json_obj, ensure_ascii=False) + "\n")
    print(f"Appended LOG entry: [{entry['timestamp']}] {entry['task_id']}")
    print(f"Appended JSONL: {jsonl_path}")


def cmd_add(args: argparse.Namespace) -> None:
    raw: dict[str, Any]
    if args.from_json:
        path = Path(args.from_json)
        raw = json.loads(path.read_text(encoding="utf-8"))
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
            "learned": args.learned,
            "technical_debt": args.technical_debt,
            "next_action": args.next_action,
            "spec_impact": args.spec_impact,
            "verified": args.verified,
            "spec_version": args.spec_version,
        }
        # Interactive fill for missing essentials
        if not raw.get("task"):
            raw["task"] = input("task_id: ").strip() or "UNNAMED"
        if not raw.get("objective"):
            raw["objective"] = input("objective: ").strip()
        if not raw.get("result"):
            raw["result"] = input("result [SUCCESS|PARTIAL|FAILED|ROLLED_BACK]: ").strip() or "PARTIAL"
        if not raw.get("agent"):
            raw["agent"] = input("agent [Cursor]: ").strip() or "Cursor"

    entry = normalize_entry(raw)
    append_entry(entry)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Append Sai development log entries (append-only).")
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="Append one execution record")
    add.add_argument("--from-json", help="Load fields from a JSON file")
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
    add.add_argument("--spec-version", default="0.1")
    add.set_defaults(func=cmd_add)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

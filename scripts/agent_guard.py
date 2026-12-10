"""Agent guard: block shell commands that agents in this repo got wrong more than once.

    python scripts/agent_guard.py --hook          # Claude Code PreToolUse (Bash, PowerShell)
    python scripts/agent_guard.py --check "cmd"   # print the verdict for one command

Each rule names a real incident and what to run instead (AGENTS.md, Enforced rules).
Exit 2 in --hook mode blocks the command and shows the message to the agent.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
from pathlib import Path

KILL_BY_NAME = [
    re.compile(r"\btaskkill\b[^\n]*?/IM\b", re.IGNORECASE),
    re.compile(r"\bStop-Process\b[^\n|;]*?-(Name|ProcessName)\b", re.IGNORECASE),
    re.compile(
        r"\b(Get-Process|gps|ps)\s+(-Name\s+)?['\"]?[A-Za-z][\w.*]*['\"]?\s*\|\s*(Stop-Process|kill|spps)\b",
        re.IGNORECASE,
    ),
    re.compile(r"(^|[\s;&|(])(pkill|killall)\b"),
]
KILL_MSG = (
    "Blocked: stopping processes by name also kills the Owner's Sai on :8787 "
    "(2026-10-24, taskkill /F /IM python.exe). Stop only PIDs you started: "
    "taskkill /PID <pid> /T /F, Stop-Process -Id <pid>, or the tool that started them "
    "(for verify runs: node .claude/skills/verify/scripts/cleanup.mjs)."
)

PUSH = re.compile(r"\bgit\b(\s+-C\s+\S+)?\s+push\b")
SEGMENT_SPLIT = re.compile(r"&&|\|\||;|\n|\|")
CD_ONLY = re.compile(r"^\s*(cd|Set-Location|pushd)\s+\S+\s*$", re.IGNORECASE)
PUSH_MSG = (
    "Blocked: run git push alone, after you have read the result of the step before it. "
    "A push chained after tests (2026-10-31) or a rebase script (2026-11-08) went out "
    "although that step had failed. Run the check, read its exit code, then push in a "
    "separate command: git branch --show-current, then git push origin <branch>:<branch>."
)

WORKTREE_REMOVE = re.compile(
    r"\bgit\b(\s+-C\s+\S+)?\s+worktree\s+remove\b((?:\s+(?:-f|--force))*)\s+(['\"]?)([^\s'\";&|]+)\3", re.IGNORECASE
)
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def _segments(command: str) -> list[str]:
    return [s for s in (p.strip() for p in SEGMENT_SPLIT.split(command)) if s]


def _links_under(root: Path, depth: int = 3) -> list[Path]:
    """Junctions and symlinks within `depth` levels, without following any of them."""
    found: list[Path] = []
    stack = [(root, 0)]
    while stack:
        folder, level = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if entry.is_symlink() or getattr(info, "st_file_attributes", 0) & REPARSE:
                found.append(Path(entry.path))
            elif entry.is_dir(follow_symlinks=False) and level + 1 < depth and entry.name != ".git":
                stack.append((Path(entry.path), level + 1))
    return found


def verdict(command: str, cwd: str | None = None) -> str | None:
    """The block message for `command`, or None when it may run."""
    if any(p.search(command) for p in KILL_BY_NAME):
        return KILL_MSG
    if PUSH.search(command):
        others = [s for s in _segments(command) if not PUSH.search(s) and not CD_ONLY.match(s)]
        if others:
            return PUSH_MSG
    for match in WORKTREE_REMOVE.finditer(command):
        target = Path(match.group(4))
        if not target.is_absolute() and cwd:
            target = Path(cwd) / target
        links = _links_under(target) if target.is_dir() else []
        if links:
            shown = ", ".join(str(p) for p in links[:3])
            return (
                f"Blocked: {target} still holds junctions or links ({shown}). git worktree remove "
                "follows them and deletes the real folder they point to (2026-10-25: the Owner's "
                "ui/node_modules). Unhook each with the PowerShell tool, "
                "[System.IO.Directory]::Delete('<path>', $false), check Test-Path, then remove "
                "the worktree in a separate command."
            )
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hook", action="store_true")
    parser.add_argument("--check")
    args = parser.parse_args()
    if args.check is not None:
        message = verdict(args.check, os.getcwd())
        print(message or "allowed")
        return 1 if message else 0
    if args.hook:
        try:
            event = json.load(sys.stdin)
        except ValueError:
            return 0
        command = (event.get("tool_input") or {}).get("command") or ""
        message = verdict(command, event.get("cwd"))
        if message:
            print(message, file=sys.stderr)
            return 2
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())

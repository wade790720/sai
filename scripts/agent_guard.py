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
import subprocess
import sys
from pathlib import Path

KILL_BY_NAME = [
    re.compile(r"\btaskkill\b[^\n]*?/IM\b", re.IGNORECASE),
    re.compile(r"\bStop-Process\b[^\n|;]*?-(Name|ProcessName)\b", re.IGNORECASE),
    re.compile(
        r"\b(Get-Process|gps|ps)\s+(-Name\s+)?(''|\"\"|[A-Za-z][\w.*]*)\s*\|\s*(Stop-Process|kill|spps)\b",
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

TICKET = re.compile(r"\bSAI-\d+\b")
MAIN = "main"
TICKET_MSG = (
    "Blocked: these commits would land on main without a ticket number: {commits}. Every commit pushed to "
    "main names its Notion ticket as SAI-<n> (AGENTS.md rules 1, 2 and 6); on 2026-12-20 the library "
    "redesign (7bf3dd3b) landed with no ticket, no branch and no ROADMAP entry. Open the ticket first, then "
    "put SAI-<n> in each message: git commit --amend for the last commit, or git reset --soft {base} and "
    "one new commit that names it."
)

WORKTREE_REMOVE = re.compile(
    r"\bgit\b(\s+-C\s+\S+)?\s+worktree\s+remove\b((?:\s+(?:-f|--force))*)\s+(['\"]?)([^\s'\";&|]+)\3", re.IGNORECASE
)
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][\w-]*)\1")
HERE_STRING = re.compile(r"@(['\"])\r?\n.*?\r?\n\1@", re.DOTALL)
QUOTED = re.compile(r"\"(?:[^\"\\]|\\.)*\"|'[^']*'")
SHELL = re.compile(r"(^|[\s;&|(])(bash|sh|zsh|powershell|pwsh)(\.exe)?\b[^\n]*$", re.IGNORECASE)
RUNS_ITS_ARGUMENT = re.compile(r"(\s-c|\s-Command|\s/c)\s*$", re.IGNORECASE)


def _drop_heredoc_bodies(command: str) -> str:
    """Heredoc and here-string bodies are data unless a shell reads them as its script."""
    command = HERE_STRING.sub("''", command)
    out, pos = [], 0
    for match in HEREDOC.finditer(command):
        if match.start() < pos:
            continue
        line_end = command.find("\n", match.end())
        if line_end < 0:
            break
        body_end = re.search(rf"^\s*{re.escape(match.group(2))}\s*$", command[line_end + 1 :], re.MULTILINE)
        if body_end is None:
            break
        header = command[command.rfind("\n", 0, match.start()) + 1 : match.start()]
        stop = line_end + 1 + body_end.end()
        keep = SHELL.search(header) is not None
        out.append(command[pos:stop] if keep else command[pos : line_end + 1] + "EOF")
        pos = stop
    out.append(command[pos:])
    return "".join(out)


def _code(command: str) -> str:
    """The command with data removed: heredoc bodies and quoted text, except a shell's -c script."""

    def quoted(match: re.Match[str]) -> str:
        before = text[: match.start()]
        return match.group(0)[1:-1] if RUNS_ITS_ARGUMENT.search(before) else match.group(0)[0] * 2

    text = _drop_heredoc_bodies(command)
    return QUOTED.sub(quoted, text)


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


def _git(args: list[str], cwd: str) -> str | None:
    try:
        run = subprocess.run(
            ["git", *args], check=False, cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=20
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return run.stdout if run.returncode == 0 else None


def _unticketed(push: str, cwd: str) -> tuple[list[str], str]:
    """Commits this push would add to main whose message has no SAI-<n>, and the remote main they follow."""
    words = push.split()
    at = words.index("push")
    if "-C" in words[:at]:
        cwd = os.path.join(cwd, words[words.index("-C") + 1])
    positional = [w for w in words[at + 1 :] if not w.startswith("-")]
    remote = positional[0] if positional else "origin"
    specs = positional[1:]
    if not specs:
        branch = (_git(["branch", "--show-current"], cwd) or "").strip()
        specs = [branch] if branch else []
    base = f"{remote}/{MAIN}"
    missing: list[str] = []
    for spec in specs:
        src, _, dst = spec.lstrip("+").partition(":")
        if (dst or src).removeprefix("refs/heads/") != MAIN or not src:
            continue
        log = _git(["log", "--format=%h%x1f%s%x1f%B%x1e", f"{base}..{src}"], cwd) or ""
        for record in filter(None, (r.strip() for r in log.split("\x1e"))):
            sha, subject, body = record.split("\x1f", 2)
            if not TICKET.search(body):
                missing.append(f"{sha} {subject}")
    return missing, base


def verdict(command: str, cwd: str | None = None) -> str | None:
    """The block message for `command`, or None when it may run."""
    code = _code(command)
    if any(p.search(code) for p in KILL_BY_NAME):
        return KILL_MSG
    if PUSH.search(code):
        segments = _segments(code)
        others = [s for s in segments if not PUSH.search(s) and not CD_ONLY.match(s)]
        if others:
            return PUSH_MSG
        if cwd:
            for cd in (s.split(None, 1)[1] for s in segments if CD_ONLY.match(s)):
                cwd = cd if os.path.isdir(cd) else cwd
            push = next(s for s in segments if PUSH.search(s))
            missing, base = _unticketed(push, cwd)
            if missing:
                return TICKET_MSG.format(commits="; ".join(missing), base=base)
    for match in WORKTREE_REMOVE.finditer(_drop_heredoc_bodies(command)):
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

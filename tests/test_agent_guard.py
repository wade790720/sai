"""scripts/agent_guard.py blocks the commands that went wrong before and lets ordinary ones run."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("agent_guard", ROOT / "scripts" / "agent_guard.py")
assert _spec and _spec.loader
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

PAST_MISTAKES = [
    "taskkill /F /IM python.exe",  # 2026-10-24: killed the Owner's runtime on :8787
    "Stop-Process -Name python -Force",
    "Get-Process node | Stop-Process",
    "pkill -f vite",
    "python -m pytest -q; git push origin main",  # 2026-10-31: pushed although a test failed
    "bash rebase.sh sai-300 && git push --force-with-lease origin HEAD:sai-300-world-graph-fixtures",  # 2026-11-08
    "git push origin main:main 2>&1 | tail -1",
    'bash -c "git fetch && git push origin main:main"',
    "bash <<'EOF'\ngit fetch\ngit push origin main:main\nEOF",
    'Stop-Process -Name "python"',
]

ALLOWED = [
    "taskkill /PID 4242 /T /F",
    "Stop-Process -Id 4242",
    "git push origin main:main",
    "cd /c/Users/x/Sai && git push origin main:main",
    "git -C ../wt push origin sai-1:sai-1",
    "git log --oneline -3 && git status --short",
    "grep -n 'git push' AGENTS.md",
    "ps aux",
    "cat > notes.md <<'EOF'\nRun the tests; then git push origin main:main.\nNever taskkill /IM python.exe.\nEOF",
    "python - <<'EOF'\nmsg = 'check && git push'\nEOF\ngit status",
    'git commit -m "Run git push alone; never chain it"',
    'grep -rn "taskkill /IM" docs; echo done',
    "$msg = @'\nfetch; git push\n'@\nWrite-Output $msg",
]


@pytest.mark.parametrize("command", PAST_MISTAKES)
def test_past_mistakes_are_blocked(command: str) -> None:
    assert guard.verdict(command) is not None


@pytest.mark.parametrize("command", ALLOWED)
def test_ordinary_commands_run(command: str) -> None:
    assert guard.verdict(command) is None


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows only")
def test_worktree_remove_with_a_junction_is_blocked(tmp_path: Path) -> None:
    target = tmp_path / "real_node_modules"
    target.mkdir()
    worktree = tmp_path / "wt"
    (worktree / "ui").mkdir(parents=True)
    link = worktree / "ui" / "node_modules"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    try:
        assert guard.verdict(f"git worktree remove --force {worktree}") is not None
    finally:
        link.rmdir()
    assert target.exists()
    assert guard.verdict(f"git worktree remove --force {worktree}") is None


def test_hook_exit_code() -> None:
    script = str(ROOT / "scripts" / "agent_guard.py")
    blocked = subprocess.run(
        [sys.executable, script, "--hook"],
        check=False,
        input='{"tool_input": {"command": "taskkill /F /IM python.exe"}}',
        capture_output=True,
        text=True,
    )
    assert blocked.returncode == 2 and "PID" in blocked.stderr
    allowed = subprocess.run(
        [sys.executable, script, "--hook"],
        check=False,
        input='{"tool_input": {"command": "git status"}}',
        capture_output=True,
        text=True,
    )
    assert allowed.returncode == 0


def test_settings_hooks_run_without_shell_variables() -> None:
    # Cursor runs .claude/settings.json hooks through PowerShell, which leaves "$CLAUDE_PROJECT_DIR" empty (2026-12-17),
    # and a drive path breaks every other clone and worktree: the command finds the repository itself.
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    commands = [h["command"] for groups in settings["hooks"].values() for group in groups for h in group["hooks"]]
    assert commands and all("$" not in c and "%" not in c and ":/" not in c for c in commands)
    guard_hook = next(c for c in commands if "agent_guard.py" in c)
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "CURSOR_PROJECT_DIR")}
    hook = guard_hook.replace("python ", f'& "{sys.executable}" ' if os.name == "nt" else f'"{sys.executable}" ', 1)
    # Through a shell, as the editors run it: PowerShell is the one Cursor uses on Windows.
    shell = (
        ["powershell", "-NoProfile", "-Command", hook + "; exit $LASTEXITCODE"]
        if os.name == "nt"
        else ["sh", "-c", hook]
    )
    run = subprocess.run(
        shell,
        check=False,
        cwd=ROOT / "tests",
        env=env,
        input='{"tool_input": {"command": "taskkill /F /IM python.exe"}}',
        capture_output=True,
        text=True,
    )
    assert run.returncode == 2 and "PID" in run.stderr


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo, check=True, capture_output=True
        )

    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "SAI-1: base")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    # 2026-12-20: 7bf3dd3b landed on main with no ticket.
    git(
        "commit", "-q", "--allow-empty", "-m", "Library pages: essence layout, traceable conflicts, lighter source page"
    )
    return repo


PUSHES_TO_MAIN = ["git push origin main:main", "git push origin HEAD:main", "git push origin main", "git push"]


@pytest.mark.parametrize("command", PUSHES_TO_MAIN)
def test_push_to_main_without_a_ticket_is_blocked(tmp_path: Path, command: str) -> None:
    repo = _repo(tmp_path)
    message = guard.verdict(command, str(repo))
    assert message is not None and "Library pages" in message and "SAI-<n>" in message
    assert guard.verdict(f"git -C repo {command.removeprefix('git ')}", str(tmp_path)) is not None


def test_push_to_main_with_a_ticket_runs(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "commit",
            "-q",
            "--amend",
            "--allow-empty",
            "-m",
            "SAI-694: library pages",
        ],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    for command in PUSHES_TO_MAIN:
        assert guard.verdict(command, str(repo)) is None


def test_push_to_another_branch_runs(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    assert guard.verdict("git push origin main:sai-694-library", str(repo)) is None
    assert guard.verdict("git push origin :main", str(repo)) is None
    assert guard.verdict("git push origin main:main", str(tmp_path / "not-a-repo")) is None

"""scripts/agent_guard.py blocks the commands that went wrong before and lets ordinary ones run."""

from __future__ import annotations

import importlib.util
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
    # Data that mentions a blocked command: heredoc bodies, here-strings and quoted text.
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
        link.rmdir()  # removes the junction only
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

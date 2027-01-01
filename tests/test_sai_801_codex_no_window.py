"""A Sai without a console, such as the desktop app, starts the Codex CLI without a window on the screen."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from sai.models.model_catalog import CatalogError
from sai.models.providers import codex_cli
from sai.models.providers.codex_cli import CodexCliProvider, LoginState

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="only Windows opens a console for a program")


def test_every_start_of_the_cli_is_hidden_and_the_login_still_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake, seen = tmp_path / "fake.py", tmp_path / "seen"
    fake.write_text(
        "import ctypes, sys, time\n"
        f"open({str(seen)!r}, 'a').write(' '.join(sys.argv[1:2]) + str(ctypes.windll.kernel32.GetConsoleWindow()) + '\\n')\n"
        "if sys.argv[1:] == ['login', 'status']: print('Logged in using ChatGPT')\n"
        "if sys.argv[1:2] == ['exec']: time.sleep(30)\n",
        encoding="utf-8",
    )
    command = tmp_path / "codex.cmd"
    command.write_text(f'@"{sys.executable}" "{fake}" %*\r\n', encoding="utf-8")
    monkeypatch.setenv("SAI_CODEX_BIN", str(command))
    started: list[tuple[str, int]] = []

    class Popen(subprocess.Popen[bytes]):
        def __init__(self, args: Any, **kwargs: Any) -> None:
            started.append((" ".join(args), kwargs.get("creationflags", 0)))
            super().__init__(args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", Popen)
    provider = CodexCliProvider()
    assert provider.start_login() == "started" and provider._login_proc is not None
    assert provider._login_proc.wait(timeout=30) == 0
    assert provider.login_state(refresh=True) is LoginState.SIGNED_IN
    assert provider.generate("x", timeout=2).error_code == "TIMEOUT"
    with pytest.raises(CatalogError):
        provider.list_models()
    provider.logout()
    codex_cli._ask_windows_for_desktop_codex()
    what = [line for line, _flags in started]
    for part in ("login", "login status", "exec", "debug models", "logout", "taskkill", "powershell"):
        assert any(part in line for line in what), part
    assert [line for line, flags in started if not flags & codex_cli.NO_WINDOW] == []
    assert {line[-1] for line in seen.read_text(encoding="utf-8").splitlines()} == {"0"}

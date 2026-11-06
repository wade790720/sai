"""The Codex model picker lists what `codex debug models` reports.
A fake `codex` program stands in for the CLI: no model is called, no login is read."""
from __future__ import annotations

import json
import os
import stat
import sys

from sai.models.model_catalog import ModelCatalog
from sai.models.providers.codex_cli import CodexCliProvider

MODELS = {"models": [
    {"slug": "gpt-6.1-sol", "visibility": "list"},
    {"slug": "gpt-reserve", "visibility": "hide"},
    {"slug": "gpt-6-luna", "visibility": "list"},
    {"slug": "codex-auto-review", "visibility": "hide"},
    {"slug": "gpt-5.6-luna", "visibility": "list"},
]}


def fake_codex(tmp_path, body: str) -> str:
    script = tmp_path / "fake_codex.py"
    script.write_text(body, encoding="utf-8")
    if os.name == "nt":
        exe = tmp_path / "fake_codex.cmd"
        exe.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        exe = tmp_path / "fake_codex"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    return str(exe)


def test_only_listed_models_in_codex_order(tmp_path):
    exe = fake_codex(tmp_path, f"import sys\nassert sys.argv[1:] == ['debug', 'models']\nprint({json.dumps(json.dumps(MODELS))})\n")
    view = ModelCatalog().view("codex_subscription", CodexCliProvider(command=exe), ["fallback-model"])
    assert view["source"] == "live"
    assert view["models"] == ["gpt-6.1-sol", "gpt-6-luna", "gpt-5.6-luna"]
    assert view["current_listed"] is None  # "" = Codex 預設, not a retired model


def test_cli_failure_falls_back_to_known_models(tmp_path):
    exe = fake_codex(tmp_path, "import sys\nprint('boom', file=sys.stderr)\nsys.exit(2)\n")
    view = ModelCatalog().view("codex_subscription", CodexCliProvider(command=exe), ["fallback-model"])
    assert view["source"] == "config"
    assert view["models"] == ["fallback-model"]
    assert view["error"] == "BAD_RESPONSE"

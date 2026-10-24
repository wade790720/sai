"""SaaS readiness (F.3 #4): no hardcoded machine path. Without SAI_ROOT the
root is the checkout that holds the sai package."""

from __future__ import annotations

from pathlib import Path

import sai
from sai import paths

REPO = Path(sai.__file__).resolve().parent.parent


def test_default_root_is_the_checkout(monkeypatch):
    monkeypatch.delenv("SAI_ROOT", raising=False)
    assert paths.get_sai_root() == REPO
    assert paths.DEFAULT_SAI_ROOT == REPO
    assert paths.get_data_dir() == REPO / "data"


def test_env_root_still_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("SAI_ROOT", str(tmp_path))
    assert paths.get_sai_root() == tmp_path.resolve()


def test_no_user_path_in_sources():
    for rel in ("sai/paths.py", "config/sai.yaml", ".env.example"):
        assert "Wade_TPE" not in (REPO / rel).read_text(encoding="utf-8"), rel

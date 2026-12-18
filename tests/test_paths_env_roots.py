"""The write guard follows SAI_ROOT in .env and .env.local: a changed, new or
removed file takes effect on the next write, and an unchanged file is parsed once."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import dotenv
import pytest

from sai import paths


@pytest.fixture()
def checkout(monkeypatch, tmp_path: Path) -> Path:
    root = tmp_path / "checkout"
    root.mkdir()
    monkeypatch.setattr(paths, "DEFAULT_SAI_ROOT", root)
    return root


def _blocked(root: Path) -> bool:
    try:
        paths.refuse_real_data_write(root / "data" / "memory.json")
    except paths.RealDataWriteBlocked:
        return True
    return False


def test_a_new_sai_root_in_env_local_is_guarded_on_the_next_write(checkout: Path, tmp_path: Path) -> None:
    first, second = tmp_path / "first", tmp_path / "second-root"
    (checkout / ".env.local").write_text(f"SAI_ROOT={first}\n", encoding="utf-8")
    assert _blocked(first) and not _blocked(second)

    (checkout / ".env.local").write_text(f"SAI_ROOT={second}\n", encoding="utf-8")
    assert _blocked(second) and not _blocked(first)


def test_a_same_size_edit_with_the_same_mtime_is_seen(checkout: Path, tmp_path: Path) -> None:
    env = checkout / ".env.local"
    env.write_text(f"SAI_ROOT={tmp_path / 'root-a'}\n", encoding="utf-8")
    assert _blocked(tmp_path / "root-a")
    before = env.stat().st_mtime_ns

    env.write_text(f"SAI_ROOT={tmp_path / 'root-b'}\n", encoding="utf-8")
    os.utime(env, ns=(before, before))
    assert _blocked(tmp_path / "root-b") and not _blocked(tmp_path / "root-a")


def test_an_env_file_that_appears_or_disappears_takes_effect(checkout: Path, tmp_path: Path) -> None:
    root = tmp_path / "from-dotenv"
    assert not _blocked(root)

    (checkout / ".env").write_text(f"SAI_ROOT={root}\n", encoding="utf-8")
    assert _blocked(root)

    (checkout / ".env").unlink()
    assert not _blocked(root)


def test_unchanged_env_files_are_parsed_once(checkout: Path, tmp_path: Path, monkeypatch) -> None:
    (checkout / ".env").write_text(f"SAI_ROOT={tmp_path / 'a'}\n", encoding="utf-8")
    (checkout / ".env.local").write_text(f"SAI_ROOT={tmp_path / 'b'}\n", encoding="utf-8")
    parse = dotenv.dotenv_values
    calls: list[object] = []

    def counting(*args: Any, **kwargs: Any) -> dict[str, str | None]:
        calls.append(args)
        return parse(*args, **kwargs)

    monkeypatch.setattr(dotenv, "dotenv_values", counting)
    for _ in range(100):
        assert _blocked(tmp_path / "a") and _blocked(tmp_path / "b")
    assert len(calls) == 2

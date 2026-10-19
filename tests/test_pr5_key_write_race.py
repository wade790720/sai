"""Concurrent key saves must preserve both synthetic updates, never shared temp files."""
import threading

import pytest

from sai.models import secrets


def test_concurrent_key_saves_are_serialized(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets, "_project_root", lambda: tmp_path)
    monkeypatch.setattr(secrets, "load_dotenv_once", lambda **kw: None)
    monkeypatch.setenv("PR5_SYNTHETIC_A", "")
    monkeypatch.setenv("PR5_SYNTHETIC_B", "")
    entered, release, second_started, second_done = (threading.Event() for _ in range(4))
    real_replace = secrets.os.replace
    errors = []

    def held_replace(src, dst):
        if threading.current_thread().name == "first-key-save":
            entered.set()
            assert release.wait(5)
        return real_replace(src, dst)

    monkeypatch.setattr(secrets.os, "replace", held_replace)

    def write(key, value, second=False):
        try:
            if second:
                second_started.set()
            secrets.upsert_env_local(key, value)
        except Exception as exc:
            errors.append(type(exc).__name__)
        finally:
            if second:
                second_done.set()

    first = threading.Thread(target=write, args=("PR5_SYNTHETIC_A", "synthetic-a"), name="first-key-save")
    second = threading.Thread(target=write, args=("PR5_SYNTHETIC_B", "synthetic-b", True))
    first.start()
    try:
        assert entered.wait(3)
        second.start()
        assert second_started.wait(3)
        assert not second_done.wait(0.2), "second save raced the first read/replace transaction"
    finally:
        release.set()
        first.join(5)
        if second.ident is not None:
            second.join(5)
    assert not first.is_alive() and not second.is_alive()
    assert errors == []
    lines = (tmp_path / ".env.local").read_text("utf-8").splitlines()
    assert "PR5_SYNTHETIC_A=synthetic-a" in lines
    assert "PR5_SYNTHETIC_B=synthetic-b" in lines
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_file()) == [".env.local"]


def test_failed_key_replace_preserves_file_and_env_and_cleans_temp(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets, "_project_root", lambda: tmp_path)
    monkeypatch.setattr(secrets, "load_dotenv_once", lambda **kw: None)
    monkeypatch.setenv("PR5_SYNTHETIC_A", "synthetic-old")
    path = tmp_path / ".env.local"
    path.write_text("PR5_SYNTHETIC_A=synthetic-old\n", "utf-8")

    def failed_replace(src, dst):
        raise OSError("synthetic disk failure")

    monkeypatch.setattr(secrets.os, "replace", failed_replace)
    with pytest.raises(OSError, match="synthetic disk failure"):
        secrets.upsert_env_local("PR5_SYNTHETIC_A", "synthetic-new")
    assert path.read_text("utf-8") == "PR5_SYNTHETIC_A=synthetic-old\n"
    assert secrets.os.environ["PR5_SYNTHETIC_A"] == "synthetic-old"
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_file()) == [".env.local"]

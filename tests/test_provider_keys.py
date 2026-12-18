"""RUNTIME-KEYS-001: local provider key Settings seam."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sai.models import provider_keys, secrets
from sai.models.provider_keys import list_key_status, save_keys
from sai.models.secrets import get_api_key, scrub_secrets, upsert_env_local


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(secrets, "_project_root", lambda: tmp_path)
    monkeypatch.setattr(provider_keys, "upsert_env_local", secrets.upsert_env_local)
    secrets.reset_dotenv_cache_for_tests()
    for env in (
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "MOONSHOT_API_KEY",
        "GROQ_API_KEY",
        "KIMI_API_KEY",
        "DASHSCOPE_API_KEY",
        "QWEN_API_KEY",
        "QWEN_MODEL",
        "KIMI_MODEL",
        "GROQ_MODEL",
        "ANTHROPIC_MODEL",
        "OPENAI_MODEL",
    ):
        monkeypatch.delenv(env, raising=False)
    yield tmp_path
    secrets.reset_dotenv_cache_for_tests()


def test_upsert_env_local_writes_gitignore_file(isolated_env: Path, monkeypatch: pytest.MonkeyPatch):
    path = upsert_env_local("OPENAI_API_KEY", "sk-test-openai-secret-value")
    assert path == isolated_env / ".env.local"
    text = path.read_text(encoding="utf-8")
    assert "OPENAI_API_KEY=sk-test-openai-secret-value" in text
    assert get_api_key("OPENAI_API_KEY") == "sk-test-openai-secret-value"


def test_save_keys_allowlist_and_status_hint(isolated_env: Path, monkeypatch: pytest.MonkeyPatch):
    result = save_keys(
        {
            "openai": "sk-test-openai-abcdefgh",
            "kimi": "ms-kimi-test-key-zzzz",
            "unknown_slot": "should-ignore",
            "anthropic": "",
        }
    )
    assert "openai" in result["written"]
    assert "kimi" in result["written"]
    assert "anthropic" in result["skipped"]
    assert "unknown_slot" in result["unknown"]

    status = {p["id"]: p for p in list_key_status()}
    assert status["openai"]["configured"] is True
    assert status["openai"]["hint"] == "···efgh"
    assert status["anthropic"]["configured"] is False

    dumped = json.dumps(scrub_secrets(result))
    assert "sk-test-openai-abcdefgh" not in dumped
    assert "ms-kimi-test-key-zzzz" not in dumped


def test_router_loads_kimi_groq_qwen(isolated_env: Path, monkeypatch: pytest.MonkeyPatch):
    upsert_env_local("MOONSHOT_API_KEY", "ms-kimi-router-test-aaaa")
    upsert_env_local("GROQ_API_KEY", "gsk_llama_router_test_bbbb")
    upsert_env_local("DASHSCOPE_API_KEY", "sk-qwen-router-test-cccc")
    from sai.models.routing import ModelRouter

    router = ModelRouter()
    assert "kimi" in router.providers
    assert "groq" in router.providers
    assert "qwen" in router.providers
    assert router.providers["kimi"].configured() is True
    assert router.providers["groq"].configured() is True
    assert router.providers["qwen"].configured() is True
    assert router.providers["kimi"].model == "kimi-k3"
    assert router.providers["qwen"].model == "qwen3.8-max"


@pytest.mark.parametrize("lang", ["zh-TW", "en"])
def test_every_provider_has_a_screen_name(lang: str) -> None:
    common = Path(__file__).resolve().parents[1] / "ui" / "src" / "locales" / lang / "common.json"
    names = json.loads(common.read_text(encoding="utf-8"))["engine"]
    assert [p for p in provider_keys._ORDER if p not in names] == []

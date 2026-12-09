"""RUNTIME-SETTINGS-002.3: Runtime process vs connection clarity.

No paid calls. Pins the chat's unreachable copy, the connection updates in
fetchJson, and that provider health stays separate from browser→runtime
connection semantics.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui" / "src"
SETTINGS = UI / "features" / "settings"
LIB = UI / "lib"
LOCALES = UI / "locales"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_chat_copy_aligned():
    zh = _read(LOCALES / "zh-TW" / "home.json")
    en = _read(LOCALES / "en" / "home.json")
    # UIUX-FIX-COPY-001: say what went wrong and what to do; no "Runtime" in zh-TW.
    assert "連不上 Sai。請確認 Sai 已啟動，再試一次。" in zh
    assert "Sai 正在執行，但這個頁面連不上它。請重新整理頁面。" in zh
    assert "Runtime" not in zh.split('"error"')[1].split("}")[0]
    assert "Can't reach Sai" in en
    # V4-M1: SaiHome's conversation logic moved unchanged into useConversation.ts.
    home = _read(UI / "features" / "home" / "useConversation.ts")
    assert "runtimeUnreachableCopy" in home
    assert "unreachableRunning" in home


def test_fetch_json_updates_connection_on_network_failure():
    api = _read(LIB / "runtimeApi.ts")
    assert "noteRuntimeReachable" in api
    assert "noteRuntimeUnreachable" in api
    assert "noteRuntimeReachable()" in api


def test_provider_health_vocabulary_untouched():
    lang = _read(SETTINGS / "statusLanguage.ts")
    assert "AVAILABLE" in lang
    assert "可用" in lang
    assert "已連線" not in lang
    assert "程序執行中" not in lang


def test_connection_error_message_exists():
    mod = _read(LIB / "runtimeConnection.ts")
    assert "connectionErrorMessage" in mod

"""RUNTIME-SETTINGS-002.3 — Runtime process vs connection clarity.

No paid calls. Pins human labels and that provider health stays separate
from browser→runtime connection semantics.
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


def test_process_and_connection_labels():
    mod = _read(LIB / "runtimeConnection.ts")
    assert "程序執行中" in mod
    assert "程序已停止" in mod
    assert "無法確認程序狀態" in mod
    assert "已連線" in mod
    assert "連線不穩定" in mod
    assert "無法連線" in mod
    assert "尚未確認連線" in mod
    assert "正在重新連線" in mod


def test_settings_shows_split_runtime_block():
    ctrl = _read(SETTINGS / "RuntimeControl.tsx")
    assert "Sai Runtime" in ctrl
    assert "processLabel" in ctrl
    assert "connectionLabel" in ctrl
    assert "Sai · 執行中" not in ctrl
    assert "beginReconnect" in ctrl
    assert "runtimeStatus" in ctrl
    assert "noteProcessFromDevStatus" in ctrl


def test_restart_does_not_fake_connected():
    ctrl = _read(SETTINGS / "RuntimeControl.tsx")
    # Restart marks reconnecting, then probes — never sets CONNECTED directly.
    assert "beginReconnect()" in ctrl
    assert 'setHealth(data.ok ? \'up\'' not in ctrl
    assert "checkConnection" in ctrl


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
    # HTTP response (even error status) is still "reachable"
    assert "noteRuntimeReachable()" in api


def test_provider_health_vocabulary_untouched():
    lang = _read(SETTINGS / "statusLanguage.ts")
    assert "AVAILABLE" in lang
    assert "可用" in lang
    # Connection labels must not overwrite provider mapping
    assert "已連線" not in lang
    assert "程序執行中" not in lang


def test_derive_connection_state_helpers_exist():
    mod = _read(LIB / "runtimeConnection.ts")
    assert "deriveConnectionState" in mod
    assert "connectionErrorMessage" in mod
    assert "resetRuntimeReachabilityForTests" in mod

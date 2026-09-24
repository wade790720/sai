"""RUNTIME-SETTINGS-002.2 — Provider UX polish contracts.

No paid calls. Pins Qwen console URL, toggle wiring, select CSS, and
enable/disable persistence through the existing settings endpoint.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sai.models.provider_keys import PROVIDER_KEY_SLOTS, control_view
from sai.models.provider_settings import ProviderSettingsStore

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui" / "src" / "features" / "settings"
KEYS = ROOT / "sai" / "models" / "provider_keys.py"


def _read_ui(name: str) -> str:
    return (UI / name).read_text(encoding="utf-8")


def test_qwen_console_url_is_qwencloud_home():
    slot = next(s for s in PROVIDER_KEY_SLOTS if s.id == "qwen")
    assert slot.docs_url == "https://home.qwencloud.com/"
    assert "bailian.console.aliyun.com" not in KEYS.read_text(encoding="utf-8")
    ctrl = _read_ui("ProviderControl.tsx")
    assert 'rel="noopener noreferrer"' in ctrl
    assert "查看主控台" in ctrl
    # Link comes from credential.docs_url metadata, not a hard-coded Qwen URL in JSX.
    assert "home.qwencloud.com" not in ctrl


def test_model_select_arrow_css_centered():
    css = _read_ui("settings.css")
    assert "appearance: none" in css
    assert "padding-right: 36px" in css
    assert "background-position: right 12px center" in css
    assert ".sai-drawer__field select" in css


def test_toggle_calls_existing_settings_endpoint():
    ctrl = _read_ui("ProviderControl.tsx")
    assert "runtimeProviderSettings(card.id, { enabled })" in ctrl
    assert 'role="switch"' in ctrl
    assert "sai-engine-switch" in ctrl
    # Failure path restores previous visual state and surfaces an error.
    assert "setEnabled(previous)" in ctrl
    assert "setToggleErr" in ctrl
    assert "softError" in ctrl


def test_toggle_ui_reflects_saved_and_busy_state():
    ctrl = _read_ui("ProviderControl.tsx")
    assert "setEnabled(next)" in ctrl
    assert "card.enabled" in ctrl
    assert "disabled={busy}" in ctrl
    css = _read_ui("settings.css")
    assert ".sai-engine-switch.is-on" in css
    assert ".sai-engine-switch:focus-visible" in css


def test_engine_card_remains_keyboard_accessible():
    ctrl = _read_ui("ProviderControl.tsx")
    card = ctrl[ctrl.index("function EngineCard") : ctrl.index("function EngineDrawer")]
    assert 'type="button"' in card
    assert "aria-checked={enabled}" in card
    assert "aria-label" in card
    assert "onOpen" in card


def test_model_selector_still_in_drawer():
    ctrl = _read_ui("ProviderControl.tsx")
    drawer = ctrl[ctrl.index("function EngineDrawer") : ctrl.index("function UsageBlock")]
    assert "模型" in drawer
    # RUNTIME-SETTINGS-MODELS-002: the OS-drawn <select> became ModelPicker.
    assert "<ModelPicker" in drawer
    assert "runtimeProviderSettings" in ctrl


def test_settings_store_enable_disable_roundtrip(tmp_path: Path):
    store = ProviderSettingsStore(tmp_path / "providers.json")
    store.update("qwen", enabled=False)
    assert store.get("qwen")["enabled"] is False
    store.update("qwen", enabled=True)
    assert store.get("qwen")["enabled"] is True
    raw = json.loads((tmp_path / "providers.json").read_text(encoding="utf-8"))
    assert raw["providers"]["qwen"]["enabled"] is True


def test_control_view_enabled_follows_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Toggle persistence is the RUNTIME-SETTINGS-002 store — not a second path."""
    from tests.test_runtime_settings_002 import _router

    store = ProviderSettingsStore(tmp_path / "providers.json")
    router = _router(monkeypatch, settings=store)
    view = control_view(router)
    qwen = next(c for c in view["providers"] if c["id"] == "qwen")
    assert qwen["enabled"] is True
    assert qwen["credential"]["docs_url"] == "https://home.qwencloud.com/"

    router.settings.update("qwen", enabled=False)
    view = control_view(router)
    qwen = next(c for c in view["providers"] if c["id"] == "qwen")
    assert qwen["enabled"] is False

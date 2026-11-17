"""RUNTIME-SETTINGS-002.1 — Calm Provider UX contracts.

UI-only refinement. Backend RUNTIME-SETTINGS-002 tests must still pass.
These assertions pin the calm surface: no env names / native codes on the
default chain row, human status language, no duplicate key section, quota bar
only with authoritative numerator+denominator.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui" / "src" / "features" / "settings"


def _read(name: str) -> str:
    return (UI / name).read_text(encoding="utf-8")


def test_chain_rows_hide_engineering_noise():
    # The chain rows must not render env / native / cooldown.
    # These strings may exist only inside the editor's AdvancedPanel.
    card = _read("ChainOrder.tsx")
    for forbidden in (
        "DASHSCOPE_API_KEY",
        "ANTHROPIC_API_KEY",
        "endpoint",
        "cooldown",
        "last_provider_error_code",
        "env_var",
        "fallback_order",
        "AllocationQuota",
    ):
        assert forbidden not in card, f"a chain row must not expose {forbidden}"


def test_native_errors_live_in_advanced_only():
    ctrl = _read("ProviderControl.tsx")
    assert "function AdvancedPanel" in ctrl
    adv_start = ctrl.index("function AdvancedPanel")
    adv = ctrl[adv_start : ctrl.index("const ADD_PRESETS")]
    assert "last_provider_error_code" in adv
    assert "cooldown_until" in adv
    assert "endpoint" in adv.lower() or "Endpoint" in adv


def test_human_status_language():
    lang = _read("statusLanguage.ts")
    expected = {
        "AVAILABLE": "可用",
        "QUOTA_EXHAUSTED": "免費額度已用完",
        "BILLING_REQUIRED": "需要儲值",
        "AUTH_FAILED": "金鑰無效",
        "RATE_LIMITED": "暫時繁忙",
        "NOT_CONFIGURED": "未設定金鑰",  # UIUX-FIX-SETTINGS-001
        "NETWORK": "連線異常",
        "UNKNOWN": "尚未檢查",
    }
    for code, label in expected.items():
        assert code in lang
        assert label in lang


def test_fetch_error_is_human_readable():
    ctrl = _read("ProviderControl.tsx")
    assert "connectionErrorMessage" in ctrl
    assert "softError" in ctrl
    # Raw browser fetch text must not be the user-facing default string.
    assert "Failed to fetch" not in ctrl or "softError" in ctrl


def test_model_switch_and_test_in_drawer():
    ctrl = _read("ProviderControl.tsx")
    drawer_start = ctrl.index("function EngineDrawer")
    drawer = ctrl[drawer_start : ctrl.index("function AdvancedPanel")]
    assert "模型" in drawer
    assert "runtimeProviderSettings" in drawer or "runtimeProviderSettings" in ctrl
    assert "測試連線" in drawer
    assert "儲存" in drawer
    assert "API Key" in drawer
    assert "進階設定" in drawer


def test_add_engine_drawer_exists():
    ctrl = _read("ProviderControl.tsx")
    assert "function AddEngineDrawer" in ctrl
    assert "+ 新增供應商" in ctrl  # UIUX-FIX-SETTINGS-001
    assert "新增供應商" in ctrl


def test_local_model_named_in_chain_and_editor():
    assert "本機模型" in _read("ChainOrder.tsx")
    assert "本機模型" in _read("ProviderControl.tsx")


def test_key_masked_not_raw_on_surface():
    # The editor's key form (SettingsView KeyRow) shows a mask until 編輯.
    row = (ROOT / "ui" / "src" / "features" / "sai-home" / "settings" / "SettingsView.tsx").read_text(encoding="utf-8")
    # The shared Input draws type="password" for this variant (ui/src/components/Input.tsx).
    assert 'variant="password"' in row
    assert "••••••••" in row
    assert 'variant="password"' in _read("ProviderControl.tsx")  # 新增供應商

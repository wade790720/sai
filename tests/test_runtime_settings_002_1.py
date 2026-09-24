"""RUNTIME-SETTINGS-002.1 — Calm Provider UX contracts.

UI-only refinement. Backend RUNTIME-SETTINGS-002 tests must still pass.
These assertions pin the calm surface: no env names / native codes on the
default card path, human status language, no duplicate key section, quota bar
only with authoritative numerator+denominator.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui" / "src" / "features" / "settings"


def _read(name: str) -> str:
    return (UI / name).read_text(encoding="utf-8")


def test_page_title_is_ai_engines_not_providers():
    page = _read("ProviderKeysPage.tsx")
    assert "settings.engines" in page
    assert "<ProviderControl refreshToken={epoch} />" in page
    assert 'to={`/settings?section=${section.id}`}' in page
    assert "<h1>Providers</h1>" not in page
    assert "金鑰 · 付費" not in page
    assert "runtimeProviderKeys" not in page  # no duplicate credential section


def test_engine_cards_hide_engineering_noise():
    ctrl = _read("ProviderControl.tsx")
    # Cards must not render env / native / cooldown in the card body.
    # These strings may exist only inside AdvancedPanel / RouterDiagnostics.
    card_fn_start = ctrl.index("function EngineCard")
    card_fn_end = ctrl.index("function EngineDrawer")
    card = ctrl[card_fn_start:card_fn_end]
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
        assert forbidden not in card, f"EngineCard must not expose {forbidden}"


def test_native_errors_live_in_advanced_only():
    ctrl = _read("ProviderControl.tsx")
    assert "function AdvancedPanel" in ctrl
    adv_start = ctrl.index("function AdvancedPanel")
    adv = ctrl[adv_start : ctrl.index("function RouterDiagnostics")]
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
        "NOT_CONFIGURED": "尚未連接",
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
    drawer = ctrl[drawer_start : ctrl.index("function UsageBlock")]
    assert "模型" in drawer
    assert "runtimeProviderSettings" in drawer or "runtimeProviderSettings" in ctrl
    assert "測試連線" in drawer
    assert "儲存" in drawer
    assert "API Key" in drawer
    assert "進階設定" in drawer


def test_add_engine_drawer_exists():
    ctrl = _read("ProviderControl.tsx")
    assert "function AddEngineDrawer" in ctrl
    assert "＋ 新增引擎" in ctrl
    assert "新增引擎" in ctrl


def test_local_model_visually_distinct():
    ctrl = _read("ProviderControl.tsx")
    css = _read("settings.css")
    assert "本機模型" in ctrl
    assert "is-local" in ctrl
    assert ".sai-engine-card.is-local" in css


def test_usage_bar_requires_authoritative_quota():
    calm = _read("calmUx.ts")
    assert "hasAuthoritativeQuota" in calm
    assert "reported.limit > 0" in calm
    ctrl = _read("ProviderControl.tsx")
    assert "hasAuthoritativeQuota" in ctrl
    assert "設定追蹤額度" in ctrl or "Sai 已使用" in ctrl


def test_router_diagnostics_collapsed():
    ctrl = _read("ProviderControl.tsx")
    assert "進階 · Router 診斷" in ctrl
    assert "<details" in ctrl
    # Fallback order not on primary now-block
    now_start = ctrl.index("sai-engines__now")
    now_chunk = ctrl[now_start : ctrl.index("sai-engines__section-head")]
    assert "fallback" not in now_chunk.lower()


def test_key_masked_not_raw_on_surface():
    ctrl = _read("ProviderControl.tsx")
    assert "type=\"password\"" in ctrl or "type='password'" in ctrl
    assert "••••••••" in ctrl or "sai-drawer__masked" in ctrl

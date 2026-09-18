"""RUNTIME-SETTINGS-002.4 — SAI_TRACKED usage progress (no paid calls)."""

from __future__ import annotations

from pathlib import Path

from sai.models.provider_keys import control_view
from sai.models.provider_settings import ProviderSettingsStore
from sai.models.usage import UsageLedger, estimate_sai_tracked, row_consumption


def test_no_total_means_no_tracked_estimate():
    assert estimate_sai_tracked(total=0, baseline_used=10, observed_since_baseline=5)["total"] == 0


def test_estimate_formula_and_clamp():
    e = estimate_sai_tracked(total=1_000_000, baseline_used=146_100, observed_since_baseline=900)
    assert e["source"] == "SAI_TRACKED"
    assert e["estimated_used"] == 147_000
    assert e["estimated_remaining"] == 1_000_000 - 147_000
    assert 0 <= e["percent_remaining"] <= 100
    over = estimate_sai_tracked(total=100, baseline_used=90, observed_since_baseline=50)
    assert over["exhausted"] is True
    assert over["percent_remaining"] == 0.0
    assert over["estimated_remaining"] == -40


def test_observations_before_baseline_not_double_counted():
    ledger = UsageLedger()
    ledger._rows = [
        {
            "at": "2026-09-01T00:00:00+00:00",
            "provider": "qwen",
            "model": "qwen-plus-latest",
            "input_tokens": 100_000,
            "output_tokens": 0,
            "cached_tokens": 0,
        },
        {
            "at": "2026-09-18T12:00:00+00:00",
            "provider": "qwen",
            "model": "qwen-plus-latest",
            "input_tokens": 50,
            "output_tokens": 10,
            "cached_tokens": 0,
        },
    ]
    since = ledger.tokens_since("qwen", "qwen-plus-latest", "2026-09-18T11:00:00+00:00")
    assert since == 60
    # Pre-baseline 100k must not appear in since
    e = estimate_sai_tracked(total=1_000_000, baseline_used=146_100, observed_since_baseline=since)
    assert e["estimated_used"] == 146_160


def test_row_consumption_prefers_total_and_does_not_double_count_cached():
    # Qwen/OpenAI-compatible: cached is a subset of input — must not add again.
    assert (
        row_consumption(
            {"input_tokens": 10_000, "output_tokens": 1_000, "cached_tokens": 8_000}
        )
        == 11_000
    )
    # Prefer provider total_tokens when present.
    assert (
        row_consumption(
            {
                "input_tokens": 10_000,
                "output_tokens": 1_000,
                "cached_tokens": 8_000,
                "total_tokens": 11_000,
            }
        )
        == 11_000
    )
    assert (
        row_consumption(
            {
                "input_tokens": 5,
                "output_tokens": 2,
                "cached_tokens": 99,
                "total_tokens": 7,
            }
        )
        == 7
    )
    # Fallback = input + output; cached still stored separately on the row.
    row = {"input_tokens": 3, "output_tokens": 2, "cached_tokens": 1}
    assert row_consumption(row) == 5
    assert row["cached_tokens"] == 1


def test_record_keeps_cached_and_stores_total_when_present(tmp_path: Path):
    from sai.models.usage import UsageLedger

    ledger = UsageLedger(tmp_path / "observed.jsonl")
    ledger.record(
        "qwen",
        "qwen-plus-latest",
        {
            "prompt_tokens": 10_000,
            "completion_tokens": 1_000,
            "total_tokens": 11_000,
            "prompt_tokens_details": {"cached_tokens": 8_000},
        },
    )
    row = ledger._rows[-1]
    assert row["input_tokens"] == 10_000
    assert row["output_tokens"] == 1_000
    assert row["cached_tokens"] == 8_000
    assert row["total_tokens"] == 11_000
    assert ledger.tokens_since("qwen", "qwen-plus-latest", None) == 11_000


def test_quota_per_model_and_recalibration(tmp_path: Path):
    store = ProviderSettingsStore(tmp_path / "providers.json")
    a = store.update_quota(
        "qwen",
        "qwen-plus-latest",
        total=1_000_000,
        baseline_used=146_100,
        expiration="2026-10-15",
    )
    assert a is not None and a["source"] == "SAI_TRACKED"
    assert "api_key" not in a and "DASHSCOPE" not in str(a)
    store.update_quota("qwen", "qwen-plus", total=500_000, baseline_used=10)
    assert store.get_quota("qwen", "qwen-plus-latest")["total"] == 1_000_000
    assert store.get_quota("qwen", "qwen-plus")["total"] == 500_000
    # Recalibrate latest
    b = store.update_quota(
        "qwen", "qwen-plus-latest", total=1_000_000, baseline_used=200_000, expiration="2026-10-15"
    )
    assert b["baseline_used"] == 200_000
    assert b["baseline_at"] >= a["baseline_at"]


def test_control_view_tracked_and_provider_reported_distinct(monkeypatch, tmp_path: Path):
    from tests.test_runtime_settings_002 import _router

    store = ProviderSettingsStore(tmp_path / "providers.json")
    store.update("qwen", model="qwen-plus-latest")
    store.update_quota("qwen", "qwen-plus-latest", total=1_000_000, baseline_used=100)
    store.update_quota("qwen", "qwen-plus", total=2_000_000, baseline_used=0)
    ledger = UsageLedger()
    ledger._rows = [
        {
            "at": "2099-01-01T00:00:00+00:00",
            "provider": "qwen",
            "model": "qwen-plus-latest",
            "input_tokens": 40,
            "output_tokens": 10,
            "cached_tokens": 0,
        }
    ]
    router = _router(monkeypatch, settings=store, usage=ledger, qwen_model="qwen-plus-latest")
    # Force ledger onto router (constructor may wrap path)
    router.usage = ledger
    view = control_view(router)
    qwen = next(c for c in view["providers"] if c["id"] == "qwen")
    assert qwen["usage_provider_reported"] is None
    assert qwen["usage_tracked"]["source"] == "SAI_TRACKED"
    assert qwen["usage_tracked"]["estimated_used"] == 150
    assert "qwen-plus" in qwen["usage_tracked_models"]
    assert qwen["usage_tracked_models"]["qwen-plus"]["total"] == 2_000_000
    # No credentials in payload
    blob = str(qwen)
    assert "sk-" not in blob
    assert "DASHSCOPE_API_KEY" not in blob or qwen["credential"]["env"] == "DASHSCOPE_API_KEY"


def test_ui_marks_sai_tracked_and_no_bar_without_total():
    ui = (
        Path(__file__).resolve().parents[1]
        / "ui"
        / "src"
        / "features"
        / "settings"
        / "ProviderControl.tsx"
    ).read_text(encoding="utf-8")
    assert 'data-usage-source={source}' in ui or 'data-usage-source=' in ui
    assert "SAI_TRACKED" in ui
    assert "設定追蹤額度" in ui
    assert "重新校準" in ui
    assert "Sai 追蹤" in ui

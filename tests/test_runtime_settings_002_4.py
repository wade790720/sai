"""RUNTIME-SETTINGS-002.4 — observed usage rows, and settings files that still hold a quota baseline."""

from __future__ import annotations

import json
from pathlib import Path

from sai.models.provider_keys import control_view
from sai.models.provider_settings import ProviderSettingsStore
from sai.models.usage import UsageLedger
from tests.test_model_chain_001 import ask, router

# What an older version wrote under providers.<name>.quotas. Nothing reads it now.
OLD_SETTINGS = {
    "workspace_id": "workspace.local-default",
    "providers": {
        "qwen": {
            "model": "qwen-a",
            "enabled": True,
            "quotas": {
                "qwen-a": {
                    "source": "SAI_TRACKED",
                    "label": "免費額度",
                    "total": 1000,
                    "baseline_used": 1000,
                    "baseline_at": "2026-10-25T00:00:00+00:00",
                    "expiration": "2026-10-26",
                    "window": "allocation",
                },
                "qwen-b": "not a record",
            },
        }
    },
}


def test_record_keeps_cached_and_stores_total_when_present(tmp_path: Path):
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


def test_a_settings_file_with_an_old_quota_baseline_loads_and_routes(tmp_path: Path):
    path = tmp_path / "providers.json"
    path.write_text(json.dumps(OLD_SETTINGS, ensure_ascii=False, indent=2), encoding="utf-8")
    before = path.read_bytes()

    r = router(settings=ProviderSettingsStore(path))
    res = ask(r)
    # Used up and past its date in the old entry, and still called: only the provider's answer counts.
    assert r.providers["qwen"].calls == ["qwen-a"]
    assert (res.status, res.model) == ("ok", "qwen-a")
    assert "model_switches" not in res.metadata

    card = next(c for c in control_view(r)["providers"] if c["id"] == "qwen")
    assert card["model"] == "qwen-a" and card["chain_next"]["model"] == "qwen-a"
    assert "usage_tracked" not in card and "usage_tracked_models" not in card
    assert path.read_bytes() == before  # loading and routing do not touch the person's file


def test_a_real_quota_refusal_on_an_old_allocation_entry_cools_down_30_minutes(tmp_path: Path):
    path = tmp_path / "providers.json"
    path.write_text(json.dumps(OLD_SETTINGS), encoding="utf-8")
    now = [1_000_000.0]
    r = router({"qwen": {"qwen-a": "QUOTA_EXHAUSTED"}}, settings=ProviderSettingsStore(path), clock=lambda: now[0])
    res = ask(r)
    assert r.providers["qwen"].calls == ["qwen-a", "qwen-b"] and res.model == "qwen-b"
    assert res.metadata["model_switches"][0]["reason"] == "QUOTA_EXHAUSTED"
    assert r.health.get("qwen", "qwen-a").cooldown_until == now[0] + 30 * 60


def test_a_later_save_keeps_the_old_quota_entries(tmp_path: Path):
    path = tmp_path / "providers.json"
    path.write_text(json.dumps(OLD_SETTINGS), encoding="utf-8")
    ProviderSettingsStore(path).update("qwen", model="qwen-b")
    saved = json.loads(path.read_text(encoding="utf-8"))["providers"]["qwen"]
    assert saved["model"] == "qwen-b"
    assert saved["quotas"] == OLD_SETTINGS["providers"]["qwen"]["quotas"]

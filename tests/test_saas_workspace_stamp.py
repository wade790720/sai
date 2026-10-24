"""SaaS readiness (F.3): the three GLOBAL stores stamp every write with the
Workspace that made it. Rows from before stamping read as the local Workspace
and the old file is never rewritten."""

from __future__ import annotations

import json

from sai.models.provider_settings import ProviderSettingsStore
from sai.models.usage import UsageLedger
from sai.runtime.search import SearchBudget
from sai.vocabulary import DEFAULT_WORKSPACE_ID

WS = "workspace.tenant-a"


def test_usage_ledger_stamps_and_reads_old_rows_as_local_default(tmp_path):
    path = tmp_path / "observed.jsonl"
    old = json.dumps({"at": "2026-01-01T00:00:00+00:00", "provider": "p", "model": "m",
                      "input_tokens": 1, "output_tokens": 1, "cached_tokens": 0, "usage_reported": True})
    path.write_text(old + "\n", encoding="utf-8")

    ledger = UsageLedger(path, workspace_id=WS)
    ledger.record("p", "m", {"input_tokens": 2, "output_tokens": 3})

    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == old, "the old line is not rewritten"
    assert json.loads(lines[1])["workspace_id"] == WS
    assert [r["workspace_id"] for r in ledger._rows] == [DEFAULT_WORKSPACE_ID, WS]
    assert UsageLedger().workspace_id == DEFAULT_WORKSPACE_ID


def test_search_budget_stamps_reservation_and_settlement(tmp_path):
    path = tmp_path / "search_budget.jsonl"
    old = json.dumps({"id": "sres_old", "research_run_id": "rr", "month": "2026-01", "provider": "tavily",
                      "unit": "credits", "cost": 1, "state": "BILLED", "at": "2026-01-01T00:00:00+00:00"})
    path.write_text(old + "\n", encoding="utf-8")

    budget = SearchBudget(path, monthly_limit=10, cost_per_search=1, workspace_id=WS)
    rid = budget.reserve("rr_1")
    budget.settle(rid, "BILLED")

    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == old
    assert all(json.loads(line)["workspace_id"] == WS for line in lines[1:])
    assert budget._rows["sres_old"]["workspace_id"] == DEFAULT_WORKSPACE_ID


def test_provider_settings_file_carries_workspace_id(tmp_path):
    path = tmp_path / "providers.json"
    path.write_text(json.dumps({"providers": {"openai": {"enabled": True}}}), encoding="utf-8")

    store = ProviderSettingsStore(path, workspace_id=WS)
    assert store.file_workspace_id == DEFAULT_WORKSPACE_ID, "a file from before stamping is the local one"
    assert path.read_text(encoding="utf-8").find("workspace_id") == -1, "reading never rewrites"

    store.update("openai", enabled=False)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["workspace_id"] == WS
    assert saved["providers"] == {"openai": {"enabled": False}}
    assert ProviderSettingsStore(path).file_workspace_id == WS

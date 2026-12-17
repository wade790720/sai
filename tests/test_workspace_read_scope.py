"""Usage and search-budget reads return one workspace.

A row with no workspace_id belongs to workspace.local-default.
A read does not rewrite the file. Workspace A's rows stay out of B.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from sai.models.usage import UsageLedger
from sai.runtime.search import SearchBudget
from sai.vocabulary import DEFAULT_WORKSPACE_ID

A = "workspace.a"
B = "workspace.b"
MONTH = datetime.now(timezone.utc).strftime("%Y-%m")


def _dump(rows: list[dict]) -> str:
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


def _usage(model: str, tokens: int, workspace_id: object = ...) -> dict:
    row: dict = {
        "at": "2026-12-01T00:00:00+00:00",
        "provider": "p",
        "model": model,
        "input_tokens": tokens,
        "output_tokens": 0,
        "cached_tokens": 0,
        "usage_reported": True,
    }
    if workspace_id is not ...:
        row["workspace_id"] = workspace_id
    return row


def _budget(rid: str, cost: float, workspace_id: object = ..., state: str = "BILLED") -> dict:
    row: dict = {
        "id": rid,
        "research_run_id": "rr",
        "month": MONTH,
        "provider": "tavily",
        "unit": "credits",
        "cost": cost,
        "state": state,
        "at": "2026-12-01T00:00:00+00:00",
    }
    if workspace_id is not ...:
        row["workspace_id"] = workspace_id
    return row


def test_usage_summary_returns_only_the_current_workspace(tmp_path):
    path = tmp_path / "observed.jsonl"
    raw = _dump(
        [
            _usage("legacy-missing", 1),
            _usage("legacy-blank", 2, ""),
            _usage("legacy-null", 4, None),
            _usage("from-a", 10, A),
            _usage("from-b", 20, B),
        ]
    )
    path.write_text(raw, encoding="utf-8")

    def models(workspace_id: str) -> dict[str, int]:
        return {row["model"]: row["input_tokens"] for row in UsageLedger(path, workspace_id=workspace_id).summary()}

    assert models(A) == {"from-a": 10}
    assert models(B) == {"from-b": 20}
    assert models(DEFAULT_WORKSPACE_ID) == {
        "legacy-missing": 1,
        "legacy-blank": 2,
        "legacy-null": 4,
    }
    assert path.read_text(encoding="utf-8") == raw


def test_search_budget_reads_return_only_the_current_workspace(tmp_path):
    path = tmp_path / "search_budget.jsonl"
    reserved_b = _budget("sres_b", 1, B, state="RESERVED")
    raw = _dump(
        [
            _budget("sres_legacy", 4),
            _budget("sres_blank", 1, "  "),
            _budget("sres_a", 2, A),
            reserved_b,
        ]
    )
    path.write_text(raw, encoding="utf-8")

    def spent(workspace_id: str) -> float:
        return SearchBudget(path, monthly_limit=10, cost_per_search=1, workspace_id=workspace_id).spent(MONTH)

    assert spent(A) == 2
    assert spent(B) == 1
    assert spent(DEFAULT_WORKSPACE_ID) == 5

    full_a = SearchBudget(path, monthly_limit=2, cost_per_search=1, workspace_id=A)
    open_b = SearchBudget(path, monthly_limit=2, cost_per_search=1, workspace_id=B)
    assert full_a.has_room(MONTH) is False
    assert full_a.reserve("rr_more") is None
    assert open_b.has_room(MONTH) is True

    with pytest.raises(KeyError):
        full_a.settle("sres_b", "NOT_BILLED")
    assert path.read_text(encoding="utf-8") == raw

    assert open_b.settle("sres_b", "BILLED") == 1
    assert SearchBudget(path, monthly_limit=10, cost_per_search=1, workspace_id=A).spent(MONTH) == 2
    assert SearchBudget(path, monthly_limit=10, cost_per_search=1, workspace_id=B).spent(MONTH) == 1

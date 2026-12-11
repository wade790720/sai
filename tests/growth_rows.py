"""Test helper: the raw candidate rows a GrowthService's store holds."""

from __future__ import annotations

from typing import Any

from sai.cognition.candidates import CandidateKind
from sai.runtime.growth_service import GrowthService


def candidate_rows(
    growth: GrowthService, *, status: str | None = None, kind: str | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    """Every row the store holds for this workspace, REINFORCEMENT bookkeeping included."""
    kind_enum = CandidateKind(kind) if kind else None
    rows = growth.candidates.list(owner=growth.ref, kind=kind_enum, status=status, limit=limit)
    return [c.to_safe_dict() for c in rows]

"""Learning Engine — observation → evaluation stats (no model fine-tuning)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, Field

from sai.core.memory_manager import MemoryManager


class DecisionRecord(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    universe: str = "general"
    world_state_snapshot: dict[str, Any] = Field(default_factory=dict)
    recommendation: str = ""
    confidence: float = 0.0
    user_action: str = ""
    outcome: str = ""  # positive | neutral | negative | ""
    evaluation: str = ""


class LearningEngine:
    def __init__(self, memory: Optional[MemoryManager] = None) -> None:
        self.memory = memory or MemoryManager()

    def record(self, record: DecisionRecord) -> str:
        return self.memory.record_decision_episode(
            universe=record.universe,
            world_state=record.world_state_snapshot,
            decision={
                "id": record.id,
                "recommendation": record.recommendation,
                "confidence": record.confidence,
                "timestamp": record.timestamp,
            },
            action=record.user_action,
            outcome=record.outcome,
            evaluation=record.evaluation,
        )

    def record_outcome(self, episode_id: str, outcome: str, evaluation: str = "") -> bool:
        ok = self.memory.episodic.update_outcome(episode_id, outcome, evaluation)
        return ok

    def summarize(self, limit: int = 200) -> dict[str, Any]:
        episodes = self.memory.episodic.list_recent(limit)
        total = len(episodes)
        outcomes = {"positive": 0, "neutral": 0, "negative": 0, "unknown": 0}
        by_universe: dict[str, dict[str, int]] = {}
        for ep in episodes:
            o = (ep.get("outcome") or "").lower().strip()
            if o in outcomes:
                outcomes[o] += 1
            else:
                outcomes["unknown"] += 1
            u = ep.get("universe") or "general"
            by_universe.setdefault(u, {"total": 0, "positive": 0, "negative": 0})
            by_universe[u]["total"] += 1
            if o == "positive":
                by_universe[u]["positive"] += 1
            elif o == "negative":
                by_universe[u]["negative"] += 1

        rated = outcomes["positive"] + outcomes["neutral"] + outcomes["negative"]
        return {
            "total_decisions": total,
            "outcomes": outcomes,
            "positive_rate": (outcomes["positive"] / rated) if rated else None,
            "negative_rate": (outcomes["negative"] / rated) if rated else None,
            "by_universe": by_universe,
        }

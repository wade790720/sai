"""Interrupt Manager — gates all Decisions before user-facing output."""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field

from sai.paths import load_sai_config
from sai.world.world_state import Interruptibility, WorldState


class InterruptLevel(str, Enum):
    L0_IGNORE = "L0_IGNORE"
    L1_PASSIVE = "L1_PASSIVE"
    L2_SUGGEST = "L2_SUGGEST"
    L3_INTERRUPT = "L3_INTERRUPT"


class Decision(BaseModel):
    message: str
    urgency: float = Field(ge=0.0, le=1.0, default=0.3)
    impact: float = Field(ge=0.0, le=1.0, default=0.5)
    confidence: float = Field(ge=0.0, le=1.0, default=0.5)
    novelty: float = Field(ge=0.0, le=1.0, default=0.5)
    universe: str = "general"
    kind: str = "suggestion"
    metadata: dict[str, Any] = Field(default_factory=dict)


class InterruptVerdict(BaseModel):
    level: InterruptLevel
    score: float
    decision: Decision
    reason: str = ""
    approved: bool = False

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()


class InterruptManager:
    """Centralized scoring — do not scatter interrupt logic elsewhere."""

    def __init__(self, config: Optional[dict[str, Any]] = None) -> None:
        cfg = config or load_sai_config()
        interrupt = cfg.get("interrupt", {})
        self.weights = interrupt.get(
            "weights",
            {"urgency": 0.30, "impact": 0.30, "confidence": 0.25, "novelty": 0.15},
        )
        self.thresholds = interrupt.get(
            "thresholds",
            {"l3_interrupt": 0.75, "l2_suggest": 0.50, "l1_passive": 0.30},
        )
        self.focus_penalty = interrupt.get(
            "focus_penalty",
            {
                "deep_focus": 0.25,
                "focused": 0.15,
                "available": 0.0,
                "idle": -0.05,
            },
        )

    def score(self, decision: Decision, world_state: Optional[WorldState] = None) -> float:
        w = self.weights
        raw = (
            decision.urgency * float(w.get("urgency", 0.3))
            + decision.impact * float(w.get("impact", 0.3))
            + decision.confidence * float(w.get("confidence", 0.25))
            + decision.novelty * float(w.get("novelty", 0.15))
        )
        penalty = 0.0
        if world_state is not None:
            focus = world_state.user.interruptibility
            if isinstance(focus, Interruptibility):
                key = focus.value
            else:
                key = str(focus)
            penalty = float(self.focus_penalty.get(key, 0.0))
        return max(0.0, min(1.0, raw - penalty))

    def evaluate(
        self, decision: Decision, world_state: Optional[WorldState] = None
    ) -> InterruptVerdict:
        s = self.score(decision, world_state)
        t = self.thresholds
        if s >= float(t.get("l3_interrupt", 0.75)):
            level = InterruptLevel.L3_INTERRUPT
            approved = True
            reason = "High score — interrupt allowed"
        elif s >= float(t.get("l2_suggest", 0.50)):
            level = InterruptLevel.L2_SUGGEST
            approved = True
            reason = "Moderate score — suggest passively"
        elif s >= float(t.get("l1_passive", 0.30)):
            level = InterruptLevel.L1_PASSIVE
            approved = False
            reason = "Low-moderate score — log only / passive"
        else:
            level = InterruptLevel.L0_IGNORE
            approved = False
            reason = "Below threshold — ignore"
        return InterruptVerdict(
            level=level,
            score=round(s, 4),
            decision=decision,
            reason=reason,
            approved=approved,
        )

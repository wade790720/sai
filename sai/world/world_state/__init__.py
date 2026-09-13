"""World State schema — formal interface between Perception and Router."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class Interruptibility(str, Enum):
    DEEP_FOCUS = "deep_focus"
    FOCUSED = "focused"
    AVAILABLE = "available"
    IDLE = "idle"


class UserState(BaseModel):
    activity: str = "unknown"
    focus: str = "unknown"
    interruptibility: Interruptibility = Interruptibility.AVAILABLE


class SystemState(BaseModel):
    active_app: str = "unknown"
    active_window: str = ""
    foreground_process: str = ""
    running_processes: list[str] = Field(default_factory=list)


class Signal(BaseModel):
    kind: str
    value: Any = None
    source: str = "perception"
    confidence: float = 1.0


class WorldState(BaseModel):
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    user: UserState = Field(default_factory=UserState)
    system: SystemState = Field(default_factory=SystemState)
    active_universe: str = "general"
    context: dict[str, Any] = Field(default_factory=dict)
    signals: list[Signal] = Field(default_factory=list)

    def snapshot(self) -> dict[str, Any]:
        return self.model_dump()


def infer_interruptibility(active_app: str, universe: str) -> Interruptibility:
    """Heuristic interruptibility for v0.1."""
    app = (active_app or "").lower()
    if universe == "lol" or "league" in app:
        return Interruptibility.DEEP_FOCUS
    if universe == "coding" or any(x in app for x in ("code", "cursor", "terminal")):
        return Interruptibility.FOCUSED
    if not active_app or active_app == "unknown":
        return Interruptibility.IDLE
    return Interruptibility.AVAILABLE

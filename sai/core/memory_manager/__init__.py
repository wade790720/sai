"""Memory Manager — facade over five memory types."""

from __future__ import annotations

from typing import Any, Optional

from sai.core.event_bus import EventBus, EventType, default_bus
from sai.memory import (
    EpisodicMemory,
    PersonalModel,
    ProceduralMemory,
    SemanticMemory,
    WorkingMemory,
)


class MemoryManager:
    def __init__(self, bus: Optional[EventBus] = None) -> None:
        self.bus = bus or default_bus
        self.working = WorkingMemory()
        self.episodic = EpisodicMemory()
        self.semantic = SemanticMemory()
        self.procedural = ProceduralMemory()
        self.personal = PersonalModel()

    def record_decision_episode(
        self,
        universe: str,
        world_state: dict[str, Any],
        decision: dict[str, Any],
        action: str = "",
        outcome: str = "",
        evaluation: str = "",
    ) -> str:
        eid = self.episodic.write_episode(
            universe=universe,
            world_state=world_state,
            decision=decision,
            action=action,
            outcome=outcome,
            evaluation=evaluation,
        )
        self.working.set("last_episode_id", eid)
        self.bus.publish(
            EventType.MEMORY_WRITTEN,
            {"type": "episodic", "id": eid, "universe": universe},
        )
        return eid

    def status(self) -> dict[str, Any]:
        try:
            recent = self.episodic.list_recent(1)
            ok = True
        except Exception as exc:  # noqa: BLE001
            recent = []
            ok = False
            return {"ok": ok, "error": str(exc)}
        return {
            "ok": ok,
            "episodic_recent": len(recent),
            "semantic_keys": len(self.semantic.list_keys()),
            "skills": len(self.procedural.list_skills()),
            "working_keys": list(self.working.snapshot().keys()),
        }

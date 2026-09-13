"""General Universe — default fallback."""

from __future__ import annotations

from typing import Any

from sai.core.interrupt_manager import Decision
from sai.universes.base import Universe
from sai.world.world_state import WorldState


class GeneralUniverse(Universe):
    name = "general"

    def analyze(self, world_state: WorldState) -> dict[str, Any]:
        return {
            "summary": f"General activity: {world_state.system.active_app}",
            "window": world_state.system.active_window,
        }

    def produce_decision(self, world_state: WorldState, analysis: dict[str, Any]) -> Decision:
        app = world_state.system.active_app
        return Decision(
            message=f"Currently in general context ({app}). Standing by.",
            urgency=0.15,
            impact=0.2,
            confidence=0.7,
            novelty=0.2,
            universe=self.name,
            kind="status",
            metadata=analysis,
        )

"""Marketing Universe — thin placeholder."""

from __future__ import annotations

from typing import Any

from sai.core.interrupt_manager import Decision
from sai.universes.base import Universe
from sai.world.world_state import WorldState


class MarketingUniverse(Universe):
    name = "marketing"

    def analyze(self, world_state: WorldState) -> dict[str, Any]:
        ctx = {
            "window": world_state.system.active_window,
            "app": world_state.system.active_app,
        }
        world_state.context["marketing"] = ctx
        return ctx

    def produce_decision(self, world_state: WorldState, analysis: dict[str, Any]) -> Decision:
        return Decision(
            message=f"marketing context detected — {analysis.get('window') or analysis.get('app')}",
            urgency=0.25,
            impact=0.4,
            confidence=0.7,
            novelty=0.3,
            universe=self.name,
            kind="marketing_status",
            metadata=analysis,
        )

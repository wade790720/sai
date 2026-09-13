"""Deterministic Universe Router — rules from config, not hardcoded if/else trees."""

from __future__ import annotations

from typing import Any, Optional

from sai.paths import load_sai_config
from sai.world.world_state import WorldState


class UniverseRouter:
    """Selects active universe from WorldState using config rules."""

    def __init__(self, config: Optional[dict[str, Any]] = None) -> None:
        cfg = config or load_sai_config()
        routing = cfg.get("routing", {})
        self.rules: list[dict[str, Any]] = list(routing.get("rules", []))
        self.default_universe: str = routing.get("default_universe", "general")

    def route(self, world_state: WorldState) -> str:
        process = (world_state.system.foreground_process or "").lower()
        window = (world_state.system.active_window or "").lower()
        app = (world_state.system.active_app or "").lower()
        haystack = f"{process} {window} {app}"

        for rule in self.rules:
            universe = rule.get("universe")
            if not universe:
                continue
            for p in rule.get("match_process", []) or []:
                if str(p).lower() in process or str(p).lower() in haystack:
                    return universe
            for w in rule.get("match_window", []) or []:
                if str(w).lower() in window or str(w).lower() in haystack:
                    return universe
        return self.default_universe

    def apply(self, world_state: WorldState) -> WorldState:
        universe = self.route(world_state)
        world_state.active_universe = universe
        return world_state

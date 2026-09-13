"""LOL Universe — read-only coaching."""

from __future__ import annotations

from typing import Any

from sai.core.interrupt_manager import Decision
from sai.perception.api import fetch_lol_live_client_data, summarize_lol_data
from sai.universes.base import Universe
from sai.world.world_state import WorldState


class LolUniverse(Universe):
    name = "lol"

    def analyze(self, world_state: WorldState) -> dict[str, Any]:
        raw = fetch_lol_live_client_data()
        summary = summarize_lol_data(raw)
        world_state.context["lol"] = summary
        return {
            "detected": True,
            "live": summary,
            "process": world_state.system.foreground_process,
            "window": world_state.system.active_window,
        }

    def produce_decision(self, world_state: WorldState, analysis: dict[str, Any]) -> Decision:
        live = analysis.get("live") or {}
        if not live.get("available"):
            return Decision(
                message="League detected but Live Client API unavailable (not in game?). Using standby coaching mode.",
                urgency=0.2,
                impact=0.3,
                confidence=0.6,
                novelty=0.3,
                universe=self.name,
                kind="lol_standby",
                metadata=analysis,
            )

        champ = live.get("champion") or "unknown"
        level = live.get("level")
        gold = live.get("gold")
        kda = live.get("kda") or {}
        game_time = live.get("game_time")
        source = live.get("source")
        mock = live.get("mock")

        tip = _rule_based_tip(live)
        msg = (
            f"LOL state [{source}{'/mock' if mock else ''}]: "
            f"{champ} Lv{level} | gold={gold} | "
            f"KDA={kda.get('kills')}/{kda.get('deaths')}/{kda.get('assists')} | "
            f"t={game_time}s. Tip: {tip}"
        )
        return Decision(
            message=msg,
            urgency=0.35,
            impact=0.55,
            confidence=0.75 if not mock else 0.55,
            novelty=0.5,
            universe=self.name,
            kind="lol_coaching",
            metadata={"live": live, "tip": tip},
        )


def _rule_based_tip(live: dict[str, Any]) -> str:
    gold = live.get("gold")
    level = live.get("level")
    kda = live.get("kda") or {}
    deaths = kda.get("deaths") or 0
    if isinstance(gold, (int, float)) and gold >= 2500:
        return "You have buy potential — consider backing for a power spike."
    if isinstance(level, int) and level < 6:
        return "Pre-6: play for XP and avoid unnecessary fights."
    if isinstance(deaths, int) and deaths >= 3:
        return "Deaths are stacking — tighten vision and wait for cooldowns before committing."
    return "Track wave state and enemy summoner spells; look for a clean trade window."

"""Universe framework registry."""

from __future__ import annotations

from sai.universes.base import Universe


def discover_universes() -> dict[str, Universe]:
    from sai.universes.coding import CodingUniverse
    from sai.universes.general import GeneralUniverse
    from sai.universes.lol import LolUniverse
    from sai.universes.marketing import MarketingUniverse

    universes: dict[str, Universe] = {
        "general": GeneralUniverse(),
        "lol": LolUniverse(),
        "coding": CodingUniverse(),
        "marketing": MarketingUniverse(),
    }
    for u in universes.values():
        u.load()
    return universes


__all__ = ["Universe", "discover_universes"]

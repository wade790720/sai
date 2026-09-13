"""Universe base class (separate module to avoid circular imports)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from sai.core.interrupt_manager import Decision
from sai.paths import get_sai_root
from sai.world.world_state import WorldState


class Universe(ABC):
    name: str = "base"

    def __init__(self) -> None:
        self._active = False
        self.root = get_sai_root() / "sai" / "universes" / self.name

    def load(self) -> None:
        for sub in ("knowledge", "memory", "skills", "tools", "agents"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)

    def activate(self) -> None:
        self._active = True

    def deactivate(self) -> None:
        self._active = False

    @property
    def active(self) -> bool:
        return self._active

    def get_context(self) -> dict[str, Any]:
        return {"name": self.name, "active": self._active}

    def get_agents(self) -> list[str]:
        agents_dir = self.root / "agents"
        if not agents_dir.exists():
            return []
        return sorted(p.stem for p in agents_dir.glob("*.py") if p.name != "__init__.py")

    def get_tools(self) -> list[str]:
        tools_dir = self.root / "tools"
        if not tools_dir.exists():
            return []
        return sorted(p.stem for p in tools_dir.glob("*.py") if p.name != "__init__.py")

    @abstractmethod
    def analyze(self, world_state: WorldState) -> dict[str, Any]:
        ...

    @abstractmethod
    def produce_decision(self, world_state: WorldState, analysis: dict[str, Any]) -> Decision:
        ...

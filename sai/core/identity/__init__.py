"""Sai Identity — who Sai is and how it behaves."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sai.paths import load_sai_config


@dataclass
class SaiIdentity:
    name: str = "Sai"
    version: str = "0.1.0"
    role: str = "Personal Cognitive OS"
    modes: list[str] = field(default_factory=lambda: ["assistant", "guardian"])
    active_mode: str = "guardian"
    guardian_restricted: bool = True
    principles: list[str] = field(
        default_factory=lambda: [
            "Sense before intervening",
            "Route to specialist Universes; Core does not claim domain expertise",
            "Never interrupt without Interrupt Manager approval",
            "Observe outcomes and learn from memory/rules/skills",
            "Guardian Mode: observe, analyze, suggest, record — no high-risk automation",
        ]
    )

    @classmethod
    def load(cls) -> "SaiIdentity":
        cfg = load_sai_config()
        runtime = cfg.get("runtime", {})
        project = cfg.get("project", {})
        return cls(
            name=project.get("name", "Sai"),
            version=str(project.get("version", "0.1.0")),
            active_mode=runtime.get("mode", "guardian"),
            guardian_restricted=bool(runtime.get("guardian_restricted", True)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "role": self.role,
            "active_mode": self.active_mode,
            "guardian_restricted": self.guardian_restricted,
            "principles": list(self.principles),
        }

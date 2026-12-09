from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any, Optional

from sai.core.interrupt_manager import Decision
from sai.universes.base import Universe
from sai.world.world_state import WorldState


def _guess_file_from_title(title: str) -> Optional[str]:
    if not title:
        return None
    # Common: "file.py - project - Cursor"
    parts = [p.strip() for p in title.replace("—", "-").split(" - ")]
    if parts:
        first = parts[0]
        if "." in first or first.endswith(("py", "ts", "tsx", "js", "md")):
            return first
    return parts[0] if parts else None


def _git_info(cwd: Optional[str] = None) -> dict[str, Any]:
    info: dict[str, Any] = {"repo": None, "branch": None}
    try:
        root = subprocess.check_output(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=cwd or None,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
        ).strip()
        branch = subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=root,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
        ).strip()
        info["repo"] = root
        info["branch"] = branch
    except (OSError, subprocess.SubprocessError):  # no git, or not a repository
        pass
    return info


class CodingUniverse(Universe):
    name = "coding"

    def analyze(self, world_state: WorldState) -> dict[str, Any]:
        title = world_state.system.active_window
        file_guess = _guess_file_from_title(title)
        cwd = os.getcwd()
        git = _git_info(cwd)
        ctx = {
            "active_window": title,
            "file_guess": file_guess,
            "foreground_process": world_state.system.foreground_process,
            "cwd": cwd,
            "git": git,
        }
        world_state.context["coding"] = ctx
        return ctx

    def produce_decision(self, world_state: WorldState, analysis: dict[str, Any]) -> Decision:
        file_guess = analysis.get("file_guess") or "unknown file"
        branch = (analysis.get("git") or {}).get("branch") or "n/a"
        return Decision(
            message=f"coding context detected - focus: {file_guess} (branch: {branch})",
            urgency=0.2,
            impact=0.35,
            confidence=0.8,
            novelty=0.25,
            universe=self.name,
            kind="coding_status",
            metadata=analysis,
        )

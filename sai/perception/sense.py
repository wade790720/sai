"""Perception facade → structured WorldState."""

from __future__ import annotations

from typing import Optional

from sai.perception.process import list_running_processes
from sai.perception.windows import get_active_window
from sai.world.world_state import (
    Interruptibility,
    Signal,
    SystemState,
    UserState,
    WorldState,
    infer_interruptibility,
)


def _app_from_process(process_name: str, title: str) -> str:
    if process_name:
        base = process_name.replace(".exe", "").replace(".EXE", "")
        return base
    if title:
        return title.split(" - ")[-1][:64]
    return "unknown"


def build_world_state(
    include_processes: bool = True,
    process_limit: int = 120,
    universe_hint: Optional[str] = None,
) -> WorldState:
    """Sense → structured WorldState (no raw dump to Universes)."""
    win = get_active_window()
    processes: list[str] = []
    if include_processes:
        try:
            processes = list_running_processes(limit=process_limit)
        except Exception:
            processes = []

    process_name = win.process_name or ""
    title = win.title or ""
    active_app = _app_from_process(process_name, title)

    # Temporary universe for interruptibility heuristic; router will overwrite
    universe = universe_hint or "general"
    interruptibility = infer_interruptibility(active_app, universe)

    activity = "idle"
    if process_name or title:
        activity = f"using:{active_app}"

    signals = [
        Signal(kind="active_window", value=title, source="windows"),
        Signal(kind="foreground_process", value=process_name, source="windows"),
    ]
    if win.error:
        signals.append(Signal(kind="perception_error", value=win.error, source="windows", confidence=0.2))

    return WorldState(
        user=UserState(
            activity=activity,
            focus=interruptibility.value,
            interruptibility=interruptibility,
        ),
        system=SystemState(
            active_app=active_app,
            active_window=title,
            foreground_process=process_name,
            running_processes=processes,
        ),
        active_universe=universe,
        context={},
        signals=signals,
    )

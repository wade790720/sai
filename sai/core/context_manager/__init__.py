"""Context Manager — maintains working context across loops."""

from __future__ import annotations

from typing import Any, Optional

from sai.world.world_state import WorldState


class ContextManager:
    def __init__(self) -> None:
        self._current: Optional[WorldState] = None
        self._previous_app: str = ""
        self._previous_universe: str = ""
        self._session: dict[str, Any] = {}

    @property
    def current(self) -> Optional[WorldState]:
        return self._current

    def update(self, world_state: WorldState) -> dict[str, Any]:
        """Update context; return change flags."""
        changes = {
            "app_changed": False,
            "universe_changed": False,
        }
        if self._current is None:
            changes["app_changed"] = True
            changes["universe_changed"] = True
        else:
            if world_state.system.active_app != self._previous_app:
                changes["app_changed"] = True
            if world_state.active_universe != self._previous_universe:
                changes["universe_changed"] = True

        self._previous_app = world_state.system.active_app
        self._previous_universe = world_state.active_universe
        self._current = world_state
        self._session["last_universe"] = world_state.active_universe
        self._session["last_app"] = world_state.system.active_app
        return changes

    def get_session(self) -> dict[str, Any]:
        return dict(self._session)

    def set(self, key: str, value: Any) -> None:
        self._session[key] = value

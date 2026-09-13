"""Lightweight in-process Event Bus (pub/sub)."""

from __future__ import annotations

import asyncio
import logging
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, DefaultDict, List, Optional
from uuid import uuid4

logger = logging.getLogger("sai.event_bus")


class EventType(str, Enum):
    APP_CHANGED = "APP_CHANGED"
    WORLD_STATE_UPDATED = "WORLD_STATE_UPDATED"
    UNIVERSE_CHANGED = "UNIVERSE_CHANGED"
    DECISION_CREATED = "DECISION_CREATED"
    INTERRUPTION_APPROVED = "INTERRUPTION_APPROVED"
    INTERRUPTION_DENIED = "INTERRUPTION_DENIED"
    OUTCOME_RECORDED = "OUTCOME_RECORDED"
    MEMORY_WRITTEN = "MEMORY_WRITTEN"
    SYSTEM_STARTED = "SYSTEM_STARTED"
    SYSTEM_STOPPED = "SYSTEM_STOPPED"
    ERROR = "ERROR"
    # RUNTIME-003 — domain runtime facts (payload carries RuntimeEvent fields)
    RUNTIME_EVENT = "RUNTIME_EVENT"


@dataclass
class Event:
    type: EventType
    payload: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: str(uuid4()))
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


Listener = Callable[[Event], None]


class EventBus:
    """Simple sync + async-aware pub/sub bus for v0.1."""

    def __init__(self) -> None:
        self._listeners: DefaultDict[EventType, List[Listener]] = defaultdict(list)
        self._any_listeners: List[Listener] = []
        self._history: List[Event] = []
        self._lock = threading.Lock()
        self._max_history = 500
        self._queue: Optional[asyncio.Queue] = None

    def subscribe(self, event_type: EventType, listener: Listener) -> None:
        with self._lock:
            self._listeners[event_type].append(listener)

    def subscribe_all(self, listener: Listener) -> None:
        """Receive every published Event (used by runtime observers / SSE later)."""
        with self._lock:
            self._any_listeners.append(listener)

    def unsubscribe(self, event_type: EventType, listener: Listener) -> None:
        with self._lock:
            if listener in self._listeners[event_type]:
                self._listeners[event_type].remove(listener)

    def unsubscribe_all(self, listener: Listener) -> None:
        with self._lock:
            if listener in self._any_listeners:
                self._any_listeners.remove(listener)

    def publish(self, event_type: EventType, payload: Optional[dict[str, Any]] = None) -> Event:
        event = Event(type=event_type, payload=payload or {})
        with self._lock:
            self._history.append(event)
            if len(self._history) > self._max_history:
                self._history = self._history[-self._max_history :]
            listeners = list(self._listeners.get(event_type, []))
            any_listeners = list(self._any_listeners)
        for listener in listeners + any_listeners:
            try:
                listener(event)
            except Exception as exc:  # noqa: BLE001 — never crash bus
                logger.exception("Event listener failed for %s: %s", event_type, exc)
        return event

    def history(self, limit: int = 50) -> List[Event]:
        with self._lock:
            return list(self._history[-limit:])

    def clear_history(self) -> None:
        with self._lock:
            self._history.clear()


# Process-wide default bus
default_bus = EventBus()

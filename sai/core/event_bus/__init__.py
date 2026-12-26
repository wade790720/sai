from __future__ import annotations

import logging
import threading
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

logger = logging.getLogger("sai.event_bus")


class EventType(str, Enum):
    # RUNTIME-003: the payload carries RuntimeEvent fields.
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
    def __init__(self) -> None:
        self._listeners: defaultdict[EventType, list[Listener]] = defaultdict(list)
        self._any_listeners: list[Listener] = []
        self._history: list[Event] = []
        self._lock = threading.Lock()
        self._max_history = 500

    def subscribe(self, event_type: EventType, listener: Listener) -> None:
        with self._lock:
            self._listeners[event_type].append(listener)

    def subscribe_all(self, listener: Listener) -> None:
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

    def publish(self, event_type: EventType, payload: dict[str, Any] | None = None) -> Event:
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
            except Exception as exc:
                logger.exception("Event listener failed for %s: %s", event_type, exc)
        return event

    def history(self, limit: int = 50) -> list[Event]:
        with self._lock:
            return list(self._history[-limit:])

    def clear_history(self) -> None:
        with self._lock:
            self._history.clear()


default_bus = EventBus()

"""Tests for Event Bus."""

from sai.core.event_bus import EventBus, EventType


def test_pubsub():
    bus = EventBus()
    seen = []

    def handler(event):
        seen.append(event.type)

    bus.subscribe(EventType.DECISION_CREATED, handler)
    bus.publish(EventType.DECISION_CREATED, {"x": 1})
    assert seen == [EventType.DECISION_CREATED]
    assert len(bus.history()) == 1

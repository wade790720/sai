from sai.core.event_bus import EventBus, EventType


def test_pubsub():
    bus = EventBus()
    seen = []

    def handler(event):
        seen.append(event.type)

    bus.subscribe(EventType.RUNTIME_EVENT, handler)
    bus.publish(EventType.RUNTIME_EVENT, {"x": 1})
    assert seen == [EventType.RUNTIME_EVENT]
    assert len(bus.history()) == 1

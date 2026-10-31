"""RUNTIME-003 — Sai Runtime Event Stream."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from sai.core.event_bus import EventBus, EventType
from sai.models import AnthropicProvider, ModelRouter, OpenAIProvider, ProviderErrorCode
from sai.models.providers.mock import MockProvider
from sai.runtime.core import SaiCore
from sai.runtime.events import EntityRef, RuntimeEventType
from sai.runtime.schema import SaiRequest
from sai.runtime.stream import (
    RuntimeEventPublisher,
    RuntimeEventStore,
    entity_is_active,
)


def _core(**kwargs) -> SaiCore:
    bus = EventBus()
    store = RuntimeEventStore(persist=False)
    pub = RuntimeEventPublisher(bus=bus, store=store, persist=False)
    return SaiCore(prefer_mock=True, development_mode=True, events=pub, persist_events=False, **kwargs)


def test_ordered_events_for_mock_run():
    core = _core()
    resp = core.handle(SaiRequest(input="Hello Sai"))
    events = core.events.get_events_for_run(resp.run_id)
    types = [e.event_type for e in events]
    seqs = [e.sequence for e in events]
    assert seqs == list(range(1, len(seqs) + 1))
    assert types[0] == RuntimeEventType.CORE_REQUEST_RECEIVED.value
    assert RuntimeEventType.CORE_CONTEXT_ASSEMBLED.value in types
    assert RuntimeEventType.CORE_CAPABILITY_SELECTED.value in types
    assert RuntimeEventType.MODEL_ROUTING_STARTED.value in types
    assert RuntimeEventType.MODEL_PROVIDER_SELECTED.value in types
    assert RuntimeEventType.MODEL_REQUEST_STARTED.value in types
    assert RuntimeEventType.MODEL_REQUEST_COMPLETED.value in types
    assert RuntimeEventType.CORE_RESPONSE_STARTED.value in types
    assert RuntimeEventType.CORE_RESPONSE_COMPLETED.value in types
    assert RuntimeEventType.CORE_RUN_DEGRADED.value in types
    assert RuntimeEventType.CORE_RUN_COMPLETED.value in types
    # development_fallback marked on relevant events
    assert any(e.safe_metadata.get("development_fallback") for e in events)


def test_degraded_and_no_secrets():
    core = _core()
    resp = core.handle(SaiRequest(input="secret sk-ant-abcdefghijklmnop"))
    blob = json.dumps(core.get_events_for_run(resp.run_id))
    assert "sk-ant-abcdefghijklmnop" not in blob
    assert resp.degraded is True


def test_failed_model_request_emits_failure_then_fallback():
    def anthropic_fail(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"type": "invalid_request_error", "message": "credit balance too low"}},
        )

    router = ModelRouter(
        config={
            "providers": {
                "mock": {"enabled": True},
                "anthropic": {"enabled": True},
                "openai": {"enabled": False},
                "local_openai_compatible": {"enabled": False},
                "hermes": {"enabled": False},
            },
            "routing_rules": {"default": ["anthropic", "mock"]},
            "privacy_preference": {"balanced": {"allow": ["anthropic", "mock"]}},
            "latency_preference": {"medium": {"prefer": ["anthropic", "mock"]}},
        }
    )
    router.providers["anthropic"] = AnthropicProvider(
        model="claude-sonnet-5",
        api_key="sk-ant-test-key-aaaaaaaa",
        transport=httpx.MockTransport(anthropic_fail),
    )
    bus = EventBus()
    pub = RuntimeEventPublisher(bus=bus, store=RuntimeEventStore(persist=False), persist=False)
    core = SaiCore(
        router=router,
        prefer_mock=False,
        development_mode=True,
        allow_fallback=True,
        events=pub,
        persist_events=False,
    )
    resp = core.handle(SaiRequest(input="hi", metadata={"provider": "anthropic"}))
    types = [e.event_type for e in core.events.get_events_for_run(resp.run_id)]
    assert RuntimeEventType.MODEL_REQUEST_FAILED.value in types
    assert RuntimeEventType.MODEL_REQUEST_COMPLETED.value in types
    assert resp.development_fallback is True or resp.provider == "mock"


def test_get_events_for_run_and_isolation():
    core = _core()
    r1 = core.handle(SaiRequest(input="one"))
    r2 = core.handle(SaiRequest(input="two"))
    e1 = core.events.get_events_for_run(r1.run_id)
    e2 = core.events.get_events_for_run(r2.run_id)
    assert all(e.run_id == r1.run_id for e in e1)
    assert all(e.run_id == r2.run_id for e in e2)
    assert [e.sequence for e in e1] == list(range(1, len(e1) + 1))
    assert [e.sequence for e in e2] == list(range(1, len(e2) + 1))


def test_subscribe_unsubscribe_live():
    bus = EventBus()
    pub = RuntimeEventPublisher(bus=bus, store=RuntimeEventStore(persist=False), persist=False)
    seen = []

    def listener(ev):
        seen.append(ev.event_type)

    pub.subscribe(listener)
    core = SaiCore(prefer_mock=True, development_mode=True, events=pub, persist_events=False)
    core.handle(SaiRequest(input="hi"))
    assert len(seen) >= 8
    pub.unsubscribe(listener)
    before = len(seen)
    core.handle(SaiRequest(input="again"))
    assert len(seen) == before

    # Also via EventBus RUNTIME_EVENT
    bus_seen = []

    def bus_listener(event):
        if event.type == EventType.RUNTIME_EVENT:
            bus_seen.append(event.payload.get("event_type"))

    bus.subscribe(EventType.RUNTIME_EVENT, bus_listener)
    core.handle(SaiRequest(input="bus"))
    assert RuntimeEventType.CORE_REQUEST_RECEIVED.value in bus_seen


def test_run_summary_self_review_seam():
    core = _core()
    resp = core.handle(SaiRequest(input="Hello"))
    summary = core.run_summary(resp.run_id)
    assert summary["run_id"] == resp.run_id
    assert summary["final_provider"] == "mock"
    assert summary["development_fallback"] is True
    assert summary["event_count"] >= 8
    assert "core.request.received" in summary["event_sequence"]


def test_entity_activity_seam():
    core = _core()
    resp = core.handle(SaiRequest(input="Hello"))
    events = core.events.get_events_for_run(resp.run_id)
    # After completed run, provider.mock should not still be "active"
    assert entity_is_active(EntityRef(type="model_provider", id="provider.mock"), events) is False


def test_http_events_endpoint_safe(tmp_path: Path):
    from threading import Thread
    import time
    import urllib.request

    import sai.runtime.server as srv
    from sai.runtime.stream import RuntimeEventPublisher, RuntimeEventStore
    from http.server import ThreadingHTTPServer

    pub = RuntimeEventPublisher(
        bus=EventBus(),
        store=RuntimeEventStore(persist=False, persist_dir=tmp_path),
        persist=False,
    )
    srv._CORE = SaiCore(prefer_mock=True, development_mode=True, events=pub, persist_events=False)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    Thread(target=httpd.serve_forever, daemon=True).start()
    time.sleep(0.15)
    req = urllib.request.Request(
        f"{base}/v1/chat",
        data=json.dumps({"input": "Hello Sai"}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req) as r:
        chat = json.loads(r.read().decode())
    with urllib.request.urlopen(f"{base}/v1/events") as r:
        data = json.loads(r.read().decode())
    httpd.shutdown()
    blob = json.dumps(data)
    assert "sk-" not in blob
    assert data["count"] >= 1
    assert chat["ok"] is True
    assert any(e["event_type"] == "core.request.received" for e in data["events"])


def test_jsonl_persist_optional(tmp_path: Path):
    store = RuntimeEventStore(persist=True, persist_dir=tmp_path)
    pub = RuntimeEventPublisher(bus=EventBus(), store=store, persist=True)
    core = SaiCore(prefer_mock=True, development_mode=True, events=pub, persist_events=True)
    core.handle(SaiRequest(input="persist me"))
    files = list(tmp_path.glob("*.jsonl"))
    assert files
    text = files[0].read_text(encoding="utf-8")
    assert "core.request.received" in text
    assert "sk-" not in text

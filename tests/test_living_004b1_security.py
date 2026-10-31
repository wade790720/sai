"""LIVING-004B.1 — final security acceptance.

1. Read-Now fail-closed: with read_now.enabled=false (and under prefer_mock /
   --mock) Research never fetches a user-supplied URL — proven with a sentinel
   in place of the transport — never cites one, and says why in the person's
   language. When enabled, ADR-049 per-route image egress consent still holds.
2. Late-result isolation: a model or fetch call that outlives the deadline is
   released afterwards; nothing it returns may change the run, its events, its
   citations, its ledger, Candidates, Knowledge or World, or restart the run.
   The only permitted side effect is the content-addressed Read-Now cache.

Synthetic isolated stores only (TEST-ISOLATION-001/002). No network, no provider.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from sai.cognition.candidates import KnowledgeCandidateStore
from sai.cognition.growth import GrowthEventStore
from sai.runtime import research as R
from sai.runtime.core import SaiCore
from sai.runtime.growth_service import GrowthService
from sai.runtime.read_now import ReadNowService, ReadNowStore
from sai.runtime.research import ResearchStore
from tests.test_living_004b import TEXTS, FakeFetcher, Scripted, _chat, _runs

WS = "workspace.local-default"
URLS = "https://alpha.example/jev https://www.youtube.com/watch?v=abcdefghijk"


# ------------------------------------------------------------------ 1. fail-closed


class Sentinel:
    """Stands in for the transport: records any attempt and refuses it."""

    def __init__(self) -> None:
        self.attempts: list[str] = []

    def __call__(self, *args: Any, **kw: Any) -> Any:
        self.attempts.append(repr(args[-1] if args else kw))
        raise AssertionError("outbound fetch attempted while link reading is off")


@pytest.fixture
def sentinel(monkeypatch) -> Sentinel:
    s = Sentinel()
    # every Read-Now path (web page, YouTube metadata, transcript) goes through _read;
    # SafeFetcher.fetch is the web transport underneath it.
    monkeypatch.setattr(ReadNowService, "_read", lambda self, url: s(url))
    monkeypatch.setattr("sai.connectors.web.fetch.SafeFetcher.fetch", lambda self, url: s(url))
    return s


def _assert_disabled(core: SaiCore, resp, zh: bool) -> None:
    [run] = [r for r in _runs(core) if r["research_run_id"] == resp.metadata["research"]["research_run_id"]]
    urls = [s for s in run["sources"] if s.get("url")]
    assert urls and {s["failure_code"] for s in urls} == {"READING_DISABLED"}
    assert not [s for s in run["sources"] if s["state"] == "ACQUIRED_CURRENT_RUN"]
    assert resp.metadata["citations"] == [] and resp.metadata.get("read_sources", []) == []
    assert ("讀取連結功能已關閉" if zh else "link reading is turned off") in resp.text


def test_disabled_reading_normal_mode_fetches_nothing(tmp_path: Path, sentinel: Sentinel) -> None:
    core = SaiCore(router=Scripted(answer="Answer [S1] [S2]."), prefer_mock=False, development_mode=False,
                   growth_enabled=False, research_store=ResearchStore(persist=True, persist_dir=tmp_path / "r"),
                   read_now=ReadNowService(enabled=False, store=ReadNowStore(persist=False)))
    zh, _ = _chat(core, f"幫我研究 JEV {URLS}", "k-off-zh-01")
    en, _ = _chat(core, f"research JEV {URLS}", "k-off-en-01")
    ui, _ = _chat(core, f"JEV {URLS}", "k-off-ui-01", research_mode=True)
    assert sentinel.attempts == []
    _assert_disabled(core, zh, zh=True)
    _assert_disabled(core, en, zh=False)
    _assert_disabled(core, ui, zh=False)


def test_disabled_reading_under_prefer_mock_fetches_nothing(tmp_path: Path, sentinel: Sentinel) -> None:
    # read_now=None: the core builds its own service, as the live --mock runtime does.
    core = SaiCore(prefer_mock=True, development_mode=True, growth_enabled=False,
                   research_store=ResearchStore(persist=True, persist_dir=tmp_path / "r"))
    assert core.read_now.enabled is False
    resp, _ = _chat(core, f"幫我研究 JEV {URLS}", "k-off-mock-1")
    assert sentinel.attempts == []
    _assert_disabled(core, resp, zh=True)


def test_mock_runtime_core_has_link_reading_off(sentinel: Sentinel) -> None:
    from sai.runtime import server as server_module

    core = server_module._build_core(True)  # what `python -m sai.runtime.server --mock` builds (no worker started)
    assert core.read_now.enabled is False
    resp, _ = _chat(core, f"幫我研究 JEV {URLS}", "k-off-srv-01")
    assert sentinel.attempts == [] and resp.metadata["citations"] == []


def test_enabled_research_keeps_adr049_route_consent(tmp_path: Path) -> None:
    from tests.isolation import FakeVision, isolated_core
    from tests.test_runtime_chat_003b import up
    from tests.test_runtime_chat_003c import image

    fake = FakeVision()
    core = isolated_core(tmp_path, vision=fake, research_store=ResearchStore(persist=False),
                         read_now=ReadNowService(fetcher=FakeFetcher(TEXTS), store=ReadNowStore(persist=False)))
    rec = up(core.attachments, image(), "s.png")

    def research(consent):
        md: dict[str, Any] = {"attachments": [rec.summary()], "_research_mode": True}
        if consent is not None:
            md["vision_consent"] = consent
        from sai.runtime.schema import SaiRequest

        return core.handle(SaiRequest(input="幫我研究這張圖", metadata=md))

    none = research(None)
    assert none.metadata["attachment_reads"][0]["failure_code"] == "VISION_CONSENT_REQUIRED" and fake.calls == []
    assert none.metadata["research"]["trigger_origin"] == "EXPLICIT_INSTRUCTION"
    stale = research([{"provider": "fakevis", "model": "see-0", "egress_host": "fakevis.vision.example"}])
    assert stale.metadata["attachment_reads"][0]["failure_code"] == "VISION_ROUTE_CHANGED" and fake.calls == []
    ok = research([{"provider": "fakevis", "model": "see-1", "egress_host": "fakevis.vision.example"}])
    assert len(fake.calls) == 1 and ok.metadata["attachment_reads"][0]["status"] != "UNREAD"


# ------------------------------------------------------------------ 2. late results


class LateRouter(Scripted):
    """Blocks one stage until released; reports attempts like the real router."""

    def __init__(self, stage: str, **kw: Any) -> None:
        super().__init__(**kw)
        self.stage, self.gate, self.done = stage, threading.Event(), threading.Event()
        self.parked = threading.Event()
        self.parked_at = 0.0

    def generate_request(self, request, **kw):
        stage = (request.metadata or {}).get("research_stage", "answer")
        cb = kw.get("on_attempt")
        try:
            if stage == self.stage:
                # Park before the start callback. That callback fsyncs events;
                # doing it first let a slow disk eat the 0.4s Event.wait, so
                # the deadline fired before this call was actually in flight
                # (TEST-TIMING-FLAKY-001).
                self.parked_at = time.perf_counter()
                self.parked.set()
                self.gate.wait(10)
            if cb:
                cb({"phase": "start", "provider": "fake", "model": "fake-1"})
            return super().generate_request(request, **kw)
        finally:
            if cb:
                cb({"phase": "end", "provider": "fake", "model": "fake-1", "ok": True, "latency_ms": 1})
            if stage == self.stage:
                self.done.set()


class LateFetcher(FakeFetcher):
    def __init__(self) -> None:
        super().__init__(TEXTS)
        self.gate, self.done = threading.Event(), threading.Event()

    def fetch(self, url: str):
        try:
            if "gamma" in url:
                self.gate.wait(10)
            return super().fetch(url)
        finally:
            if "gamma" in url:
                self.done.set()


def _persisted_core(tmp_path: Path, router, fetcher) -> SaiCore:
    cands = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand")
    grow = GrowthEventStore(persist=True, persist_dir=tmp_path / "grow")
    svc = GrowthService(workspace_id=WS, candidates=cands, growth=grow, enabled=True)
    return SaiCore(router=router, prefer_mock=False, development_mode=False, growth=svc,
                   research_store=ResearchStore(persist=True, persist_dir=tmp_path / "research"),
                   read_now=ReadNowService(fetcher=fetcher, store=ReadNowStore(persist=True, root=tmp_path / "readnow")),
                   persist_events=True, persist_conversations=True, persist_knowledge=True, persist_world=True,
                   persist_cognition_jobs=True, persist_memory=True, persist_personal_context=True)


def _tree(*roots: Path, skip: Path) -> dict[str, str]:
    out = {}
    for root in roots:
        for f in sorted(p for p in root.rglob("*") if p.is_file()):
            if skip in f.parents:
                continue
            out[str(f)] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def _state(core: SaiCore, resp, tmp_path: Path) -> dict:
    rid = resp.metadata["research"]["research_run_id"]
    return {
        "run": core.research.store.get(rid),
        "events": [(e.event_type, e.status) for e in core.events.get_events_for_run(resp.run_id)],
        "all_events": len(core.events.get_events_for_run(resp.run_id)),
        "candidates": len(core.growth.candidates.list_all()) if hasattr(core.growth.candidates, "list_all") else None,
        "disk": _tree(tmp_path, Path(os.environ["SAI_ROOT"]), skip=tmp_path / "readnow"),
    }


def _late(tmp_path: Path, monkeypatch, *, router, fetcher, text: str, key: str):
    # One monotonic deadline of 0.4s. Hold the injected clock so fsync between
    # stages does not consume it; Event.wait(0.4) is then only the parked call.
    # The threshold stays 0.4s (TEST-TIMING-FLAKY-001). _monotonic is restored
    # with the monkeypatch.
    clock = [1000.0]
    monkeypatch.setattr(R, "_monotonic", lambda: clock[0])
    monkeypatch.setitem(R.BUDGET, "max_seconds", 0.4)
    core = _persisted_core(tmp_path, router, fetcher)
    gate = getattr(router, "gate", None) if router.stage != "-" else fetcher.gate
    done = getattr(router, "done", None) if router.stage != "-" else fetcher.done
    box: dict[str, Any] = {}
    finished = threading.Event()

    def run() -> None:
        try:
            box["out"] = _chat(core, text, key)
        except BaseException as exc:  # noqa: BLE001 — re-raised on the test thread
            box["error"] = exc
        finally:
            finished.set()

    threading.Thread(target=run, name="late-turn", daemon=True).start()
    try:
        if router.stage != "-":
            # Sample while Event.wait(0.4) is still running. Looking after the
            # turn returns lets the worker park during the post-timeout save.
            assert router.parked.wait(8), "the late call never parked"
            age = time.perf_counter() - router.parked_at
            assert age < 0.2, f"saw the park {age:.3f}s late"
            assert not finished.is_set(), "deadline fired before the call was parked"
        assert finished.wait(8), "the turn did not finish"
        if "error" in box:
            raise box["error"]
        resp, thread = box["out"]
        before = _state(core, resp, tmp_path)
        calls_before = list(router.calls)
    finally:
        gate.set()
    assert done.wait(5)
    time.sleep(0.3)  # let the released thread unwind completely
    after = _state(core, resp, tmp_path)
    return core, resp, thread, before, after, calls_before


def _assert_isolated(before: dict, after: dict) -> None:
    assert after["run"] == before["run"], "late result changed the ResearchRun"
    assert after["events"] == before["events"], "late result added research/model events"
    assert after["disk"] == before["disk"], "late result changed a persisted store"
    assert before["run"]["state"] == "TIMED_OUT" and before["run"]["deadline"]["abandoned"]


@pytest.mark.serial
@pytest.mark.parametrize("stage", ["plan", "ledger", "answer"])
def test_late_model_result_changes_nothing(tmp_path: Path, monkeypatch, stage: str) -> None:
    router = LateRouter(stage, ledger={"entries": [{"claim": "Culex spreads JEV.", "source": "S1",
                                                    "relation": "SUPPORTS", "quote": "spreads through Culex"}]},
                        answer="LATE ANSWER [S1].")
    core, resp, thread, before, after, calls_before = _late(
        tmp_path, monkeypatch, router=router, fetcher=FakeFetcher(TEXTS),
        text="幫我研究 JEV https://alpha.example/jev", key=f"k-late-{stage}")
    _assert_isolated(before, after)
    assert "LATE ANSWER" not in resp.text
    assert all(c["cite_id"] != "S9" for c in resp.metadata["citations"])
    # only the released call itself was added to the fake's own log; nothing started after it
    assert [c[0] for c in router.calls] == [c[0] for c in calls_before] + [stage]
    # restart + same-key replay: same terminal run, no new call, no new run
    core2 = _persisted_core(tmp_path, router, FakeFetcher(TEXTS))
    assert core2.research.store.get(before["run"]["research_run_id"]) == before["run"]
    n = len(router.calls)
    again, _ = _chat(core2, "幫我研究 JEV https://alpha.example/jev", f"k-late-{stage}", thread=thread["id"])
    assert again.metadata["turn"]["replayed"] and again.metadata["research"]["state"] == "TIMED_OUT"
    assert len(router.calls) == n and len(_runs(core2)) == 1


@pytest.mark.serial
def test_late_fetch_result_changes_nothing_but_the_readnow_cache(tmp_path: Path, monkeypatch) -> None:
    router = LateRouter("-")
    fetcher = LateFetcher()
    core, resp, thread, before, after, _ = _late(
        tmp_path, monkeypatch, router=router, fetcher=fetcher,
        text="幫我研究 JEV https://alpha.example/jev https://gamma.example/doubt", key="k-late-fetch")
    _assert_isolated(before, after)
    [late] = [s for s in before["run"]["sources"] if s.get("url") == "https://gamma.example/doubt"]
    assert late["abandoned"] is True and late.get("cite_id") is None
    assert [c["cite_id"] for c in resp.metadata["citations"]] in ([], ["S1"])
    # the permitted, documented side effect: the late page lands in the content-addressed
    # Read-Now cache (attempt row + text), referenced by no run, catalog or Candidate
    rows = (tmp_path / "readnow").rglob("*.jsonl")
    blob = "".join(p.read_text("utf-8") for p in rows)
    assert "gamma.example" in blob
    assert "gamma.example" not in json.dumps(after["run"]["claims"])

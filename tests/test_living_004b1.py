"""LIVING-004B.1 — hard research deadline, bilingual copy, trust boundaries.

B1  one monotonic deadline covers plan, fetch, repair, ledger AND synthesis;
    nothing starts after it; a call that outlives it is abandoned (not killed)
    and its late result is discarded.
B2  every research string a person sees exists in zh-TW and en; the answer
    footer carries no raw English codes inside a Chinese answer.
B4  recalled Candidates keep their own trust class, never become current [S#]
    evidence, and research history stays inside its workspace.

Synthetic isolated stores only (TEST-ISOLATION-001/002). No network, no provider.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from sai.cognition.candidates import KnowledgeCandidateStore
from sai.cognition.capabilities import CognitivePlane
from sai.cognition.growth import GrowthEventStore
from sai.cognition.universe import UniverseRef
from sai.models.schema import ModelResponse
from sai.runtime import research as R
from sai.runtime.core import SaiCore
from sai.runtime.growth_service import GrowthService
from sai.runtime.read_now import ReadNowService, ReadNowStore
from sai.runtime.research import ResearchStore
from tests.test_living_004b import TEXTS, FakeFetcher, Scripted, _chat, _core, _runs

# ADR-064 (B2): these tests exercise conversation growth, now opt-in.
pytestmark = pytest.mark.usefixtures("conversation_growth_on")


UI = Path(__file__).resolve().parents[1] / "ui" / "src"
TERMINAL_EVENTS = {"research.completed", "research.partial", "research.cancelled", "research.timed_out",
                   "research.failed"}
QUOTE = "spreads through Culex mosquitoes in rice fields"
CULEX = {"entries": [{"claim": "Culex spreads JEV.", "source": "S1", "relation": "SUPPORTS", "quote": QUOTE}]}


class Gated(Scripted):
    """A research stage that blocks until the test releases it."""

    def __init__(self, stage: str, **kw: Any) -> None:
        super().__init__(**kw)
        self.stage, self.gate, self.entered = stage, threading.Event(), threading.Event()

    def generate_request(self, request, **kw):
        if (request.metadata or {}).get("research_stage", "answer") == self.stage:
            self.entered.set()
            self.gate.wait(10)
        return super().generate_request(request, **kw)


class Hooked(Scripted):
    """Runs `hook(stage)` when a stage's call starts (e.g. to move the clock)."""

    def __init__(self, hook, **kw: Any) -> None:
        super().__init__(**kw)
        self.hook = hook

    def generate_request(self, request, **kw):
        self.hook((request.metadata or {}).get("research_stage", "answer"))
        return super().generate_request(request, **kw)


def _clock(monkeypatch) -> list[float]:
    clock = [1000.0]
    monkeypatch.setattr(R, "_monotonic", lambda: clock[0])
    return clock


def _terminal_events(core: SaiCore, run_id: str) -> list[str]:
    return [e.event_type for e in core.events.get_events_for_run(run_id) if e.event_type in TERMINAL_EVENTS]


# ------------------------------------------------------------------ B1 deadline


def test_deadline_expired_before_planning_starts_nothing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setitem(R.BUDGET, "max_seconds", 0)
    router, fetcher = Scripted(), FakeFetcher(TEXTS)
    core = _core(tmp_path, router=router, fetcher=fetcher)
    resp, _ = _chat(core, "幫我研究 JEV https://alpha.example/jev", "k-dl-before")
    [run] = _runs(core)
    assert router.calls == [] and fetcher.calls == []
    assert run["state"] == "TIMED_OUT" and run["stop_reason"] == "TIME_BUDGET"
    assert run["usage"]["model_calls"] == 0 and ("逾時" in resp.text or "時限" in resp.text)
    assert resp.metadata["citations"] == []


def test_deadline_during_acquisition_skips_ledger_and_synthesis(tmp_path: Path, monkeypatch) -> None:
    clock = _clock(monkeypatch)
    router = Scripted()

    def advance(url: str) -> None:
        clock[0] += 200

    fetcher = FakeFetcher(TEXTS, on_fetch=advance)
    core = _core(tmp_path, router=router, fetcher=fetcher)
    resp, _ = _chat(core, "幫我研究 JEV https://alpha.example/jev https://gamma.example/doubt", "k-dl-acq-01")
    [run] = _runs(core)
    assert router.stages() == ["plan"]  # no ledger, and no synthesis after the deadline
    assert len(fetcher.calls) == 1 and run["state"] == "TIMED_OUT" and run["stop_reason"] == "TIME_BUDGET"
    assert run["usage"]["model_calls"] == 1 == len(router.calls)
    assert "Summary" not in resp.text  # the scripted synthesis never ran


def test_deadline_right_before_synthesis_gives_a_partial_summary(tmp_path: Path, monkeypatch) -> None:
    clock = _clock(monkeypatch)

    def hook(stage: str) -> None:
        if stage == "ledger":
            clock[0] += 500  # the ledger call returns after the deadline

    router = Hooked(hook, ledger=CULEX)
    core = _core(tmp_path, router=router)
    resp, _ = _chat(core, "幫我研究 JEV https://alpha.example/jev", "k-dl-syn-01")
    [run] = _runs(core)
    assert router.stages() == ["plan", "ledger"]  # checked, validated evidence kept; no synthesis
    assert run["state"] == "TIMED_OUT" and run["claims"][0]["status"] == "TEXTUALLY_SUPPORTED_SINGLE_SOURCE"
    assert "Culex spreads JEV." in resp.text and "[1]" in resp.text  # deterministic; [S1] shown as [1]
    assert "不完整" in resp.text  # explicitly incomplete, never a finished research answer
    assert [c["cite_id"] for c in resp.metadata["citations"]] == ["S1"]
    assert run["usage"]["model_calls"] == 2


def test_no_repair_retry_after_expiry(tmp_path: Path, monkeypatch) -> None:
    clock = _clock(monkeypatch)

    def hook(stage: str) -> None:
        if stage == "ledger":
            clock[0] += 500

    router = Hooked(hook, bad=("ledger",))
    core = _core(tmp_path, router=router)
    _chat(core, "幫我研究 JEV https://alpha.example/jev", "k-dl-rep-01")
    [run] = _runs(core)
    assert router.stages().count("ledger") == 1 and run["usage"]["repairs"] == 0
    assert run["state"] == "TIMED_OUT"


def test_slow_model_call_is_abandoned_at_the_deadline(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setitem(R.BUDGET, "max_seconds", 0.4)
    router = Gated("plan")
    fetcher = FakeFetcher(TEXTS)
    core = _core(tmp_path, router=router, fetcher=fetcher)
    try:
        t0 = time.monotonic()
        resp, _ = _chat(core, "幫我研究 JEV https://alpha.example/jev", "k-dl-slow-m")
        assert time.monotonic() - t0 < 5  # the turn did not wait for the provider
        [run] = _runs(core)
        assert run["state"] == "TIMED_OUT" and run["stop_reason"] == "TIME_BUDGET"
        assert fetcher.calls == [] and run["usage"]["model_calls"] == 1
        [ref] = run["model_usage_refs"]
        assert ref["stage"] == "plan" and ref["outcome"] == "ABANDONED_AT_DEADLINE" and ref["ok"] is None
        assert run["deadline"]["abandoned"][0]["stage"] == "plan"
        assert run["deadline"]["preemption"] == "ABANDONED_NOT_TERMINATED"
        assert "INFLIGHT_ABANDONED" in run["limitations"]
        assert _terminal_events(core, resp.run_id) == ["research.timed_out"]
    finally:
        router.gate.set()
    time.sleep(0.3)  # the late plan result arrives — and changes nothing
    [after] = _runs(core)
    assert after["state"] == "TIMED_OUT" and router.stages() == ["plan"] and after["plan"] == run["plan"]


def test_slow_fetch_is_abandoned_at_the_deadline(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setitem(R.BUDGET, "max_seconds", 0.4)
    gate = threading.Event()
    fetcher = FakeFetcher(TEXTS, on_fetch=lambda url: gate.wait(10))
    router = Scripted()
    core = _core(tmp_path, router=router, fetcher=fetcher)
    try:
        _chat(core, "幫我研究 JEV https://alpha.example/jev https://gamma.example/doubt", "k-dl-slow-f")
        [run] = _runs(core)
        srcs = [s for s in run["sources"] if s.get("url")]
        assert srcs[0]["failure_code"] == "TIME_BUDGET" and srcs[0]["abandoned"] is True
        assert srcs[1]["failure_code"] == "TIME_BUDGET" and not srcs[1].get("abandoned")
        assert len(fetcher.calls) == 1 and router.stages() == ["plan"]
        assert run["state"] == "TIMED_OUT"
    finally:
        gate.set()


def test_terminal_state_is_single_durable_and_survives_restart_and_replay(tmp_path: Path, monkeypatch) -> None:
    clock = _clock(monkeypatch)
    fetcher = FakeFetcher(TEXTS, on_fetch=lambda url: clock.__setitem__(0, clock[0] + 200))
    router = Scripted()
    core = _core(tmp_path, router=router, fetcher=fetcher)
    resp, thread = _chat(core, "幫我研究 JEV https://alpha.example/jev", "k-dl-once-1")
    assert _terminal_events(core, resp.run_id) == ["research.timed_out"]
    rows = [json.loads(x) for x in (tmp_path / "research" / "runs.jsonl").read_text("utf-8").splitlines()]
    terminal_rows = [r["state"] for r in rows if r["state"] in R.TERMINAL]
    assert set(terminal_rows) == {"TIMED_OUT"}  # one logical outcome, never rewritten
    calls = len(router.calls)
    # restart: same persisted store, a new core
    core2 = _core(tmp_path, router=router, fetcher=fetcher)
    assert core2.research.store.get(resp.metadata["research"]["research_run_id"])["state"] == "TIMED_OUT"
    again, _ = _chat(core, "幫我研究 JEV https://alpha.example/jev", "k-dl-once-1", thread=thread["id"])
    assert again.metadata["turn"]["replayed"] and again.metadata["research"]["state"] == "TIMED_OUT"
    assert len(router.calls) == calls and len(_runs(core)) == 1


def test_successful_run_records_no_deadline_event(tmp_path: Path) -> None:
    core = _core(tmp_path)
    resp, _ = _chat(core, "幫我研究 JEV https://alpha.example/jev", "k-dl-ok-001")
    [run] = _runs(core)
    assert run["state"] == "COMPLETED" and run["deadline"]["abandoned"] == []
    assert run["deadline"]["max_seconds"] == R.BUDGET["max_seconds"]
    assert _terminal_events(core, resp.run_id) == ["research.completed"]


# ------------------------------------------------------------------ B2 bilingual


def _locale(loc: str) -> dict:
    return json.loads((UI / "locales" / loc / "home.json").read_text("utf-8"))["research"]


def _flat(d: dict, prefix: str = "") -> set[str]:
    out = set()
    for k, v in d.items():
        out |= _flat(v, f"{prefix}{k}.") if isinstance(v, dict) else {prefix + k}
    return out


def test_research_copy_has_the_same_keys_in_both_languages() -> None:
    zh, en = _locale("zh-TW"), _locale("en")
    assert _flat(zh) == _flat(en)
    for block, codes in (("state", R.STATES), ("stop", R.STOP_REASONS), ("limit", R.LIMITATION_CODES),
                         ("source", R.SOURCE_STATES), ("trust", R.TRUST_CLASSES), ("claim", R.CLAIM_STATUSES)):
        for code in codes:
            assert code in zh[block] and code in en[block], (block, code)
    for code in R.FAILURE_CODES:
        assert code in zh["failure"] and code in en["failure"], code
    assert zh["trust"]["UNVERIFIED_LEGACY"] == "來源尚未核驗" and en["trust"]["UNVERIFIED_LEGACY"] == "Source not yet verified"

    def values(d: dict) -> list[str]:
        return [x for v in d.values() for x in (values(v) if isinstance(v, dict) else [v])]

    raw = [v for v in values(zh) if re.search(r"[A-Z]{3,}_[A-Z]", v)]
    assert raw == []  # no internal code shown to a person as copy


def test_chinese_answer_footer_has_no_raw_english_codes(tmp_path: Path) -> None:
    from sai.connectors.web.fetch import FetchError

    fetcher = FakeFetcher(TEXTS, errors={"https://down.example/x": FetchError("TIMEOUT", "slow")})
    core = _core(tmp_path, fetcher=fetcher, router=Scripted(answer="找到了 [S1]。"))
    zh, _ = _chat(core, "幫我研究 JEV https://alpha.example/jev https://down.example/x", "k-l10n-zh-1")
    footer = zh.text.split("研究限制")[1]
    assert "down.example" in footer and "逾時" in footer
    assert not re.search(r"[A-Z]{2,}_[A-Z]|TIMEOUT|SOURCE_FAILURE", footer)
    en, _ = _chat(core, "research JEV https://alpha.example/jev https://down.example/x", "k-l10n-en-1")
    assert "Research limits" in en.text and "timed out" in en.text.split("Research limits")[1]


def test_limitations_are_codes_the_ui_translates(tmp_path: Path) -> None:
    core = _core(tmp_path)
    resp, _ = _chat(core, "幫我研究 JEV https://alpha.example/jev", "k-l10n-code")
    assert resp.metadata["research"]["limitations"] == ["NO_SEARCH"]
    assert _runs(core)[0]["limitations"] == ["NO_SEARCH"]
    panel = (UI / "features" / "home" / "ResearchPanel.tsx").read_text("utf-8")
    assert "research.limit." in panel and "research.failure." in panel and "research.trust." in panel


def test_localized_early_answers(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setitem(R.BUDGET, "max_seconds", 0)
    core = _core(tmp_path)
    zh, _ = _chat(core, "幫我研究 JEV", "k-l10n-to-zh")
    en, _ = _chat(core, "research JEV transmission", "k-l10n-to-en")
    assert re.search(r"[一-鿿]", zh.text) and not re.search(r"[A-Z]{3,}_", zh.text)
    assert not re.search(r"[一-鿿]", en.text) and "time limit" in en.text


# ------------------------------------------------------------------ B4 trust / citation / isolation

WS = "workspace.local-default"
CONV_RUN = "run_0123456789ab"


def _core_with_candidates(tmp_path: Path, router=None, ws: str = WS):
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand")
    growth = GrowthEventStore(persist=True, persist_dir=tmp_path / "grow")
    plane = CognitivePlane(UniverseRef.for_workspace(ws), candidates=store, growth=growth, run_id=CONV_RUN)
    svc = GrowthService(workspace_id=ws, candidates=store, growth=growth, enabled=True)
    rs = ResearchStore(persist=True, persist_dir=tmp_path / "research")
    core = SaiCore(router=router or Scripted(answer="Answer [S1] [S2]."), prefer_mock=False, development_mode=False,
                   growth=svc, workspace_id=ws, research_store=rs,
                   read_now=ReadNowService(fetcher=FakeFetcher(TEXTS), store=ReadNowStore(persist=False)))
    return core, plane, svc


def _candidate_rows(run: dict) -> dict[str, dict]:
    return {s["title"]: s for s in run["sources"] if s.get("acquisition_mode") == "CANDIDATE_RECALL"}


def test_recalled_candidates_keep_their_own_trust_class(tmp_path: Path) -> None:
    core, plane, svc = _core_with_candidates(tmp_path)
    q = "M1 file:abc: Culex mosquitoes carry the heron virus."
    plane.propose_concept(canonical_name="Heron virus legacy", provenance={"origin": "SOURCE_GROUNDED", "run_id": CONV_RUN})
    plane.propose_concept(canonical_name="Heron virus checked", provenance={
        "origin": "SOURCE_GROUNDED", "run_id": CONV_RUN, "source_refs": ["file:abc"], "support": q,
        "locator": "page:2", "source_authority": "USER_SUPPLIED", "representation": "file"})
    plane.propose_concept(canonical_name="Heron virus user", provenance={"origin": "USER_STATEMENT", "run_id": CONV_RUN})
    plane.propose_concept(canonical_name="Heron virus inference",
                          provenance={"origin": "ASSISTANT_INFERENCE", "run_id": CONV_RUN})
    conf = plane.propose_concept(canonical_name="Egret fever confirmed",
                                 provenance={"origin": "USER_STATEMENT", "run_id": CONV_RUN})
    svc.confirm(conf.id)
    resp, _ = _chat(core, "幫我研究 heron virus", "k-trust-0001")
    conf_resp, _ = _chat(core, "幫我研究 egret fever", "k-trust-0002")  # recall shows at most 4 per turn
    run = next(r for r in _runs(core) if r["client_turn_id"] == "k-trust-0001")
    conf_run = next(r for r in _runs(core) if r["client_turn_id"] == "k-trust-0002")
    rows = {**_candidate_rows(run), **_candidate_rows(conf_run)}
    assert len(rows) == 5, run["sources"]
    assert rows["Heron virus legacy"]["trust"] == "UNVERIFIED_LEGACY"
    assert rows["Heron virus legacy"]["state"] == "UNVERIFIED_LEGACY"
    assert rows["Heron virus checked"]["trust"] == "SOURCE_GROUNDED"
    assert rows["Heron virus user"]["trust"] == "USER_STATEMENT"
    assert rows["Heron virus inference"]["trust"] == "MODEL_INFERENCE"
    assert rows["Egret fever confirmed"]["trust"] == "USER_STATEMENT"
    assert rows["Egret fever confirmed"]["candidate_status"] == "CONFIRMED"
    # 「來源尚未核驗」 only where grounding_status says UNVERIFIED
    assert [t for t, r in rows.items() if r["trust"] == "UNVERIFIED_LEGACY"] == ["Heron virus legacy"]
    for r in rows.values():
        assert r.get("cite_id") is None and r["state"] != "ACQUIRED_CURRENT_RUN"
        assert r.get("verification_state") != "PLATFORM_VERIFIED" and r.get("authority") != "PLATFORM_VERIFIED"
    # Candidates never become this run's [S#]: nothing was acquired, so no citation survives
    assert resp.metadata["citations"] == []
    assert conf_resp.metadata["citations"] == []
    summary = {s["title"]: s for s in conf_resp.metadata["research"]["sources"] if s.get("title")}
    assert summary["Egret fever confirmed"]["trust"] == "USER_STATEMENT"
    assert summary["Egret fever confirmed"]["candidate_status"] == "CONFIRMED"


def test_edited_candidate_lineage_is_not_current_support(tmp_path: Path) -> None:
    core, plane, svc = _core_with_candidates(tmp_path)
    old_quote = "M1 file:abc: The heron virus survey starts on the north ridge."
    c = plane.propose_concept(canonical_name="Heron virus survey", description="Survey on the north ridge.",
                              provenance={"origin": "SOURCE_GROUNDED", "run_id": CONV_RUN, "source_refs": ["file:abc"],
                                          "support": old_quote, "locator": "page:7",
                                          "source_authority": "USER_SUPPLIED", "representation": "file"})
    svc.revise(c.id, fields={"description": "Heron virus survey starts near the lake."}, expected_revision=0)
    _chat(core, "幫我研究 heron virus survey", "k-trust-edit")
    [run] = _runs(core)
    row = _candidate_rows(run)["Heron virus survey"]
    assert row["trust"] == "USER_STATEMENT" and row.get("cite_id") is None
    blob = json.dumps(run["sources"], ensure_ascii=False)
    assert "north ridge" not in blob and "page:7" not in blob and "revised_from" not in blob


def test_ledger_keeps_quote_relation_independence_and_verification_apart(tmp_path: Path) -> None:
    entries = [{"claim": "Culex spreads JEV.", "source": "S1", "relation": "SUPPORTS", "quote": QUOTE},
               {"claim": "Culex spreads JEV.", "source": "S2", "relation": "SUPPORTS",
                "quote": "Culex mosquitoes spread Japanese encephalitis virus"}]
    core = _core(tmp_path, router=Scripted(ledger={"entries": entries}))
    _chat(core, "幫我研究 JEV https://alpha.example/jev https://delta.example/jev", "k-layers-01")
    [run] = _runs(core)
    for row in run["ledger"]:
        assert row["quote_found"] is True                      # 1. quote exists in acquired text
        assert row["relation_origin"] == "MODEL_DERIVED"       # 2. support is the model's reading
        assert row["group"].startswith("web:")                 # 3. independence is a publisher group
        assert row["external_verification"] == "NOT_PERFORMED"  # 4. truth was never checked
        assert row["authority"] == "UNKNOWN" and row["verification_state"] == "UNKNOWN"
    [claim] = run["claims"]
    assert claim["status"] == "TEXTUALLY_SUPPORTED_MULTI_GROUP" and claim["external_verification"] == "NOT_PERFORMED"
    assert "PLATFORM_VERIFIED" not in json.dumps(run)


def test_research_history_is_workspace_isolated(tmp_path: Path) -> None:
    rs = ResearchStore(persist=True, persist_dir=tmp_path / "research")

    def core_for(ws: str) -> SaiCore:
        return SaiCore(router=Scripted(answer="Old [S1]."), prefer_mock=False, development_mode=False,
                       growth_enabled=False, workspace_id=ws, research_store=rs,
                       read_now=ReadNowService(fetcher=FakeFetcher(TEXTS), store=ReadNowStore(persist=False)))

    mine, other = core_for(WS), core_for("workspace.other")
    _chat(mine, "幫我研究 JEV https://alpha.example/jev", "k-iso-mine1")
    [old] = _runs(mine)
    src = next(s for s in old["sources"] if s.get("content_hash"))
    assert _runs(other) == []
    assert other.research_cancel(research_run_id=old["research_run_id"]) is None
    assert other.research_cancel(client_turn_id="k-iso-mine1") is None
    resp, _ = _chat(other, "幫我研究 JEV 再看一次", "k-iso-other",
                    research_references=[old["research_run_id"]],
                    research_reinclude=[{"research_run_id": old["research_run_id"], "content_hash": src["content_hash"]}])
    [theirs] = _runs(other)
    assert theirs["historical_references"] == [] and resp.metadata["citations"] == []
    assert not [s for s in theirs["sources"] if s["state"] == "ACQUIRED_CURRENT_RUN"]
    assert rs.get(old["research_run_id"])["cancellation_requested_at"] is None


def test_detail_endpoint_redacts_and_checks_workspace(tmp_path: Path, monkeypatch) -> None:
    from http.server import ThreadingHTTPServer
    import urllib.error
    import urllib.request

    from sai.runtime import server as server_module

    core = _core(tmp_path)
    secret = "sk-ant-api03-" + "A" * 40
    _chat(core, f"幫我研究 JEV {secret} https://alpha.example/jev", "k-redact-01")
    [run] = _runs(core)
    other = ResearchStore(persist=False)
    other.save({"research_run_id": "rr_aaaaaaaaaaaa", "workspace_id": "workspace.other", "state": "COMPLETED"})
    core.research.store.save(dict(other.get("rr_aaaaaaaaaaaa")))
    monkeypatch.setattr(server_module, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    h = {"Origin": "http://localhost:5173"}
    try:
        detail = urllib.request.urlopen(urllib.request.Request(f"{base}/v1/research/{run['research_run_id']}", headers=h),
                                        timeout=10).read().decode()
        assert secret not in detail
        listing = urllib.request.urlopen(urllib.request.Request(f"{base}/v1/research?limit=10", headers=h),
                                         timeout=10).read().decode()
        assert secret not in listing and "rr_aaaaaaaaaaaa" not in listing
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(urllib.request.Request(f"{base}/v1/research/rr_aaaaaaaaaaaa", headers=h), timeout=10)
        assert err.value.code == 404
        from tests.test_runtime_settings_002 import _post

        status, _ = _post(f"{base}/v1/research/cancel", {"research_run_id": "rr_aaaaaaaaaaaa"})
        assert status == 404
    finally:
        httpd.shutdown()


def test_research_respects_the_link_reading_switch(tmp_path: Path) -> None:
    """Found while preparing 004B.1: research read links even with read_now.enabled off
    (also the prefer_mock default). It now follows the same switch as Read-Now."""
    fetcher = FakeFetcher(TEXTS)
    core = SaiCore(router=Scripted(), prefer_mock=False, development_mode=False, growth_enabled=False,
                   research_store=ResearchStore(persist=False),
                   read_now=ReadNowService(enabled=False, fetcher=fetcher, store=ReadNowStore(persist=False)))
    resp, _ = _chat(core, "幫我研究 JEV https://alpha.example/jev", "k-read-off1")
    [run] = _runs(core)
    assert fetcher.calls == [] and run["sources"][0]["failure_code"] == "READING_DISABLED"
    assert "讀取連結功能已關閉" in resp.text and resp.metadata["citations"] == []


def test_ui_consumes_the_switch_at_send_and_places_the_banner_above_the_input() -> None:
    # V4-M1: SaiHome's conversation logic moved unchanged into useConversation.ts.
    home = (UI / "features" / "home" / "useConversation.ts").read_text("utf-8") + (UI / "features" / "home" / "SaiHome.tsx").read_text("utf-8")
    submit = home[home.index("const submit = useCallback"):]
    send_at = submit.index("lastSend.current = sent")
    assert "setResearchArmed(false)" in submit[send_at:send_at + 400]  # OFF as soon as it is sent
    assert "prev?.research && prev.text === text" in submit  # a resend of the same text stays that research turn
    css = (UI / "features" / "home" / "home.css").read_text("utf-8")
    assert ".sai-composer:has(> .sai-research__live)" in css  # found in the 004B.1 browser smoke

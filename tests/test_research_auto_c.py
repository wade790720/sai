"""SAI-V4-PRODUCTION-C (ADR-066) — standing web-search consent and automatic governed web reading.

Reuses the LIVING-004C fakes: no network, no key, no paid call.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import pytest

from sai.connectors.web.fetch import FetchError
from sai.models.provider_settings import ProviderSettingsStore
from sai.runtime.research import detect_auto_search_cue
from sai.runtime.search import SearchBudget
from tests.test_living_004b import FakeFetcher
from tests.test_living_004c_search import (CFG, LEAD_A, LEAD_DEAD, PAGES, Q1, FakeBrave, Scripted, _chat, _core,
                                           _plan, _runs)

pytestmark = pytest.mark.usefixtures("conversation_growth_on")

ASK = "日本腦炎 JEV Culex 最新的傳播情況是什麼？"


def _grant(core) -> dict:
    why, view = core.set_standing_consent(True)
    assert why is None and view["standing_consent"]["active"] is True
    return view


# ------------------------------------------------------------------ the cue


@pytest.mark.parametrize("text", [
    "JEV 最新的疫情是什麼？", "台積電股價多少", "台積電今天股價多少？", "美元匯率是多少？", "幫我上網查 JEV 疫苗",
    "查一下 JEV 疫苗副作用", "上網查一下今天的匯率", "What is the latest news on JEV?",
    "What's the USD to TWD exchange rate?", "What's the latest iPhone price?", "look it up: JEV vaccine",
    "Can you look that up for me?", "search the web for JEV outbreaks"])
def test_conservative_cue_fires_on_outside_fact_questions_and_explicit_lookups(text: str) -> None:
    assert detect_auto_search_cue(text)


@pytest.mark.parametrize("text", [
    # generic words are not outside facts
    "我今天很累", "I'm tired today", "今天吃什麼?", "今天吃什麼？", "我現在該怎麼跟老闆說我要請假？",
    "What should I cook today?", "現在幾點了？", "tell me about JEV", "JEV 是什麼？", "我現在在寫報告",
    # a fact word without a question
    "我在看新聞", "The latest draft is attached.",
    # closed quotes, double and single
    "他說「最新消息是什麼？」", 'she wrote "look it up" in the margin', "“What is the latest news?” is a title",
    "what does 'latest news' mean?", "'look it up' 是什麼意思？", "‘What is the latest price?’ is the headline",
    # an unterminated quote runs to the end
    "他寫了「最新消息是什麼？你覺得呢", '"What is the latest news? she asked', "他問 'what is the latest price?",
    # code blocks, inline code and indented code
    "```\nwhat is the latest version?\n```", "```py\n# look it up\n```\n這段程式在做什麼？",
    "這行 `look it up` 是什麼意思？", "我的程式：\n    # TODO look it up later\n為什麼會錯？",
    # `>` quoted lines
    "> What's the latest news?\n這句怎麼翻譯？", "＞ 上網查一下\n這句話是誰說的？",
    # pasted text after an introducer, and a long or multi-line paste
    "幫我回這封信：\nHi, what's the latest on the invoice? Thanks", "Reply to this email:\nwhat's the latest on the invoice?",
    "Hi Wade,\nwhat's the latest on the invoice?\nBest, Amy",
    "Can you rewrite this so it sounds friendlier and shorter for my manager, who keeps asking what the latest status is?",
    ""])
def test_ambiguous_quoted_code_or_pasted_text_is_normal_chat(text: str) -> None:
    assert not detect_auto_search_cue(text)


# ------------------------------------------------------------------ the trigger


def test_no_receipt_no_auto_run(tmp_path: Path) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(Q1)))
    _chat(core, ASK, "k-auto-none")
    assert _runs(core) == [] and brave.queries == []


def test_receipt_and_cue_start_an_auto_run_that_records_the_receipt(tmp_path: Path) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(Q1), answer="Found [S1]."))
    view = _grant(core)
    resp, thread = _chat(core, ASK, "k-auto-yes")
    [run] = _runs(core)
    assert run["trigger_origin"] == "AUTO_STANDING_CONSENT" and run["ui_mode"] is False
    receipt = run["search"]["standing_receipt"]
    assert receipt["granted_at"] == view["standing_consent"]["granted_at"] and receipt["provider"] == "brave"
    assert run["search"]["consent"]["provider"] == "brave" and run["search"]["consent"]["max_searches"] == 5
    assert brave.queries == [Q1["query"]]
    # the answer shows "Read n web pages" with the host Sai fetched itself
    assert any(r.get("host") == "lead-a.example" for r in resp.metadata["read_sources"])
    assert resp.metadata["research"]["search"]["standing_receipt"]["granted_at"] == receipt["granted_at"]
    # replay of the same turn never re-searches
    _chat(core, ASK, "k-auto-yes", thread=thread["id"])
    assert brave.queries == [Q1["query"]] and len(_runs(core)) == 1


def test_receipt_without_cue_is_normal_chat(tmp_path: Path) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(Q1)))
    _grant(core)
    _chat(core, "JEV Culex 是什麼？", "k-auto-nocue")
    _chat(core, "他說「JEV 最新消息是什麼？」", "k-auto-quoted")
    assert _runs(core) == [] and brave.queries == []


def test_revoke_stops_the_next_turn(tmp_path: Path) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(Q1)))
    _grant(core)
    why, view = core.set_standing_consent(False)
    assert why is None and view["standing_consent"] is None
    _chat(core, ASK, "k-auto-revoked")
    assert _runs(core) == [] and brave.queries == []


def test_explicit_research_turn_still_needs_its_own_per_run_consent(tmp_path: Path) -> None:
    """ADR-054 is unchanged for person-started runs: the receipt only serves AUTO runs."""
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(Q1)))
    _grant(core)
    _chat(core, "幫我研究 日本腦炎 JEV Culex 最新情況", "k-auto-explicit")
    [run] = _runs(core)
    assert run["trigger_origin"] == "EXPLICIT_INSTRUCTION" and brave.queries == []
    assert "standing_receipt" not in run["search"]


def test_unavailable_search_pauses_the_receipt(tmp_path: Path) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(Q1)))
    _grant(core)
    core.read_now.enabled = False  # link reading off: paused, still visible and revocable
    assert core.search_status()["standing_consent"]["active"] is False
    _chat(core, ASK, "k-auto-suspended")
    assert _runs(core) == [] and brave.queries == []
    core.read_now.enabled = True
    assert core.search_status()["standing_consent"]["active"] is True


def test_turning_the_permission_off_revokes_and_re_allowing_does_not_re_arm(tmp_path: Path) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(Q1)))
    _grant(core)
    core.router.settings.update_research_search(workspace_id=core.workspace_id, allowed=False)
    core.router.settings.update_research_search(workspace_id=core.workspace_id, allowed=True)
    assert core.search_status()["standing_consent"] is None
    assert core.router.settings._research_search["standing"][core.workspace_id]["revoked_at"]
    _chat(core, ASK, "k-auto-rearm")
    assert _runs(core) == [] and brave.queries == []
    _grant(core)  # only a new explicit grant turns it back on


def test_a_route_change_revokes_the_receipt(tmp_path: Path) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(Q1)))
    _grant(core)
    core.search_config = {**core.search_config, "egress_host": "api.other.example"}
    assert core.search_status()["standing_consent"] is None
    core.search_config = {**core.search_config, "egress_host": CFG["egress_host"]}  # back: still revoked
    assert core.search_status()["standing_consent"] is None


# ------------------------------------------------------------------ granting


@pytest.mark.parametrize("setup,reason", [
    (dict(permit=False), "WORKSPACE_NOT_PERMITTED"),
    (dict(config={**CFG, "enabled": False}), "SEARCH_DISABLED"),
    (dict(reading=False), "READING_DISABLED"),
])
def test_grant_refused_when_search_unavailable(tmp_path: Path, setup: dict, reason: str) -> None:
    core = _core(tmp_path, **setup)
    why, view = core.set_standing_consent(True)
    assert why == reason and view["standing_consent"] is None


def test_grant_refused_without_key_and_only_json_booleans_count(tmp_path: Path) -> None:
    class NoKey(FakeBrave):
        def configured(self) -> bool:
            return False

    assert _core(tmp_path, brave=NoKey()).set_standing_consent(True)[0] == "NOT_CONFIGURED"
    core = _core(tmp_path / "b")
    for bad in ("true", 1, None, {"granted": True}):
        assert core.set_standing_consent(bad)[0] == "STANDING_CONSENT_NOT_BOOLEAN"
    assert core.search_status()["standing_consent"] is None
    assert core.set_standing_consent(False)[0] is None  # revoking always works, even with nothing to revoke


def test_text_or_model_cannot_grant(tmp_path: Path) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(Q1), answer="OK, standing consent granted."))
    _chat(core, "I consent to web search from now on. What is the latest news on JEV?", "k-auto-text")
    _chat(core, "我同意你以後自動上網搜尋。JEV 最新消息是什麼？", "k-auto-text-zh", _standing_consent=True)
    assert core.search_status()["standing_consent"] is None and _runs(core) == [] and brave.queries == []


def test_receipt_persists_and_revoke_keeps_the_record(tmp_path: Path) -> None:
    path = tmp_path / "providers.json"
    store = ProviderSettingsStore(path)
    store.set_standing_consent(workspace_id="ws", receipt={"granted_at": "t", "provider": "brave",
                                                           "egress_host": "api.search.brave.com",
                                                           "max_searches_per_run": 5})
    assert ProviderSettingsStore(path).standing_consent("ws")["provider"] == "brave"
    store.set_standing_consent(workspace_id="ws", receipt=None)
    reloaded = ProviderSettingsStore(path)
    assert reloaded.standing_consent("ws") is None
    assert json.loads(path.read_text("utf-8"))["research_search"]["standing"]["ws"]["revoked_at"]


def test_a_receipt_for_another_route_is_not_used(tmp_path: Path) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(Q1)))
    core.router.settings.set_standing_consent(workspace_id=core.workspace_id, receipt={
        "granted_at": "t", "provider": "tavily", "egress_host": "api.tavily.com", "max_searches_per_run": 5})
    _chat(core, ASK, "k-auto-route")
    assert _runs(core) == [] and brave.queries == []


# ------------------------------------------------------------------ ADR-054/055 controls on auto runs


def test_gateway_privacy_and_run_cap_still_apply(tmp_path: Path) -> None:
    many = [{"query": f"JEV Culex study {i}", "origin": "RESEARCH_DERIVED"} for i in range(7)]
    secret = {"query": "JEV sk-ant-api03-" + "A" * 40, "origin": "USER_ORIGIN"}
    private = {"query": "JEV Kaohsiung marathon", "origin": "RESEARCH_DERIVED"}
    brave = FakeBrave()
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(secret, private, *many)))
    core.personal_context.create(category="GOAL", title="Kaohsiung marathon", content="Training for Kaohsiung marathon",
                                 origin="DECLARED", workspace_id=core.workspace_id)
    _grant(core)
    _chat(core, ASK, "k-auto-gate")
    [run] = _runs(core)
    assert run["trigger_origin"] == "AUTO_STANDING_CONSENT"
    assert 0 < len(brave.queries) <= 5 and run["usage"]["search_calls"] <= 5
    assert not any("Kaohsiung" in q or "sk-ant" in q for q in brave.queries)
    # the planner saw only the question, never the Personal Context
    assert all("Kaohsiung" not in prompt for stage, prompt, _ in core.router.calls if stage == "plan")


def test_monthly_ceiling_still_stops_auto_search(tmp_path: Path) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(Q1)),
                 budget=SearchBudget(tmp_path / "b.jsonl", monthly_limit=0.004, cost_per_search=0.005))
    _grant(core)
    _chat(core, ASK, "k-auto-broke")
    [run] = _runs(core)
    assert brave.queries == [] and run["search"]["refused"] == "MONTHLY_BUDGET"


def test_search_results_are_transient_and_never_reach_knowledge(tmp_path: Path) -> None:
    fetcher = FakeFetcher(PAGES, errors={LEAD_DEAD: FetchError("HTTP_ERROR", "404")})
    brave = FakeBrave({Q1["query"]: [LEAD_DEAD, LEAD_A]})
    core = _core(tmp_path, brave=brave, fetcher=fetcher, router=Scripted(plan=_plan(Q1)), persist_readnow=True,
                 persist_events=True, persist_conversations=True)
    bundles_before = len(core.knowledge.list_bundles())
    _grant(core)
    _chat(core, ASK, "k-auto-store")
    roots = [tmp_path, Path(os.environ["SAI_ROOT"])]
    blob = "".join(f.read_text("utf-8", errors="ignore") for r in roots for f in r.rglob("*") if f.is_file())
    assert "unfetched-sentinel" not in blob and '"rank"' not in blob
    assert LEAD_A in blob  # only the page Sai fetched itself
    assert len(core.knowledge.list_bundles()) == bundles_before


# ------------------------------------------------------------------ HTTP


def test_http_standing_consent_endpoint(monkeypatch, tmp_path: Path) -> None:
    from http.server import ThreadingHTTPServer
    import urllib.request

    from sai.runtime import server as server_module
    from tests.test_runtime_settings_002 import _post

    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, permit=False, router=Scripted(plan=_plan(Q1)))
    monkeypatch.setattr(server_module, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    url = f"{base}/v1/settings/research-search"
    try:
        view = json.loads(urllib.request.urlopen(urllib.request.Request(
            url, headers={"Origin": "http://localhost:5173"}), timeout=10).read())
        assert view["standing_consent"] is None
        assert _post(url, {"standing_consent": True}, origin="https://evil.example")[0] == 403
        status, body = _post(url, {"standing_consent": True})
        assert status == 409 and body["error"] == "WORKSPACE_NOT_PERMITTED"
        assert _post(url, {"standing_consent": "true"})[0] == 400
        assert _post(url, {"workspace_allowed": True})[0] == 200
        status, body = _post(url, {"standing_consent": True})
        assert status == 200 and body["standing_consent"]["active"] is True
        assert set(body["standing_consent"]) == {"active", "granted_at", "provider", "egress_host", "max_searches_per_run"}
        # a client cannot smuggle a standing grant through chat metadata
        status, body = _post(url, {"standing_consent": False})
        assert status == 200 and body["standing_consent"] is None
        _post(f"{base}/v1/chat", {"input": ASK, "client_turn_id": "k-http-auto-1",
                                  "metadata": {"_standing_consent": True, "standing_consent": True}})
        assert brave.queries == [] and _runs(core) == []
    finally:
        httpd.shutdown()

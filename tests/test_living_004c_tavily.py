"""LIVING-004C — Tavily as the search provider (ADR-055), MOCK transport only.

TavilySearchAdapter reuses every 004C control: Query Gateway, privacy gate,
per-run consent, SafeFetcher-only citations, transient results. Budget is in
Tavily credits (basic search = 1), never the Brave USD formula, and never mixed
with model usage. The Brave adapter is kept. No real Tavily call anywhere: a
sentinel httpx transport stands in for the network. TEST-ISOLATION-001/002.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest
import yaml

from sai.runtime import search as S
from sai.runtime.core import SaiCore
from sai.runtime.read_now import ReadNowService, ReadNowStore
from sai.runtime.research import ResearchStore
from sai.runtime.search import SearchBudget, TavilySearchAdapter
from tests.test_living_004b import TEXTS, FakeFetcher, _chat, _runs
from tests.test_living_004c_search import Scripted, _plan

WS = "workspace.local-default"
GRANT = {"granted": True, "provider": "tavily", "egress_host": "api.tavily.com", "max_searches": 5}
LEAD = "https://lead-t.example/jev"
PAGES = {**TEXTS, LEAD: ("Lead T", "Japanese encephalitis virus spreads through Culex mosquitoes in rice fields.")}
BODY = {"query": "q", "results": [
    {"url": LEAD, "title": "TAVILY-TITLE-SENTINEL", "content": "TAVILY-CONTENT-SENTINEL", "score": 0.9,
     "raw_content": None},
    {"url": "ftp://bad.example/x", "title": "bad"}], "answer": None, "usage": {"credits": 1}, "request_id": "req-1"}


class Wire:
    """Sentinel transport: records every request that would leave Sai."""

    def __init__(self, status: int = 200, body: dict = BODY) -> None:
        self.status, self.body, self.requests = status, body, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status, json=self.body)

    def bodies(self) -> list[dict]:
        return [json.loads(r.content) for r in self.requests]


# ------------------------------------------------------------------ config / key loading


def _sandbox_config_with_search(enabled: bool) -> dict:
    """The sandbox copy of config/sai.yaml with the search gate set by the test.
    Whether the shipped file has search on or off is the Owner's choice, not a contract."""
    path = Path(os.environ["SAI_ROOT"]) / "config" / "sai.yaml"
    raw = yaml.safe_load(path.read_text("utf-8")) or {}
    raw.setdefault("research", {}).setdefault("search", {})["enabled"] = enabled
    path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    return S.search_config()


def test_repo_defaults_select_tavily_and_keep_brave() -> None:
    cfg = S.search_config()  # the repo's config/sai.yaml; its on/off gate is not asserted here
    assert cfg["provider"] == "tavily" and cfg["egress_host"] == "api.tavily.com"
    assert cfg["key_env"] == "TAVILY_API_KEY" and cfg["budget_unit"] == "credits"
    assert cfg["cost_per_search"] == 1 and cfg["monthly_budget"] == 1000 and cfg["search_depth"] == "basic"
    assert isinstance(S.build_adapter(cfg), TavilySearchAdapter)
    brave = S.config_for("brave")
    assert isinstance(S.build_adapter(brave), S.BraveSearchAdapter) and brave["budget_unit"] == "usd"


def test_key_is_read_from_the_root_env_local_and_never_overrides_process_env(tmp_path: Path, monkeypatch) -> None:
    from sai.models import secrets

    root = tmp_path / "root"
    (root / "config").mkdir(parents=True)
    (root / "config" / "sai.yaml").write_text("{}\n", encoding="utf-8")
    (root / ".env.local").write_text("TAVILY_API_KEY=tvly-from-env-local\n", encoding="utf-8")
    monkeypatch.setenv("SAI_ROOT", str(root))
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    secrets.reset_dotenv_cache_for_tests()
    assert TavilySearchAdapter().configured() and secrets.get_api_key("TAVILY_API_KEY") == "tvly-from-env-local"
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-from-process")
    secrets.reset_dotenv_cache_for_tests()
    assert secrets.get_api_key("TAVILY_API_KEY") == "tvly-from-process"  # process env wins
    secrets.reset_dotenv_cache_for_tests()


def test_tavily_key_is_stripped_in_normal_tests() -> None:
    from tests.sandbox import credential_env_names

    assert "TAVILY_API_KEY" in credential_env_names() and "TAVILY_API_KEY" not in os.environ


# ------------------------------------------------------------------ adapter (sentinel transport)


def test_tavily_request_is_exactly_one_minimal_basic_post(monkeypatch) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test-sentinel")
    wire = Wire()
    resp = TavilySearchAdapter(transport=httpx.MockTransport(wire)).search("Japanese encephalitis transmission")
    [req] = wire.requests
    assert req.method == "POST" and str(req.url) == "https://api.tavily.com/search"
    assert json.loads(req.content) == {"query": "Japanese encephalitis transmission", "search_depth": "basic",
                                       "max_results": 5, "include_answer": False, "include_raw_content": False,
                                       "include_images": False, "include_favicon": False, "auto_parameters": False,
                                       "include_usage": True}
    assert req.headers["Authorization"] == "Bearer tvly-test-sentinel"
    extra = {k.lower() for k in req.headers} - {"authorization", "content-type", "content-length", "host",
                                                "user-agent", "accept", "accept-encoding", "connection"}
    assert extra == set(), extra
    assert resp.status == "OK" and resp.billed is True and resp.cost == 1.0
    assert resp.leads == [S.SearchLead(LEAD, 0)]  # URL + rank only; ftp dropped
    assert "SENTINEL" not in repr(resp) and "tvly-" not in repr(resp)


def test_tavily_never_asks_for_advanced_depth(monkeypatch) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-x")
    wire = Wire()
    TavilySearchAdapter(search_depth="advanced", transport=httpx.MockTransport(wire)).search("JEV")
    assert wire.bodies()[0]["search_depth"] == "basic"  # 2 credits would break the 1-credit budget unit


@pytest.mark.parametrize("status", [400, 401, 422, 429, 432, 433, 500])
def test_tavily_errors_are_truthful_and_never_retried(monkeypatch, status: int) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-x")
    wire = Wire(status=status, body={"detail": {"error": "x"}})
    resp = TavilySearchAdapter(transport=httpx.MockTransport(wire)).search("JEV")
    assert (resp.status, resp.error_code, resp.billed) == ("ERROR", f"HTTP_{status}", None) and len(wire.requests) == 1


def test_tavily_without_key_sends_nothing(monkeypatch) -> None:
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    wire = Wire()
    adapter = TavilySearchAdapter(transport=httpx.MockTransport(wire))
    assert not adapter.configured() and adapter.search("JEV").error_code == "NOT_CONFIGURED" and wire.requests == []


# ------------------------------------------------------------------ credits budget


def test_credit_budget_uses_provider_reported_credits_and_is_per_provider(tmp_path: Path) -> None:
    path = tmp_path / "budget.jsonl"
    tav = SearchBudget(path, monthly_limit=3, cost_per_search=1, unit="credits", provider="tavily")
    brave = SearchBudget(path, monthly_limit=5, cost_per_search=0.005, unit="usd", provider="brave")
    r1 = tav.reserve("rr_1")
    assert tav.settle(r1, "BILLED", actual=2) == 2 and tav.spent() == 2  # what Tavily reported, not a formula
    brave.settle(brave.reserve("rr_1"), "BILLED")
    assert tav.spent() == 2 and brave.spent() == 0.005  # never mixed across providers or units
    # after a restart both re-read the SAME ledger file: still kept apart
    assert SearchBudget(path, monthly_limit=3, cost_per_search=1, unit="credits", provider="tavily").spent() == 2
    assert SearchBudget(path, monthly_limit=5, cost_per_search=0.005, unit="usd", provider="brave").spent() == 0.005
    r2 = tav.reserve("rr_1")
    assert r2 and tav.reserve("rr_1") is None  # 2 + 1 = 3 reserved: the ceiling holds before sending
    assert tav.settle(r2, "UNKNOWN") == 1 and tav.settle(r2, "NOT_BILLED") == 1  # settled once
    rows = [json.loads(x) for x in path.read_text("utf-8").splitlines()]
    assert {r["unit"] for r in rows if r["provider"] == "tavily"} == {"credits"}


# ------------------------------------------------------------------ end to end through SaiCore


def _core(tmp_path: Path, monkeypatch, *, wire: Wire, plan: dict, config=None, permit=True, key=True) -> SaiCore:
    if key:
        monkeypatch.setenv("TAVILY_API_KEY", "tvly-test-sentinel")
    core = SaiCore(router=Scripted(plan=plan, answer="Found [S1]."), prefer_mock=False, development_mode=False,
                   growth_enabled=False, research_store=ResearchStore(persist=True, persist_dir=tmp_path / "research"),
                   read_now=ReadNowService(fetcher=FakeFetcher(PAGES),
                                           store=ReadNowStore(persist=True, root=tmp_path / "readnow")),
                   search_adapter=TavilySearchAdapter(transport=httpx.MockTransport(wire)),
                   search_config=config or S.config_for("tavily", enabled=True),
                   search_budget=SearchBudget(tmp_path / "budget.jsonl", monthly_limit=1000, cost_per_search=1,
                                              unit="credits", provider="tavily"),
                   persist_events=True, persist_conversations=True)
    if permit:
        core.router.settings.update_research_search(workspace_id=WS, allowed=True)
    return core


def test_tavily_end_to_end_consent_gateway_safefetcher_and_credits(tmp_path: Path, monkeypatch) -> None:
    wire = Wire()
    plan = _plan({"query": "Japanese encephalitis transmission", "origin": "NORMALIZED"},
                 {"query": "JEV Kaohsiung marathon", "origin": "RESEARCH_DERIVED"})
    core = _core(tmp_path, monkeypatch, wire=wire, plan=plan)
    core.personal_context.create(category="GOAL", title="目標", content="Training for the Kaohsiung marathon",
                                 origin="DECLARED", workspace_id=WS)
    resp, _ = _chat(core, "幫我研究 日本腦炎 JEV Culex", "k-tav-0001", _search_consent=GRANT)
    [run] = _runs(core)
    assert [b["query"] for b in wire.bodies()] == ["Japanese encephalitis transmission"]  # private one refused
    assert "Kaohsiung" not in "".join(r.content.decode() for r in wire.requests)
    [src] = [s for s in run["sources"] if s.get("acquisition_mode") == "SEARCH_DISCOVERY"]
    assert src["url"] == LEAD and src["cite_id"] == "S1" and [c["cite_id"] for c in resp.metadata["citations"]] == ["S1"]
    assert run["search"]["consent"]["provider"] == "tavily" and run["search"]["unit"] == "credits"
    assert run["search"]["cost"] == 1.0 and run["search"]["calls"] == 1
    assert core.search_budget.spent() == 1.0
    summary = resp.metadata["research"]["search"]
    assert summary["cost"] == 1.0 and summary["unit"] == "credits" and summary["queries"][0]["sources"] == 1
    # transient results: no Tavily title / content / score persisted anywhere, and no key
    blob = "".join(f.read_text("utf-8", errors="ignore") for r in (tmp_path, Path(os.environ["SAI_ROOT"]))
                   for f in r.rglob("*") if f.is_file())
    for word in ("TAVILY-TITLE-SENTINEL", "TAVILY-CONTENT-SENTINEL", '"score"', "tvly-test-sentinel", "req-1"):
        assert word not in blob, word


def test_brave_grant_does_not_open_tavily(tmp_path: Path, monkeypatch) -> None:
    wire = Wire()
    core = _core(tmp_path, monkeypatch, wire=wire, plan=_plan({"query": "JEV Culex", "origin": "USER_ORIGIN"}))
    _chat(core, "幫我研究 日本腦炎 JEV Culex", "k-tav-brave",
          _search_consent={"granted": True, "provider": "brave", "egress_host": "api.search.brave.com", "max_searches": 5})
    assert wire.requests == [] and _runs(core)[0]["search"]["refused"] == "CONSENT_INVALID"


@pytest.mark.parametrize("setup,reason", [
    (dict(config=None, permit=True, key=True), "SEARCH_DISABLED"),     # config gate off
    (dict(permit=False), "WORKSPACE_NOT_PERMITTED"),
    (dict(key=False), "NOT_CONFIGURED"),
])
def test_tavily_stays_off_unless_every_gate_is_open(tmp_path: Path, monkeypatch, setup: dict, reason: str) -> None:
    wire = Wire()
    kw = dict(setup)
    if "config" in kw and kw["config"] is None:
        kw["config"] = _sandbox_config_with_search(False)
    if not kw.get("key", True):
        monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    core = _core(tmp_path, monkeypatch, wire=wire, plan=_plan({"query": "JEV Culex", "origin": "USER_ORIGIN"}), **kw)
    _chat(core, "幫我研究 日本腦炎 JEV Culex", "k-tav-off", _search_consent=GRANT)
    assert wire.requests == [] and _runs(core)[0]["search"]["refused"] == reason

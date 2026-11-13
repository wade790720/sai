"""LIVING-004C — governed search contracts (consent, Query Gateway, budget, audit).

Unit level, synthetic only: MockSearchAdapter and httpx.MockTransport stand in
for Brave. No network, no key, no paid call. TEST-ISOLATION-001/002.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import httpx
import pytest

from sai.runtime import search as S
from sai.runtime.search import (BraveSearchAdapter, MockSearchAdapter, SearchBudget, SearchSession, check_query,
                                consent_from_request, private_terms)

CONFIG = {"enabled": True, "provider": "mock-search", "egress_host": "search.mock.invalid", "max_searches_per_run": 5}
GRANT = {"granted": True, "provider": "mock-search", "egress_host": "search.mock.invalid", "max_searches": 5}
QUESTION = "日本腦炎怎麼傳播？JEV Culex"
PRIVATE = ["Personal goal: Kaohsiung marathon training", "memory: Wade prefers Heronfield clinic",
           "我的病歷在台大醫院", "Knowledge: Project Nightjar roadmap"]


def _consent(**over):
    return consent_from_request({**GRANT, **over}, config=CONFIG, research_run_id="rr_000000000001",
                                client_turn_id="k-004c-0001", scope=QUESTION)


def _session(tmp_path: Path, consent="default", **kw) -> SearchSession:
    budget = kw.pop("budget", None) or SearchBudget(tmp_path / "budget.jsonl", monthly_limit=5.0,
                                                    cost_per_search=0.005)
    return SearchSession(consent=_consent() if consent == "default" else consent, budget=budget,
                         denied_terms=private_terms(PRIVATE, QUESTION), **kw)


# ------------------------------------------------------------------ consent (D5)


@pytest.mark.parametrize("raw", [None, {}, {**GRANT, "granted": False}, {**GRANT, "granted": "yes"},
                                 {**GRANT, "provider": "anthropic"}, {**GRANT, "egress_host": "evil.example"},
                                 {**GRANT, "max_searches": 6}, {**GRANT, "max_searches": 0},
                                 {**GRANT, "max_searches": True}])
def test_missing_ambiguous_or_mismatched_grant_is_no_consent(raw) -> None:
    assert consent_from_request(raw, config=CONFIG, research_run_id="rr_1", client_turn_id="k1", scope=QUESTION) is None


def test_search_disabled_or_no_turn_key_means_no_consent() -> None:
    assert consent_from_request(GRANT, config={**CONFIG, "enabled": False}, research_run_id="rr_1",
                                client_turn_id="k1", scope=QUESTION) is None
    assert consent_from_request(GRANT, config=CONFIG, research_run_id="rr_1", client_turn_id="", scope=QUESTION) is None


def test_no_consent_wrong_route_or_no_preflight_means_zero_adapter_calls(tmp_path: Path) -> None:
    adapter = MockSearchAdapter()
    assert _session(tmp_path, consent=None).search(adapter, "JEV") == ([], "NO_CONSENT")
    other = MockSearchAdapter()
    other.egress_host = "other.mock.invalid"
    assert _session(tmp_path).search(other, "JEV") == ([], "ROUTE_NOT_CONSENTED")
    managed = MockSearchAdapter()
    managed.exact_query_preflight = False
    assert _session(tmp_path).search(managed, "JEV") == ([], "PREFLIGHT_UNAVAILABLE")
    assert adapter.queries == other.queries == managed.queries == []


# ------------------------------------------------------------------ gateway (D6: Controlled Semantic Expansion)

DENIED = private_terms(PRIVATE, QUESTION)


@pytest.mark.parametrize("query,origin", [
    ("JEV Culex", "USER_ORIGIN"),
    ("Japanese encephalitis transmission", "NORMALIZED"),          # a translation the person did not type
    ("Japanese encephalitis vaccine efficacy 2025", "RESEARCH_DERIVED"),
    ("日本腦炎 傳播途徑", "USER_ORIGIN"),
])
def test_semantic_expansion_is_allowed(query: str, origin: str) -> None:
    assert check_query(query, origin, denied_terms=DENIED) == (query, None)


@pytest.mark.parametrize("query,origin,reason", [
    ("JEV Culex", None, "BAD_ORIGIN"),
    ("JEV Culex", "MODEL_GUESS", "BAD_ORIGIN"),
    ("", "USER_ORIGIN", "EMPTY"),
    ("JEV " * 60, "USER_ORIGIN", "TOO_LONG"),
    ("JEV sk-ant-api03-" + "A" * 40, "USER_ORIGIN", "SECRET"),
    ("JEV wade@example.com", "USER_ORIGIN", "PERSONAL_DATA"),
    ("JEV +886912345678", "USER_ORIGIN", "PERSONAL_DATA"),
    ("JEV C:\\Users\\someone\\notes", "USER_ORIGIN", "PERSONAL_DATA"),
    ("JEV https://example.com/a", "USER_ORIGIN", "PERSONAL_DATA"),
    ("JEV Kaohsiung marathon", "RESEARCH_DERIVED", "PRIVATE_TERM"),   # Personal Context
    ("Heronfield clinic JEV", "NORMALIZED", "PRIVATE_TERM"),          # Memory
    ("日本腦炎 台大醫院", "USER_ORIGIN", "PRIVATE_TERM"),               # private record
    ("Nightjar JEV", "RESEARCH_DERIVED", "PRIVATE_TERM"),            # unrelated Workspace Knowledge
])
def test_gateway_rejects_the_exact_outbound_text(query: str, origin, reason: str) -> None:
    assert check_query(query, origin, denied_terms=DENIED) == (None, reason)


def test_a_private_word_the_person_used_now_is_theirs_to_search() -> None:
    q = "Kaohsiung 日本腦炎 病例"
    assert check_query(q, "USER_ORIGIN", denied_terms=private_terms(PRIVATE, q)) == (q, None)


def test_refused_query_never_reaches_the_adapter_or_the_budget_and_is_not_kept(tmp_path: Path) -> None:
    adapter, session = MockSearchAdapter(), _session(tmp_path)
    assert session.search(adapter, "JEV Kaohsiung marathon", "RESEARCH_DERIVED") == ([], "GATEWAY_PRIVATE_TERM")
    assert adapter.queries == [] and session.budget.spent() == 0 and session.calls == 0
    [row] = session.audit
    assert row["status"] == "REFUSED" and row["query"] is None and "Kaohsiung" not in json.dumps(row)


# ------------------------------------------------------------------ run + monthly budget (D3)


def test_run_limit_is_a_total_across_retries_and_providers(tmp_path: Path) -> None:
    session = _session(tmp_path)
    a, b = MockSearchAdapter(fail="unavailable"), MockSearchAdapter()
    for _ in range(3):
        session.search(a, "JEV")  # failed attempts still count
    for _ in range(2):
        session.search(b, "Culex")
    assert session.search(b, "JEV") == ([], "RUN_SEARCH_LIMIT")
    assert len(a.queries) + len(b.queries) == 5


def test_cancel_or_deadline_stops_new_searches(tmp_path: Path) -> None:
    adapter = MockSearchAdapter()
    for reason in ("CANCELLED", "TIME_BUDGET"):
        assert _session(tmp_path, stop=lambda r=reason: r).search(adapter, "JEV") == ([], reason)
    assert adapter.queries == []


def test_abandoned_search_is_unknown_spend_and_propagates(tmp_path: Path) -> None:
    def invoke(fn):
        raise S.Abandoned()

    session = _session(tmp_path, invoke=invoke)
    with pytest.raises(S.Abandoned):
        session.search(MockSearchAdapter(), "JEV")
    [row] = session.audit
    assert row["status"] == "ABANDONED" and row["billing_outcome"] == "UNKNOWN"
    assert session.budget.spent() == pytest.approx(0.005)


def test_monthly_budget_is_reserved_atomically(tmp_path: Path) -> None:
    budget = SearchBudget(tmp_path / "b.jsonl", monthly_limit=0.05, cost_per_search=0.01)
    got: list = []
    threads = [threading.Thread(target=lambda: got.append(budget.reserve("rr_x"))) for _ in range(40)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len([g for g in got if g]) == 5 and budget.spent() == pytest.approx(0.05)
    assert SearchBudget(tmp_path / "b.jsonl", monthly_limit=0.05, cost_per_search=0.01).reserve("rr_y") is None


def test_billing_outcomes_are_conservative_and_settle_once(tmp_path: Path) -> None:
    budget = SearchBudget(tmp_path / "b.jsonl", monthly_limit=1.0, cost_per_search=0.01)
    unbilled, unknown, billed = budget.reserve("r"), budget.reserve("r"), budget.reserve("r")
    budget.settle(unbilled, "NOT_BILLED")
    budget.settle(unknown, "UNKNOWN")
    budget.settle(billed, "BILLED")
    budget.settle(unknown, "NOT_BILLED")  # a late result cannot rewrite a settled outcome
    assert budget.spent() == pytest.approx(0.02)


def test_monthly_ceiling_refuses_before_sending(tmp_path: Path) -> None:
    adapter = MockSearchAdapter()
    budget = SearchBudget(tmp_path / "b.jsonl", monthly_limit=0.004, cost_per_search=0.005)
    assert _session(tmp_path, budget=budget).search(adapter, "JEV") == ([], "MONTHLY_BUDGET")
    assert adapter.queries == []


# ------------------------------------------------------------------ leads, audit, provider errors


def test_leads_are_transient_and_the_audit_keeps_no_result_content(tmp_path: Path) -> None:
    adapter = MockSearchAdapter({"JEV Culex": ["https://alpha.example/jev"]})
    session = _session(tmp_path)
    leads, why = session.search(adapter, "JEV   Culex")
    assert why is None and leads == [S.SearchLead(url="https://alpha.example/jev", rank=0)]
    [row] = session.audit
    assert row["query"] == "JEV Culex" and row["status"] == "OK" and row["billing_outcome"] == "BILLED"
    assert row["lead_count"] == 1 and row["cost"] == 0.005 and row["source_refs"] == []
    blob = json.dumps(session.audit)
    assert "alpha.example" not in blob and adapter.api_key not in blob


def test_provider_error_is_truthful(tmp_path: Path) -> None:
    session = _session(tmp_path)
    assert session.search(MockSearchAdapter(fail="unavailable"), "JEV") == ([], "PROVIDER_FAILURE")
    [row] = session.audit
    assert row["status"] == "ERROR" and row["error_code"] == "unavailable" and row["billing_outcome"] == "NOT_BILLED"


# ------------------------------------------------------------------ Brave adapter (MockTransport, no network)

BRAVE_BODY = {"web": {"results": [
    {"url": "https://alpha.example/jev", "title": "TITLE-SENTINEL", "description": "SNIPPET-SENTINEL",
     "extra_snippets": ["EXTRA-SENTINEL"], "age": "1 day"},
    {"url": "javascript:alert(1)", "title": "bad"},
    {"url": "https://beta.example/doc", "title": "t2"}]}}


def test_brave_adapter_request_shape_and_result_stripping(monkeypatch) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=BRAVE_BODY)

    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "test-brave-key-0000")
    adapter = BraveSearchAdapter(transport=httpx.MockTransport(handler))
    assert adapter.configured()
    resp = adapter.search("Japanese encephalitis transmission")
    [req] = seen
    assert req.method == "GET" and req.url.host == "api.search.brave.com" and req.url.path == "/res/v1/web/search"
    assert req.url.params["q"] == "Japanese encephalitis transmission" and req.url.params["count"] == "5"
    assert req.headers["X-Subscription-Token"] == "test-brave-key-0000"
    assert resp.status == "OK" and resp.billed is True
    assert resp.leads == [S.SearchLead("https://alpha.example/jev", 0), S.SearchLead("https://beta.example/doc", 2)]
    assert "SENTINEL" not in repr(resp) and "test-brave-key" not in repr(resp)


def test_brave_adapter_errors_and_missing_key(monkeypatch) -> None:
    calls: list = []
    transport = httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(429, json={}))
    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "k")
    resp = BraveSearchAdapter(transport=transport).search("JEV")
    assert (resp.status, resp.error_code, resp.billed) == ("ERROR", "HTTP_429", None) and len(calls) == 1  # no retry
    monkeypatch.delenv("BRAVE_SEARCH_API_KEY")
    adapter = BraveSearchAdapter(transport=transport)
    assert not adapter.configured() and adapter.search("JEV").error_code == "NOT_CONFIGURED" and len(calls) == 1


def test_brave_key_is_stripped_in_normal_tests() -> None:
    import os

    from tests.sandbox import credential_env_names

    assert "BRAVE_SEARCH_API_KEY" in credential_env_names() and "BRAVE_SEARCH_API_KEY" not in os.environ


def test_search_is_off_unless_configured() -> None:
    import os

    assert S.DEFAULTS["enabled"] is False
    # The test writes its own config: what config/sai.yaml ships is the Owner's choice, not a contract.
    cfg = Path(os.environ["SAI_ROOT"]) / "config" / "sai.yaml"
    cfg.write_text("{}\n", encoding="utf-8")
    assert S.search_config()["enabled"] is False
    cfg.write_text("research:\n  search:\n    enabled: true\n", encoding="utf-8")
    assert S.search_config()["enabled"] is True

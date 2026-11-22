"""Standing web-search consent and model-decided governed web reading (ADR-054, ADR-123).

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
from sai.models.schema import ModelResponse
from sai.runtime.search import SearchBudget
from tests.test_living_004b import FakeFetcher
from tests.test_living_004c_search import CFG, LEAD_A, LEAD_DEAD, PAGES, Q1, FakeBrave, _chat, _core, _plan, _runs
from tests.test_living_004c_search import Scripted as _Scripted

pytestmark = pytest.mark.usefixtures("conversation_growth_on")

ASK = "日本腦炎 JEV Culex 最新的傳播情況是什麼？"


def _grant(core) -> dict:
    why, view = core.set_standing_consent(True)
    assert why is None and view["standing_consent"]["active"] is True
    return view


class Scripted(_Scripted):
    """MOCK router: also answers the web decision. `web` is what the model decides;
    a string is sent as raw text (a malformed answer); an exception models a failure."""

    def __init__(self, *, web=True, **kw) -> None:
        super().__init__(**kw)
        self.web = web

    def generate_request(self, request, **kw):
        if (request.metadata or {}).get("research_stage") == "web_decision":
            self.calls.append(("web_decision", request.prompt, request.system))
            if isinstance(self.web, Exception):
                raise self.web
            text = self.web if isinstance(self.web, str) else json.dumps({"web": self.web})
            return ModelResponse(text=text, provider="fake", model="fake-1")
        return super().generate_request(request, **kw)

    def decisions(self) -> int:
        return sum(1 for c in self.calls if c[0] == "web_decision")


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
    assert run["search"]["consent"]["provider"] == "brave" and run["search"]["consent"]["max_searches"] == 3
    assert brave.queries == [Q1["query"]]
    # the answer shows "Read n web pages" with the host Sai fetched itself
    assert any(r.get("host") == "lead-a.example" for r in resp.metadata["read_sources"])
    assert resp.metadata["research"]["search"]["standing_receipt"]["granted_at"] == receipt["granted_at"]
    # replay of the same turn never re-searches
    _chat(core, ASK, "k-auto-yes", thread=thread["id"])
    assert brave.queries == [Q1["query"]] and len(_runs(core)) == 1 and core.router.decisions() == 1


def test_model_says_no_web_is_normal_chat(tmp_path: Path) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(Q1), web=False))
    _grant(core)
    _chat(core, "幫我把這句話改得更有禮貌：明天不去了", "k-auto-no")
    assert core.router.decisions() == 1 and _runs(core) == [] and brave.queries == []


@pytest.mark.parametrize("web", ["not json", '{"web": "yes"}', '{"web": 1}', "", RuntimeError("provider down")])
def test_a_failed_or_unclear_decision_means_no_search(tmp_path: Path, web) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(Q1), web=web, answer="Plain answer."))
    _grant(core)
    resp, _ = _chat(core, ASK, "k-auto-unclear")
    assert _runs(core) == [] and brave.queries == [] and resp.text == "Plain answer."


def test_the_decision_sees_only_the_question(tmp_path: Path) -> None:
    core = _core(tmp_path, router=Scripted(plan=_plan(Q1), web=False))
    core.personal_context.create(category="GOAL", title="Kaohsiung marathon", content="Training for Kaohsiung marathon",
                                 origin="DECLARED", workspace_id=core.workspace_id)
    _grant(core)
    _chat(core, ASK, "k-auto-private")
    [(_, prompt, system)] = [c for c in core.router.calls if c[0] == "web_decision"]
    assert prompt == ASK and "Kaohsiung" not in system


def test_no_decision_call_without_a_receipt_or_on_a_research_turn(tmp_path: Path) -> None:
    core = _core(tmp_path, router=Scripted(plan=_plan(Q1)))
    _chat(core, ASK, "k-auto-noreceipt")
    _grant(core)
    _chat(core, "幫我研究 日本腦炎 JEV Culex 最新情況", "k-auto-research")
    assert core.router.decisions() == 0


def test_the_model_decided_turn_is_capped_below_the_research_cap(tmp_path: Path) -> None:
    many = [{"query": f"JEV Culex study {i}", "origin": "RESEARCH_DERIVED"} for i in range(7)]
    brave = FakeBrave()
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(*many)))
    _grant(core)
    _chat(core, ASK, "k-auto-cap")
    [run] = _runs(core)
    assert run["search"]["consent"]["max_searches"] == 3 and len(brave.queries) <= 3
    assert run["search"]["decided_by"] == "MODEL"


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


def test_a_revoke_the_disk_refuses_still_turns_the_receipt_off(tmp_path: Path, monkeypatch) -> None:
    core = _core(tmp_path, brave=FakeBrave({Q1["query"]: [LEAD_A]}), router=Scripted(plan=_plan(Q1)))
    _grant(core)
    settings = core.router.settings
    settings.path = tmp_path / "providers.json"
    settings.update_reflex(jev_shadow=False)  # one good save: the file holds the grant
    writes = []

    def refuse() -> None:
        writes.append(1)
        raise OSError("disk full")

    monkeypatch.setattr(settings, "_write", refuse)
    core.search_config = {**core.search_config, "egress_host": "api.other.example"}
    assert core.search_status()["standing_consent"] is None  # the read still answers
    assert core.search_status()["standing_consent"] is None and writes == [1]  # no retry on every read
    with pytest.raises(OSError):
        settings.update_reflex(jev_shadow=True)  # a later refused save must not bring the receipt back
    assert settings.standing_consent(core.workspace_id) is None
    assert ProviderSettingsStore(settings.path).standing_consent(core.workspace_id) is None  # nor a restart


def test_turning_web_search_off_holds_in_memory_when_the_save_is_refused(tmp_path: Path, monkeypatch) -> None:
    core = _core(tmp_path, brave=FakeBrave({Q1["query"]: [LEAD_A]}), router=Scripted(plan=_plan(Q1)))
    _grant(core)
    settings = core.router.settings
    settings.path = tmp_path / "providers.json"
    settings.update_reflex(jev_shadow=False)  # one good save: the file holds the grant

    def refuse() -> None:
        raise OSError("disk full")

    monkeypatch.setattr(settings, "_write", refuse)
    with pytest.raises(OSError):
        settings.update_research_search(workspace_id=core.workspace_id, allowed=False)
    assert settings.research_search_allowed(core.workspace_id) is False
    assert settings.standing_consent(core.workspace_id) is None
    with pytest.raises(OSError):
        settings.update_research_search(workspace_id=core.workspace_id, allowed=True)
    assert settings.research_search_allowed(core.workspace_id) is False  # a refused grant rolls back


def _granted_store(tmp_path: Path) -> ProviderSettingsStore:
    store = ProviderSettingsStore(tmp_path / "providers.json")
    store.update_research_search(workspace_id="ws", allowed=True)
    store.set_standing_consent(workspace_id="ws", receipt={"granted_at": "2026-11-22T00:00:00+00:00"})
    return store


def _refuse(monkeypatch, store: ProviderSettingsStore) -> None:
    def refuse() -> None:
        raise PermissionError("providers.json is locked")

    monkeypatch.setattr(store, "_write", refuse)


@pytest.mark.parametrize("revoke", ["search_off", "consent"])
def test_a_refused_revoke_still_holds_after_a_restart(tmp_path: Path, monkeypatch, revoke: str) -> None:
    store = _granted_store(tmp_path)
    _refuse(monkeypatch, store)
    with pytest.raises(OSError):
        if revoke == "search_off":
            store.update_research_search(workspace_id="ws", allowed=False)
        else:
            store.set_standing_consent(workspace_id="ws", receipt=None)
    assert json.loads((tmp_path / "providers.json").read_text(encoding="utf-8"))["research_search"]["workspaces"]["ws"] is True
    again = ProviderSettingsStore(tmp_path / "providers.json")
    assert again.research_search_allowed("ws") is False
    assert again.standing_consent("ws") is None


def test_the_next_good_save_writes_the_revoke_and_drops_the_marker(tmp_path: Path, monkeypatch) -> None:
    store = _granted_store(tmp_path)
    _refuse(monkeypatch, store)
    with pytest.raises(OSError):
        store.update_research_search(workspace_id="ws", allowed=False)
    marker = tmp_path / "providers.revoked.json"
    assert marker.is_file()
    again = ProviderSettingsStore(tmp_path / "providers.json")
    again.update_reflex(jev_shadow=True)
    body = json.loads((tmp_path / "providers.json").read_text(encoding="utf-8"))["research_search"]
    assert body["workspaces"]["ws"] is False and body["standing"]["ws"]["revoked_at"]
    assert not marker.exists()
    assert ProviderSettingsStore(tmp_path / "providers.json").research_search_allowed("ws") is False


def test_a_marker_for_a_revoke_the_file_already_holds_is_harmless(tmp_path: Path) -> None:
    store = _granted_store(tmp_path)
    store.update_research_search(workspace_id="ws", allowed=False)
    before = json.loads((tmp_path / "providers.json").read_text(encoding="utf-8"))
    (tmp_path / "providers.revoked.json").write_text(json.dumps({"ws": "2026-11-22T01:00:00+00:00"}), encoding="utf-8")
    again = ProviderSettingsStore(tmp_path / "providers.json")
    assert again.research_search_allowed("ws") is False
    assert again.standing_consent("ws") is None
    again.update_reflex(jev_shadow=True)
    after = json.loads((tmp_path / "providers.json").read_text(encoding="utf-8"))
    assert after["research_search"] == before["research_search"]  # the first revoked_at stays


def test_an_unreadable_marker_is_kept_aside_and_does_not_stop_startup(tmp_path: Path) -> None:
    _granted_store(tmp_path)
    (tmp_path / "providers.revoked.json").write_text("{not json", encoding="utf-8")
    again = ProviderSettingsStore(tmp_path / "providers.json")
    assert again.research_search_allowed("ws") is False  # fail closed: every Workspace is revoked
    assert again.standing_consent("ws") is None
    assert list(tmp_path.glob("providers.revoked.json.*.unreadable"))
    restart = ProviderSettingsStore(tmp_path / "providers.json")  # no save in between
    assert restart.research_search_allowed("ws") is False


def test_a_truncated_marker_fails_closed_after_restart(tmp_path: Path) -> None:
    _granted_store(tmp_path)
    (tmp_path / "providers.revoked.json").write_text("", encoding="utf-8")  # a crash mid-write
    again = ProviderSettingsStore(tmp_path / "providers.json")
    assert again.research_search_allowed("ws") is False
    assert again.standing_consent("ws") is None
    again.update_reflex(jev_shadow=True)  # the next good save writes the revocation
    third = ProviderSettingsStore(tmp_path / "providers.json")
    assert third.research_search_allowed("ws") is False and third.standing_consent("ws") is None


def test_a_marker_read_that_raises_once_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _granted_store(tmp_path)
    (tmp_path / "providers.revoked.json").write_text(json.dumps({"ws": "2026-11-22T01:00:00+00:00"}), encoding="utf-8")
    real, calls = Path.read_text, []

    def flaky(self: Path, *a: object, **k: object) -> str:
        if self.name == "providers.revoked.json" and not calls:
            calls.append(1)
            raise PermissionError("held by a scanner")
        return real(self, *a, **k)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "read_text", flaky)
    again = ProviderSettingsStore(tmp_path / "providers.json")
    monkeypatch.undo()
    assert again.research_search_allowed("ws") is False
    assert again.standing_consent("ws") is None
    restart = ProviderSettingsStore(tmp_path / "providers.json")  # the copy aside must not be the only record
    assert restart.research_search_allowed("ws") is False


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
    assert 0 < len(brave.queries) <= 3 and run["usage"]["search_calls"] <= 3
    assert not any("Kaohsiung" in q or "sk-ant" in q for q in brave.queries)
    # the planner saw only the question, never the Personal Context
    assert all("Kaohsiung" not in prompt for stage, prompt, _ in core.router.calls if stage == "plan")


def test_monthly_ceiling_still_stops_auto_search(tmp_path: Path) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(Q1)),
                 budget=SearchBudget(tmp_path / "b.jsonl", monthly_limit=0.004, cost_per_search=0.005))
    _grant(core)
    _chat(core, ASK, "k-auto-broke")
    # an empty month skips the decision too: no model call that cannot lead to a search
    assert brave.queries == [] and _runs(core) == [] and core.router.decisions() == 0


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

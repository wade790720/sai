"""LIVING-004C Phase B: governed search inside ResearchRun (MOCK provider only).

The owner-approved rules (ADR-054), end to end through SaiCore: separate
per-run consent, Workspace permission, the Query Gateway on exact outbound
text, a total per-run cap, a local monthly search budget kept apart from model
usage, transient Brave leads that become Sources only when Sai fetches them
itself, and truthful audit. No network, no key, no paid call.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sai.connectors.web.fetch import FetchError
from sai.models.schema import ModelResponse
from sai.runtime import research as R
from sai.runtime import search as S
from sai.runtime.core import SaiCore
from sai.runtime.read_now import ReadNowService, ReadNowStore
from sai.runtime.research import ResearchStore, new_run
from sai.runtime.routes import research as research_routes
from sai.runtime.search import SEARCH_REFUSALS, SearchBudget
from tests.test_living_004b import TEXTS, FakeFetcher, _chat, _runs
from tests.test_living_004b import Scripted as _Scripted
from tests.timing import research_time_ends_in

# ADR-064 (B2): these tests exercise conversation growth, now opt-in.
pytestmark = pytest.mark.usefixtures("conversation_growth_on")


class Scripted(_Scripted):
    def generate_request(self, request, **kw):
        if (request.metadata or {}).get("research_stage") == "query_check":
            self.calls.append(("query_check", request.prompt, request.system))
            n = sum(1 for line in request.prompt.splitlines() if line[:1] == "Q" and line[1:2].isdigit())
            return ModelResponse(text=json.dumps({"verdicts": ["ALLOW"] * n}), provider="fake", model="fake-1")
        return super().generate_request(request, **kw)

WS = "workspace.local-default"
CFG = S.config_for("brave", enabled=True)
GRANT = {"granted": True, "provider": "brave", "egress_host": "api.search.brave.com", "max_searches": 5}
LEAD_A, LEAD_B, LEAD_DEAD = "https://lead-a.example/jev", "https://lead-b.example/vector", "https://unfetched-sentinel.example/x"
PAGES = {**TEXTS,
         LEAD_A: ("Lead A", "Japanese encephalitis virus spreads through Culex mosquitoes in rice fields."),
         LEAD_B: ("Lead B", "Pigs are amplifying hosts for Japanese encephalitis virus.")}
Q1 = {"query": "Japanese encephalitis transmission", "origin": "NORMALIZED"}
Q2 = {"query": "JEV Culex vector", "origin": "RESEARCH_DERIVED"}


class FakeBrave(S.MockSearchAdapter):
    provider, egress_host = "brave", "api.search.brave.com"


def _plan(*queries: dict) -> dict:
    return {"research_question": "q", "subquestions": [], "claims_to_examine": [], "search_queries": list(queries)}


def _core(tmp_path: Path, *, router=None, brave=None, fetcher=None, permit: bool = True, config=None,
          reading: bool = True, persist_readnow: bool = False, budget=None, **kw) -> SaiCore:
    core = SaiCore(router=router or Scripted(plan=_plan(Q1, Q2), answer="Found [S1]."), prefer_mock=False,
                   development_mode=False, growth_enabled=kw.pop("growth_enabled", False),
                   research_store=ResearchStore(persist=True, persist_dir=tmp_path / "research"),
                   read_now=ReadNowService(enabled=reading, fetcher=fetcher or FakeFetcher(PAGES),
                                           store=ReadNowStore(persist=persist_readnow, root=tmp_path / "readnow")),
                   search_adapter=brave if brave is not None else FakeBrave({Q1["query"]: [LEAD_A], Q2["query"]: [LEAD_B]}),
                   search_config=config or CFG,
                   search_budget=budget or SearchBudget(tmp_path / "budget.jsonl", monthly_limit=5.0,
                                                        cost_per_search=0.005), **kw)
    if permit:
        core.router.settings.update_research_search(workspace_id=core.workspace_id, allowed=True)
    return core


def _go(core, text="幫我研究 日本腦炎 JEV Culex", key="k-srch-0001", consent=GRANT, **meta):
    if consent is not None:
        meta["_search_consent"] = consent
    return _chat(core, text, key, **meta)


def _run(core) -> dict:
    [run] = _runs(core)
    return run


def test_1_research_without_search_consent_makes_zero_search_calls(tmp_path: Path) -> None:
    brave, router = FakeBrave(), Scripted(plan=_plan(Q1))
    core = _core(tmp_path, brave=brave, router=router)
    _go(core, consent=None)
    run = _run(core)
    assert brave.queries == [] and run["usage"]["search_calls"] == 0 and run["search"]["requested"] is False
    system = next(s for st, _, s in router.calls if st == "plan")
    assert system is not None and "search_queries" not in system
    assert "NO_SEARCH" in run["limitations"]


def test_2_consent_without_a_research_trigger_does_nothing(tmp_path: Path) -> None:
    brave = FakeBrave()
    core = _core(tmp_path, brave=brave)
    _go(core, text="日本腦炎 JEV Culex", key="k-srch-noresearch")
    assert _runs(core) == [] and brave.queries == []


@pytest.mark.parametrize(
    "setup,reason",
    [
        ({"config": {**CFG, "enabled": False}}, "SEARCH_DISABLED"),
        ({"permit": False}, "WORKSPACE_NOT_PERMITTED"),
        ({"reading": False}, "READING_DISABLED"),
    ],
)
def test_3a_search_needs_config_permission_and_reading(tmp_path: Path, setup: dict, reason: str) -> None:
    brave = FakeBrave()
    core = _core(tmp_path, brave=brave, **setup)
    _go(core)
    run = _run(core)
    assert brave.queries == [] and run["search"]["refused"] == reason and run["search"]["consent"] is None
    assert "SEARCH_NOT_AVAILABLE" in run["limitations"], {k: run.get(k) for k in ("state", "stop_reason", "limitations", "sources")}


def test_3b_missing_key_or_wrong_route_is_no_search(tmp_path: Path) -> None:
    class NoKey(FakeBrave):
        def configured(self) -> bool:
            return False

    core = _core(tmp_path, brave=NoKey())
    _go(core, key="k-srch-nokey")
    assert _run(core)["search"]["refused"] == "NOT_CONFIGURED"
    core2 = _core(tmp_path / "b", brave=FakeBrave())
    _go(core2, key="k-srch-route", consent={**GRANT, "egress_host": "evil.example"})
    assert _run(core2)["search"]["refused"] == "CONSENT_INVALID"


def test_3c_approved_search_runs_within_scope_and_run_budget(tmp_path: Path) -> None:
    many = [{"query": f"JEV Culex study {i}", "origin": "RESEARCH_DERIVED"} for i in range(7)]
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(Q1, *many), answer="Found [S1]."))
    resp, _ = _go(core)
    run = _run(core)
    assert len(brave.queries) == 5 and run["usage"]["search_calls"] == 5 and run["search"]["calls"] == 5
    assert run["search"]["consent"]["provider"] == "brave" and run["search"]["consent"]["max_searches"] == 5
    [src] = [s for s in run["sources"] if s.get("acquisition_mode") == "SEARCH_DISCOVERY"]
    assert src["state"] == "ACQUIRED_CURRENT_RUN" and src["cite_id"] == "S1" and src["url"] == LEAD_A
    assert [c["cite_id"] for c in resp.metadata["citations"]] == ["S1"]
    executed = [r for r in run["search"]["audit"] if r["query"]]
    assert executed[0]["query"] == Q1["query"] and executed[0]["source_refs"]
    assert run["search"]["cost"] == pytest.approx(0.025)
    assert run["usage"]["model_calls"] <= R.BUDGET["max_model_calls"]
    assert "SEARCH_LEADS_ONLY" in run["limitations"] and "NO_SEARCH" not in run["limitations"]


def test_4_same_turn_retry_repeats_no_search(tmp_path: Path) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave)
    _, thread = _go(core)
    n = len(brave.queries)
    again, _ = _go(core, thread=thread["id"])
    assert again.metadata["turn"]["replayed"] and len(brave.queries) == n and len(_runs(core)) == 1
    assert core.search_budget.spent() == pytest.approx(0.005 * n)


def test_5a_cancel_during_search_starts_no_new_search(tmp_path: Path) -> None:
    holder: dict[str, Any] = {}
    brave = FakeBrave({Q1["query"]: [LEAD_A]}, on_search=lambda q: holder["core"].research_cancel(
        client_turn_id="k-srch-cancel"))
    core = _core(tmp_path, brave=brave)
    holder["core"] = core
    fetcher_calls_before = 0
    _go(core, key="k-srch-cancel")
    run = _run(core)
    assert brave.queries == [Q1["query"]] and run["state"] == "CANCELLED"
    assert not [s for s in run["sources"] if s.get("acquisition_mode") == "SEARCH_DISCOVERY"]
    assert fetcher_calls_before == 0


def test_5b_deadline_abandons_a_slow_search_and_bills_unknown(tmp_path: Path, monkeypatch) -> None:
    gate, searching = threading.Event(), threading.Event()
    research_time_ends_in(monkeypatch, "search", searching)

    def hold(query: str) -> None:
        searching.set()
        gate.wait(10)

    brave = FakeBrave({Q1["query"]: [LEAD_A]}, on_search=hold)
    core = _core(tmp_path, brave=brave)
    try:
        resp, _ = _go(core, key="k-srch-slow")
        run = _run(core)
        assert run["state"] == "TIMED_OUT" and len(brave.queries) == 1
        [row] = [r for r in run["search"]["audit"] if r["query"]]
        assert row["status"] == "ABANDONED" and row["billing_outcome"] == "UNKNOWN"
        assert core.search_budget.spent() == pytest.approx(0.005)
    finally:
        gate.set()
    time.sleep(0.3)
    assert _run(core) == run
    assert resp.metadata["citations"] == []


def test_6_provider_failure_is_truthful_partial(tmp_path: Path) -> None:
    core = _core(tmp_path, brave=FakeBrave(fail="unavailable"))
    resp, _ = _go(core, text="幫我研究 日本腦炎 JEV Culex https://alpha.example/jev", key="k-srch-fail")
    run = _run(core)
    assert run["state"] == "PARTIAL" and run["stop_reason"] == "SEARCH_FAILURE"
    assert {r["status"] for r in run["search"]["audit"] if r["query"]} == {"ERROR"}
    assert [c["cite_id"] for c in resp.metadata["citations"]] == ["S1"]
    assert "SEARCH_FAILED" in run["limitations"]


def test_7_search_results_cite_nothing_without_governed_inclusion(tmp_path: Path) -> None:
    fetcher = FakeFetcher(PAGES, errors={LEAD_DEAD: FetchError("HTTP_ERROR", "404")})
    brave = FakeBrave({Q1["query"]: [LEAD_DEAD]})
    core = _core(tmp_path, brave=brave, fetcher=fetcher, router=Scripted(plan=_plan(Q1), answer="Claim [S1] [S2]."),
                 persist_readnow=True)
    resp, _ = _go(core, key="k-srch-dead")
    run = _run(core)
    assert resp.metadata["citations"] == [] and run["search"]["unfetched_leads"] == 1
    assert not [s for s in run["sources"] if s.get("acquisition_mode") == "SEARCH_DISCOVERY"]


def test_8_historical_ids_are_never_current_evidence(tmp_path: Path) -> None:
    core = _core(tmp_path, router=Scripted(plan=_plan(Q1), answer="Old [S1]."))
    _, thread = _go(core, key="k-srch-old")
    old = _run(core)
    core.search_adapter = FakeBrave()
    resp, _ = _go(core, text="幫我研究 日本腦炎 再看一次", key="k-srch-new", thread=thread["id"],
                  research_references=[old["research_run_id"]])
    assert resp.metadata["citations"] == []


def test_a_search_request_without_an_adapter_is_refused_and_the_run_goes_on(tmp_path: Path) -> None:
    core = _core(tmp_path)
    core.search_adapter = None
    resp, _ = _go(core, key="k-srch-none")
    assert resp.status == "ok" and _run(core)["search"]["refused"] == "NOT_CONFIGURED"


@pytest.mark.parametrize(
    "broken, reason",
    [
        (("enabled", "permit", "reading", "adapter"), "SEARCH_DISABLED"),
        (("permit", "reading", "adapter"), "WORKSPACE_NOT_PERMITTED"),
        (("reading", "adapter"), "READING_DISABLED"),
        (("adapter",), "NOT_CONFIGURED"),
    ],
)
def test_the_first_failing_check_is_the_reason_for_the_grant_and_for_the_run(tmp_path: Path, broken, reason) -> None:
    core = _core(
        tmp_path,
        permit="permit" not in broken,
        reading="reading" not in broken,
        config={**CFG, "enabled": "enabled" not in broken},
    )
    if "adapter" in broken:
        core.search_adapter = None
    why, status = core.set_standing_consent(True)
    assert why == reason and status["available"] is False
    _go(core, key="k-srch-why")
    assert _run(core)["search"]["refused"] == reason


def test_9_private_or_sensitive_terms_never_leave(tmp_path: Path) -> None:
    from sai.cognition.candidates import KnowledgeCandidateStore
    from sai.cognition.capabilities import CognitivePlane
    from sai.cognition.growth import GrowthEventStore
    from sai.cognition.universe import UniverseRef
    from sai.runtime.growth_service import GrowthService
    from tests.test_living_004b1 import CONV_RUN

    cands = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand")
    grow = GrowthEventStore(persist=True, persist_dir=tmp_path / "grow")
    CognitivePlane(UniverseRef.for_workspace(WS), candidates=cands, growth=grow, run_id=CONV_RUN).propose_concept(
        canonical_name="Nightjar protocol", provenance={"origin": "USER_STATEMENT", "run_id": CONV_RUN})
    svc = GrowthService(workspace_id=WS, candidates=cands, growth=grow, enabled=True)
    bad = [{"query": "JEV Kaohsiung marathon", "origin": "RESEARCH_DERIVED"},
           {"query": "JEV Heronfield clinic", "origin": "NORMALIZED"},
           {"query": "JEV Nightjar protocol", "origin": "RESEARCH_DERIVED"},
           {"query": "JEV Tainan dengue", "origin": "RESEARCH_DERIVED"},
           {"query": "JEV sk-ant-api03-" + "A" * 40, "origin": "USER_ORIGIN"},
           {"query": "JEV wade@example.com", "origin": "USER_ORIGIN"},
           {"query": "JEV Culex", "origin": "SOMETHING"}]
    brave = FakeBrave()
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(*bad, Q1)), growth=svc)
    core.personal_context.create(category="GOAL", title="Kaohsiung marathon", content="Training for Kaohsiung marathon",
                                 origin="DECLARED", workspace_id=WS)
    core.personal_context.create(
        category="PREFERENCE",
        title="Heronfield clinic",
        content="Prefers Heronfield clinic",
        origin="DECLARED",
        workspace_id=WS,
    )
    core.research.store.save({"research_run_id": "rr_0000000000aa", "workspace_id": WS, "state": "COMPLETED",
                              "request": "Tainan dengue outbreak 2024", "sources": []})
    _go(core, key="k-srch-priv")
    run = next(r for r in _runs(core) if r["client_turn_id"] == "k-srch-priv")
    assert brave.queries == [Q1["query"]]
    refused = [r["error_code"] for r in run["search"]["audit"] if r["status"] == "REFUSED"]
    assert refused.count("GATEWAY_PRIVATE_TERM") >= 3 and "GATEWAY_SECRET" in refused
    assert "GATEWAY_PERSONAL_DATA" in refused and "GATEWAY_BAD_ORIGIN" in refused
    blob = json.dumps(run, ensure_ascii=False)
    for word in ("Kaohsiung", "Nightjar", "Tainan", "wade@example.com", "sk-ant-api03"):
        assert word not in blob.replace("Tainan dengue outbreak 2024", ""), word


def test_9b_attachment_body_terms_never_leave(tmp_path: Path) -> None:
    from tests.isolation import FakeVision, isolated_core, use_vision
    from tests.test_runtime_chat_003b import up

    brave = FakeBrave()
    core = isolated_core(tmp_path, vision=FakeVision(), research_store=ResearchStore(persist=False),
                         read_now=ReadNowService(fetcher=FakeFetcher(PAGES), store=ReadNowStore(persist=False)),
                         search_adapter=brave, search_config=CFG,
                         search_budget=SearchBudget(None, monthly_limit=5, cost_per_search=0.005))
    core.router.settings.update_research_search(workspace_id=core.workspace_id, allowed=True)
    core.router = Scripted(plan=_plan({"query": "JEV Zorblatt diagnosis", "origin": "RESEARCH_DERIVED"}, Q1))
    use_vision(core, FakeVision())
    core.router.settings.update_research_search(workspace_id=core.workspace_id, allowed=True)
    rec = up(core.attachments, b"Patient Zorblatt has fever and headache.", "notes.txt")
    from sai.runtime.schema import SaiRequest

    core.handle(SaiRequest(input="幫我研究 日本腦炎", metadata={"attachments": [rec.summary()], "_research_mode": True,
                                                              "_client_turn_id": "k-srch-att",
                                                              "_search_consent": GRANT}))
    assert brave.queries == [Q1["query"]]


def test_9c_an_unreadable_private_store_sends_no_search(tmp_path: Path, monkeypatch) -> None:
    from sai.knowledge.claims import ClaimStore

    def locked(_self):
        raise PermissionError(13, "claim_ops.jsonl is locked")

    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan(Q1, {"query": "JEV Kaohsiung marathon",
                                                                         "origin": "RESEARCH_DERIVED"})))
    monkeypatch.setattr(ClaimStore, "_load", locked)
    _go(core, key="k-srch-locked")
    run = _run(core)
    assert brave.queries == [] and run["search"]["refused"] == "PRIVATE_TERMS_UNAVAILABLE"
    assert "SEARCH_NOT_AVAILABLE" in run["limitations"] and run["state"] == "COMPLETED"


def _lock(monkeypatch, method: str, path: Path) -> None:
    real = getattr(Path, method)

    def locked(self, *a, **k):
        if self == path:
            raise PermissionError(13, "Permission denied", str(path))
        return real(self, *a, **k)

    monkeypatch.setattr(Path, method, locked)


def _turn(core, key: str) -> dict:
    _go(core, key=key)
    return next(r for r in _runs(core) if r["client_turn_id"] == key)


def test_9d_a_failed_personal_context_reload_sends_no_search(tmp_path: Path, monkeypatch) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan({"query": "JEV Kaohsiung marathon",
                                                                     "origin": "RESEARCH_DERIVED"}, Q1)),
                 persist_personal_context=True)
    core.personal_context.create(category="GOAL", title="Kaohsiung marathon", content="Training for Kaohsiung marathon",
                                 origin="DECLARED", workspace_id=WS)
    with monkeypatch.context() as m:
        _lock(m, "read_bytes", core.personal_context.file_path())
        with pytest.raises(PermissionError):
            core.personal_context.reload_from_disk()
    run = _turn(core, "k-srch-pc-locked")
    assert brave.queries == [] and run["search"]["refused"] == "PRIVATE_TERMS_UNAVAILABLE"

    core.personal_context.reload_from_disk()
    run = _turn(core, "k-srch-pc-back")
    assert brave.queries == [Q1["query"]] and run["search"]["refused"] is None


def _private_bundle_core(tmp_path: Path, brave) -> tuple[SaiCore, Path]:
    import yaml

    from sai.knowledge.models import KnowledgeBundle, KnowledgeScope, KnowledgeScopeKind, Source, SourceKind

    bundle = KnowledgeBundle(id="bundle.priv", scope=KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS),
                             created_at="2026-12-09T00:00:00+00:00",
                             sources=[Source(id="s1", source_kind=SourceKind.ARTICLE, title="Zqbundle trial")])
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan({"query": "JEV Zqbundle trial",
                                                                     "origin": "RESEARCH_DERIVED"}, Q1)),
                 persist_knowledge=True)
    path = core.knowledge.root / WS / "bundle.priv.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(bundle.model_dump(mode="json"), allow_unicode=True), encoding="utf-8")
    return core, path


def test_9e_an_unreadable_knowledge_bundle_sends_no_search(tmp_path: Path, monkeypatch) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core, path = _private_bundle_core(tmp_path, brave)
    with monkeypatch.context() as m:
        _lock(m, "read_text", path)
        core.knowledge.reload()
        run = _turn(core, "k-srch-kb-locked")
    assert brave.queries == [] and run["search"]["refused"] == "PRIVATE_TERMS_UNAVAILABLE"

    core.knowledge.reload()
    run = _turn(core, "k-srch-kb-back")
    assert brave.queries == [Q1["query"]] and run["search"]["refused"] is None


def test_9f_a_knowledge_folder_that_cannot_be_listed_sends_no_search(tmp_path: Path, monkeypatch) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core, path = _private_bundle_core(tmp_path, brave)
    scope = path.parent
    real_iterdir, real_glob = Path.iterdir, Path.glob

    def denied_iterdir(self):
        if self == scope:
            raise PermissionError(13, "Permission denied", str(scope))
        return real_iterdir(self)

    def denied_glob(self, pattern):
        # pathlib's glob yields nothing when the folder listing raises PermissionError.
        return iter(()) if self == scope else real_glob(self, pattern)

    with monkeypatch.context() as m:
        m.setattr(Path, "iterdir", denied_iterdir)
        m.setattr(Path, "glob", denied_glob)
        core.knowledge.reload()
        run = _turn(core, "k-srch-kb-dir-denied")
    assert brave.queries == [] and run["search"]["refused"] == "PRIVATE_TERMS_UNAVAILABLE"

    core.knowledge.reload()
    run = _turn(core, "k-srch-kb-dir-back")
    assert brave.queries == [Q1["query"]] and run["search"]["refused"] is None


def test_9g_a_strict_personal_context_read_during_a_reload_raises(tmp_path: Path, monkeypatch) -> None:
    from sai.runtime import personal_context as pc_mod

    store = pc_mod.PersonalContextStore(persist=True, persist_dir=tmp_path / "context")
    store.create(category="GOAL", title="Kaohsiung marathon", content="Training", origin="DECLARED", workspace_id=WS)
    reading, release = threading.Event(), threading.Event()
    real_read = pc_mod.read_jsonl_safe

    def held_read(path):
        reading.set()
        release.wait(5)
        return real_read(path)

    monkeypatch.setattr(pc_mod, "read_jsonl_safe", held_read)
    reloader = threading.Thread(target=store.reload_from_disk)
    reloader.start()
    try:
        assert reading.wait(5)
        assert store.list_active(workspace_id=WS) == []
        with pytest.raises(RuntimeError):
            store.list_active(workspace_id=WS, strict=True)
    finally:
        release.set()
        reloader.join(5)
    assert [i.title for i in store.list_active(workspace_id=WS, strict=True)] == ["Kaohsiung marathon"]


def test_9h_a_strict_bundle_list_reads_the_count_and_bundles_in_one_snapshot(tmp_path: Path) -> None:
    from sai.knowledge.workspace_store import WorkspaceKnowledgeStore

    store = WorkspaceKnowledgeStore(persist=False)
    result: list = []

    def strict_list():
        try:
            result.append(store.list_bundles(strict=True))
        except OSError as exc:
            result.append(exc)

    with store._lock:
        reader = threading.Thread(target=strict_list)
        reader.start()
        reader.join(0.2)
        store._unreadable_files = 1
    reader.join(5)
    assert len(result) == 1 and isinstance(result[0], OSError)


def _asks_for_an_old_word(tmp_path: Path) -> tuple[SaiCore, FakeBrave]:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    plan = _plan({"query": "JEV Zqoldest", "origin": "RESEARCH_DERIVED"}, Q1)
    return _core(tmp_path, brave=brave, router=Scripted(plan=plan)), brave


def test_9i_a_word_of_a_request_older_than_500_newer_ones_stays_out_of_the_search(tmp_path: Path) -> None:
    core, brave = _asks_for_an_old_word(tmp_path)
    for n in range(501):
        core.research.store.save(
            {
                "research_run_id": f"rr_{n:012x}",
                "workspace_id": WS,
                "state": "COMPLETED",
                "client_turn_id": f"k-old-{n}",
                "request": "about Zqoldest" if n == 0 else "rice",
            }
        )
    _turn(core, "k-srch-old-request")
    assert brave.queries == [Q1["query"]]


def test_9j_a_word_of_a_personal_item_older_than_200_newer_ones_stays_out_of_the_search(
    tmp_path: Path, monkeypatch
) -> None:
    core, brave = _asks_for_an_old_word(tmp_path)
    for n in range(201):
        monkeypatch.setattr(
            "sai.runtime.personal_context._utcnow", lambda n=n: f"2026-01-01T00:{n // 60:02d}:{n % 60:02d}+00:00"
        )
        core.personal_context.create(
            category="GOAL",
            title=f"goal {n}",
            content="Zqoldest" if n == 0 else f"plan {n}",
            origin="DECLARED",
            workspace_id=WS,
        )
    _turn(core, "k-srch-old-item")
    assert brave.queries == [Q1["query"]]


def test_9k_research_requests_that_cannot_be_read_send_no_search(tmp_path: Path, monkeypatch, caplog) -> None:
    core, brave = _asks_for_an_old_word(tmp_path)

    def broken(**_k):
        raise PermissionError(13, "Permission denied secret-body")

    monkeypatch.setattr(core.research.store, "requests", broken)
    run = _turn(core, "k-srch-runs-locked")
    assert brave.queries == [] and run["search"]["refused"] == "RESEARCH_RECORD_UNREADABLE"
    assert "research requests" in caplog.text and "secret-body" not in caplog.text


def _asks_a_long_question(core, end: str, key: str) -> dict:
    """An earlier research turn without a search. `end` starts after character 4,000."""
    text = ("幫我研究 日本腦炎 " + "稻米 " * 1400)[:4000]
    _go(core, text=text + end, key=key, consent=None)
    return next(r for r in _runs(core) if r["client_turn_id"] == key)


@pytest.mark.parametrize("restarted", [False, True])
@pytest.mark.parametrize("end", [" about Zqoldest", "", "Zqoldest"], ids=["after", "across", "at"])
def test_9l_a_word_after_character_4000_of_an_earlier_request_stays_out_of_the_search(
    tmp_path: Path, end: str, restarted: bool
) -> None:
    core, brave = _asks_for_an_old_word(tmp_path)
    core.research.store = ResearchStore(persist=True, persist_dir=tmp_path / "runs")
    if end:
        _asks_a_long_question(core, end, "k-long")
    else:
        # The text that is kept ends inside the word.
        text = ("幫我研究 日本腦炎 " + "稻米 " * 1400)[:3995] + " Zqoldest"
        _go(core, text=text, key="k-long", consent=None)
    if restarted:
        core.research.store = ResearchStore(persist=True, persist_dir=tmp_path / "runs")
    _turn(core, "k-srch-after-long")
    assert brave.queries == [Q1["query"]]


def test_9m_chinese_words_after_character_4000_stay_out_in_both_scripts(tmp_path: Path) -> None:
    for script, planned in (("traditional", "JEV 臺灣鳳蝶"), ("simplified", "JEV 台湾凤蝶")):
        brave = FakeBrave({Q1["query"]: [LEAD_A]})
        plan = _plan({"query": planned, "origin": "RESEARCH_DERIVED"}, Q1)
        core = _core(tmp_path / script, brave=brave, router=Scripted(plan=plan))
        _asks_a_long_question(core, "。鳳蝶館的合約", "k-long")
        _turn(core, "k-srch-zh")
        assert brave.queries == [Q1["query"]]


def test_9n_the_person_can_still_ask_for_the_word_now(tmp_path: Path) -> None:
    core, brave = _asks_for_an_old_word(tmp_path)
    _asks_a_long_question(core, " about Zqoldest", "k-long")
    _go(core, text="幫我研究 日本腦炎 JEV Culex Zqoldest", key="k-srch-now")
    assert "JEV Zqoldest" in brave.queries


def test_9o_the_rest_of_a_long_request_is_kept_as_words_only_and_the_page_does_not_get_them(tmp_path: Path) -> None:
    core, _ = _asks_for_an_old_word(tmp_path)
    row = _asks_a_long_question(core, " please call Zqoldest before the Zqmeeting 稻米", "k-long")
    assert len(row["request"]) == 4000
    assert (row["request_schema"], row["workspace_id"]) == (2, WS)
    assert row["request_terms"] == ["before", "call", "please", "zqmeeting", "zqoldest"]
    assert "Zqoldest" not in json.dumps({k: v for k, v in row.items() if k != "request_terms"}, ensure_ascii=False)
    answers: list[tuple[int, dict]] = []
    handler = SimpleNamespace(_json=lambda status, body: answers.append((status, body)))
    research_routes.handle(handler, core, "GET", f"/v1/research/{row['research_run_id']}", {}, {})
    [(status, body)] = answers
    assert status == 200
    assert body["run"]["request"] == row["request"]
    assert "zqoldest" not in json.dumps(body)
    assert _runs(core)[0]["request_terms"] == row["request_terms"]


def test_9r_a_new_run_keeps_the_later_words_whoever_makes_it() -> None:
    run = new_run(
        workspace_id=WS,
        thread_id=None,
        client_turn_id=None,
        sai_run_id="r",
        trigger_origin="t",
        ui_mode=False,
        request_text="x " * 2000 + "Zqoldest",
    )
    assert (len(run["request"]), run["request_schema"], run["request_terms"]) == (4000, 2, ["zqoldest"])


def test_9p_a_row_from_before_the_words_were_kept_still_loads(tmp_path: Path) -> None:
    old = {"research_run_id": "rr_old", "workspace_id": WS, "state": "COMPLETED", "client_turn_id": "k-old"}
    folder = tmp_path / "runs"
    folder.mkdir()
    (folder / "runs.jsonl").write_text(json.dumps({**old, "request": "about Zqoldest"}) + "\n", encoding="utf-8")
    store = ResearchStore(persist=True, persist_dir=folder)
    assert store.requests(workspace_id=WS, except_turn=None) == ["about Zqoldest"]
    core, brave = _asks_for_an_old_word(tmp_path)
    core.research.store = store
    _turn(core, "k-srch-old-row")
    assert brave.queries == [Q1["query"]]


DAMAGED = [{"request_terms": t} for t in (7, None, ["zqoldest", "about"], ["about", 7], [1, 2], [None])]
NO_SCHEMA = [{"request_schema": s, "request_terms": None} for s in (None, 0)]
BOTH_LOST = {"request_schema": 0, "drop": 1}


@pytest.mark.parametrize("damage", [*DAMAGED, *NO_SCHEMA, BOTH_LOST])
def test_9q_words_that_cannot_be_read_send_no_search(tmp_path: Path, damage: dict) -> None:
    core, brave = _asks_for_an_old_word(tmp_path)
    row = _asks_a_long_question(core, " about Zqoldest", "k-long")
    kept = {k: v for k, v in row.items() if not (damage.get("drop") and k == "request_terms")}
    core.research.store.save({**kept, **damage})
    run = _turn(core, "k-srch-broken-words")
    assert brave.queries == []
    assert run["search"]["refused"] == "RESEARCH_RECORD_UNREADABLE"
    assert run["state"] == "COMPLETED"


@pytest.mark.parametrize("schema", [None, 0])
def test_9s_the_words_of_a_row_without_its_schema_still_never_leave(tmp_path: Path, schema: object) -> None:
    core, brave = _asks_for_an_old_word(tmp_path)
    row = _asks_a_long_question(core, " about Zqoldest", "k-long")
    core.research.store.save({**row, "request_schema": schema})
    _turn(core, "k-srch-no-schema")
    assert "Zqoldest" not in " ".join(brave.queries)


def test_10_reading_disabled_blocks_urls_and_search_regardless_of_consent(tmp_path: Path) -> None:
    brave, fetcher = FakeBrave({Q1["query"]: [LEAD_A]}), FakeFetcher(PAGES)
    core = _core(tmp_path, brave=brave, fetcher=fetcher, reading=False)
    resp, _ = _go(core, text="幫我研究 JEV https://alpha.example/jev", key="k-srch-noread")
    assert brave.queries == [] and fetcher.calls == [] and resp.metadata["citations"] == []


def test_11_adr049_route_consent_still_holds_with_search(tmp_path: Path) -> None:
    from sai.runtime.schema import SaiRequest
    from tests.isolation import FakeVision, isolated_core
    from tests.test_runtime_chat_003b import up
    from tests.test_runtime_chat_003c import image

    fake = FakeVision()
    core = isolated_core(tmp_path, vision=fake, research_store=ResearchStore(persist=False),
                         read_now=ReadNowService(fetcher=FakeFetcher(PAGES), store=ReadNowStore(persist=False)),
                         search_adapter=FakeBrave(), search_config=CFG,
                         search_budget=SearchBudget(None, monthly_limit=5, cost_per_search=0.005))
    rec = up(core.attachments, image(), "s.png")
    resp = core.handle(SaiRequest(input="幫我研究這張圖", metadata={"attachments": [rec.summary()],
                                                                  "_search_consent": GRANT}))
    assert resp.metadata["attachment_reads"][0]["failure_code"] == "VISION_CONSENT_REQUIRED" and fake.calls == []


def test_12_search_spend_is_separate_from_model_usage(tmp_path: Path) -> None:
    core = _core(tmp_path, brave=FakeBrave({Q1["query"]: [LEAD_A], Q2["query"]: [LEAD_B]}))
    _go(core, key="k-srch-acct")
    run = _run(core)
    assert run["usage"]["search_calls"] == 2 and run["search"]["cost"] == pytest.approx(0.01)
    assert "cost" not in json.dumps(run["model_usage_refs"])
    assert core.search_budget.spent() == pytest.approx(0.01)
    assert all(r.get("outcome") for r in run["model_usage_refs"])


def test_monthly_ceiling_stops_search_before_sending(tmp_path: Path) -> None:
    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, budget=SearchBudget(tmp_path / "b.jsonl", monthly_limit=0.004,
                                                             cost_per_search=0.005))
    _go(core, key="k-srch-broke")
    assert brave.queries == [] and _run(core)["search"]["refused"] == "MONTHLY_BUDGET"


def test_unfetched_leads_titles_and_ranks_are_never_persisted(tmp_path: Path) -> None:
    import os

    fetcher = FakeFetcher(PAGES, errors={LEAD_DEAD: FetchError("HTTP_ERROR", "404")})
    brave = FakeBrave({Q1["query"]: [LEAD_DEAD, LEAD_A]})
    core = _core(tmp_path, brave=brave, fetcher=fetcher, router=Scripted(plan=_plan(Q1)), persist_readnow=True,
                 persist_events=True, persist_conversations=True)
    _go(core, key="k-srch-store")
    roots = [tmp_path, Path(os.environ["SAI_ROOT"])]
    blob = "".join(f.read_text("utf-8", errors="ignore") for r in roots for f in r.rglob("*") if f.is_file())
    assert "unfetched-sentinel" not in blob
    assert LEAD_A in blob
    assert '"rank"' not in blob


def test_http_consent_sanitizing_and_settings(monkeypatch, tmp_path: Path) -> None:
    import urllib.request
    from http.server import ThreadingHTTPServer

    from sai.runtime import server as server_module
    from tests.test_runtime_settings_002 import _post

    brave = FakeBrave({Q1["query"]: [LEAD_A]})
    core = _core(tmp_path, brave=brave, permit=False)
    monkeypatch.setattr(server_module, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    h = {"Origin": "http://localhost:5173"}
    try:
        view = json.loads(urllib.request.urlopen(urllib.request.Request(f"{base}/v1/settings/research-search",
                                                                        headers=h), timeout=10).read())
        assert view["workspace_allowed"] is False and view["available"] is False
        assert view["key_env"] == "BRAVE_SEARCH_API_KEY" and not any(
            str(v).startswith(("tvly-", "sk-", "BSA")) for v in view.values())
        assert _post(f"{base}/v1/settings/research-search", {"workspace_allowed": True}, origin="https://evil.example")[0] == 403
        status, view = _post(f"{base}/v1/settings/research-search", {"workspace_allowed": True})
        assert status == 200 and view["workspace_allowed"] is True and view["available"] is True
        assert view["max_searches_per_run"] == 5 and view["monthly_budget"] == 5.0 and view["budget_unit"] == "usd"
        _post(f"{base}/v1/chat", {"input": "幫我研究 日本腦炎 JEV Culex", "client_turn_id": "k-http-srch-1",
                                  "metadata": {"_search_consent": GRANT, "search_consent": GRANT}})
        assert brave.queries == []
        status, body = _post(f"{base}/v1/chat", {"input": "幫我研究 日本腦炎 JEV Culex", "client_turn_id": "k-http-srch-2",
                                                 "search_consent": GRANT})
        assert status == 200 and brave.queries and body["response"]["metadata"]["research"]["search"]["calls"] >= 1
    finally:
        httpd.shutdown()


def test_ui_offers_a_separate_per_run_search_choice_in_both_languages() -> None:
    root = Path(__file__).resolve().parents[1] / "ui" / "src"
    zh, en = (json.loads((root / "locales" / loc / "home.json").read_text("utf-8"))["research"] for loc in ("zh-TW", "en"))
    for code in SEARCH_REFUSALS:
        assert code in zh["search"]["refused"] and code in en["search"]["refused"], code
    for block in ("consent", "status"):
        assert set(zh["search"][block]) == set(en["search"][block])
    assert zh["search"]["existing"] == "只用現有資料" and en["search"]["web"] == "Allow web search this run"
    panel = (root / "features" / "home" / "ResearchPanel.tsx").read_text("utf-8")
    assert 'role="radiogroup"' in panel and "searchStatus?.available" in panel
    home = (root / "features" / "home" / "useConversation.ts").read_text("utf-8")
    assert "search_consent: sent.search" in home and "setSearchChoice('existing')" in home

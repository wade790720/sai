"""LIVING-004C — final privacy gate before any live Brave call.

A recording provider sits INSIDE the real ModelRouter, so assertions are on the
exact ModelRequest a provider would put on the wire; a sentinel httpx transport
sits under the real BraveSearchAdapter, so assertions are on the exact HTTP
request that would leave for Brave. Every private store is seeded with sentinel
text. No network, no real key. TEST-ISOLATION-001/002.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from sai.knowledge.claims import Claim, ClaimStore, EvidenceRef
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.models.base import ModelProvider
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime import research as R
from sai.runtime import search as S
from sai.runtime.core import SaiCore
from sai.runtime.memory import MemoryRecord
from sai.runtime.read_now import ReadNowService, ReadNowStore
from sai.runtime.research import ResearchStore
from sai.runtime.schema import SaiRequest
from tests.test_living_004b import TEXTS, FakeFetcher
from tests.test_living_004r1 import SOURCES, build_workspace

WS = "workspace.local-default"
QUESTION = "幫我研究 日本腦炎 JEV Culex 傳播"
GRANT = {"granted": True, "provider": "brave", "egress_host": "api.search.brave.com", "max_searches": 5}
CFG = S.config_for("brave", enabled=True)
#: one sentinel per private store; none may reach a planner or Brave
SENTINELS = {
    "personal_context": "Zqpersonal 高雄馬拉松",  # Chinese only: "Kaohsiung" would be a translation
    "memory": "Zqmemory Heronfield",
    "knowledge": "Zqknowledge Nightjar",
    "history": "Zqhistory Tainan",
    "conversation": "Zqconversation Lanyu",
    "attachment": "Zqattachment Zorblatt",
}
ALL_PRIVATE_WORDS = ["Zqpersonal", "Kaohsiung", "高雄", "Zqmemory", "Heronfield", "Zqknowledge", "Nightjar",
                     "Zqhistory", "Tainan", "Zqconversation", "Lanyu", "Zqattachment", "Zorblatt"]


class RecordingProvider(ModelProvider):
    """Records every ModelRequest the router hands to a provider; answers by stage."""

    name = "anthropic"  # stands in the real planning route's slot
    model = "rec-1"
    base_url = "https://rec.invalid/v1"

    def __init__(self, queries: list[dict], verdicts: Any = None) -> None:
        self.queries, self.verdicts, self.requests = queries, verdicts, []

    def available(self) -> bool:
        return True

    def configured(self) -> bool:
        return True

    def generate(self, prompt: str, **kw: Any) -> ModelResponse:  # pragma: no cover - router uses generate_request
        return self.generate_request(ModelRequest(prompt=prompt, system=kw.get("system")))

    def generate_request(self, request: ModelRequest, **kw: Any) -> ModelResponse:
        self.requests.append(request)
        stage = (request.metadata or {}).get("research_stage")
        if stage == "plan":
            text = json.dumps({"research_question": "q", "subquestions": [], "claims_to_examine": [],
                               "search_queries": self.queries})
        elif stage == "query_check":
            if isinstance(self.verdicts, str):
                text = self.verdicts
            else:
                n = request.prompt.count("\nQ")
                text = json.dumps({"verdicts": self.verdicts if self.verdicts is not None else ["ALLOW"] * n})
        elif stage == "ledger":
            text = json.dumps({"entries": []})
        else:
            text = "Answer."
        return ModelResponse(text=text, provider="anthropic", model="rec-1")

    def stage(self, name: str) -> list[ModelRequest]:
        return [r for r in self.requests if (r.metadata or {}).get("research_stage") == name]


class Sentinel:
    """The transport under BraveSearchAdapter: records the exact outbound request."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(200, json={"web": {"results": []}})

    def queries(self) -> list[str]:
        return [r.url.params["q"] for r in self.requests]

    def wire(self) -> str:
        out = []
        for r in self.requests:
            headers = {k: v for k, v in r.headers.items() if k.lower() != "x-subscription-token"}
            out.append(f"{r.method} {r.url} {headers} {r.content.decode('utf-8', 'replace')}")
        return "\n".join(out)


def _world(tmp_path: Path, monkeypatch, queries: list[dict], verdicts: Any = None):
    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "test-brave-key-sentinel")
    rec, wire = RecordingProvider(queries, verdicts), Sentinel()
    knowledge = WorkspaceKnowledgeStore(persist_dir=build_workspace(
        tmp_path / "ws", concepts=[("concept.nightjar", SENTINELS["knowledge"], ["夜鷹計畫"], "private project", "source.heron")],
        sources=SOURCES))
    core = SaiCore(router=ModelRouter(), prefer_mock=False, development_mode=False, growth_enabled=False,
                   knowledge=knowledge, research_store=ResearchStore(persist=True, persist_dir=tmp_path / "research"),
                   read_now=ReadNowService(fetcher=FakeFetcher(TEXTS), store=ReadNowStore(persist=False)),
                   search_adapter=S.BraveSearchAdapter(transport=httpx.MockTransport(wire)), search_config=CFG,
                   search_budget=S.SearchBudget(None, monthly_limit=5, cost_per_search=0.005))
    core.router.providers["anthropic"] = rec
    core.router.settings.update_research_search(workspace_id=WS, allowed=True)
    core.personal_context.create(category="GOAL", title="個人目標", content=SENTINELS["personal_context"],
                                 origin="DECLARED", workspace_id=WS)
    core.memory.append(MemoryRecord(kind="CASE", title="Clinic", content=SENTINELS["memory"], workspace_id=WS))
    core.research.store.save({"research_run_id": "rr_0000000000aa", "workspace_id": WS, "state": "COMPLETED",
                              "request": SENTINELS["history"], "sources": []})
    # an earlier ordinary turn in the same thread
    _, thread = core.chat(SaiRequest(input=f"note {SENTINELS['conversation']}", metadata={"provider": "anthropic"}),
                          client_turn_id="k-priv-prior", async_cognition=True)
    return core, rec, wire, thread


def _research(core, thread, *, attachment: bool = False, key: str = "k-priv-0001") -> Any:
    md: dict[str, Any] = {"provider": "anthropic", "_search_consent": GRANT}
    if attachment:
        from tests.test_runtime_chat_003b import up

        md["attachments"] = [up(core.attachments, f"Field note: {SENTINELS['attachment']}".encode(), "notes.txt").summary()]
    return core.chat(SaiRequest(input=QUESTION, metadata=md), thread_id=thread["id"], client_turn_id=key,
                     async_cognition=True)


def _blob(req: ModelRequest) -> str:
    return json.dumps({"prompt": req.prompt, "system": req.system, "metadata": req.metadata,
                       "images": len(req.images)}, ensure_ascii=False, default=str)


# ------------------------------------------------------------------ 1. planner input


def test_planner_receives_only_the_authorized_question(tmp_path: Path, monkeypatch) -> None:
    core, rec, wire, thread = _world(tmp_path, monkeypatch, [{"query": "JEV Culex", "origin": "USER_ORIGIN"}])
    _research(core, thread)
    [plan] = rec.stage("plan")
    assert plan.prompt == f"REQUEST:\n{QUESTION}\n\nUSER-SUPPLIED LINKS (not yet read):\n(none)"
    assert plan.system == R.PLAN_SYSTEM_WITH_SEARCH.format() + R.PLAN_SEARCH.format(n=5)
    assert plan.images == [] and set(plan.metadata) == {"research_stage", "research_run_id"}
    blob = _blob(plan)
    for word in ALL_PRIVATE_WORDS:
        assert word not in blob, word


def test_grounding_check_sees_only_the_question_and_the_queries(tmp_path: Path, monkeypatch) -> None:
    queries = [{"query": "Japanese encephalitis transmission", "origin": "NORMALIZED"}]
    core, rec, wire, thread = _world(tmp_path, monkeypatch, queries)
    _research(core, thread)
    [check] = rec.stage("query_check")
    assert QUESTION in check.prompt and "Japanese encephalitis transmission" in check.prompt
    for word in ALL_PRIVATE_WORDS:
        assert word not in _blob(check), word
    assert wire.queries() == ["Japanese encephalitis transmission"]


# ------------------------------------------------------------------ 2. private stores never reach the payload


def test_private_terms_from_every_store_never_leave(tmp_path: Path, monkeypatch) -> None:
    # every private store, each under a different claimed origin (the planner may propose ≤10)
    forged = [{"query": f"JEV {w}", "origin": o} for w, o in (
        ("Kaohsiung", "USER_ORIGIN"), ("Heronfield", "NORMALIZED"), ("Nightjar", "RESEARCH_DERIVED"),
        ("Tainan", "USER_ORIGIN"), ("Zorblatt", "NORMALIZED"))]
    forged += [{"query": "日本腦炎 高雄馬拉松", "origin": "USER_ORIGIN"}, {"query": "JEV 夜鷹計畫", "origin": "NORMALIZED"},
               {"query": "Culex vector", "origin": "RESEARCH_DERIVED"}]
    # "JEV Kaohsiung" is not a private-store term (the store has 高雄, not the
    # translation). It used to die as FORGED_ORIGIN. It now reaches grounding,
    # which still rejects it, so it never leaves (RESEARCH-ORIGIN-FALLBACK-001).
    core, rec, wire, thread = _world(tmp_path, monkeypatch, forged, verdicts=["REJECT", "ALLOW"])
    _research(core, thread, attachment=True)
    assert wire.queries() == ["Culex vector"]  # the only query with nothing private in it
    for word in ALL_PRIVATE_WORDS + ["test-brave-key"]:
        assert word not in wire.wire(), word
        stages = rec.stage("plan") if word == "Kaohsiung" else rec.stage("query_check") + rec.stage("plan")
        for req in stages:
            assert word not in _blob(req), word
    assert any("Kaohsiung" in _blob(req) for req in rec.stage("query_check"))


def test_the_final_payload_is_exactly_the_gateway_output(tmp_path: Path, monkeypatch) -> None:
    core, rec, wire, thread = _world(tmp_path, monkeypatch, [{"query": "  JEV   Culex  ", "origin": "USER_ORIGIN"}])
    _research(core, thread)
    [req] = wire.requests
    assert req.method == "GET" and req.url.scheme == "https" and req.url.host == "api.search.brave.com"
    assert req.url.path == "/res/v1/web/search"
    assert dict(req.url.params) == {"q": "JEV Culex", "count": "5", "safesearch": "moderate"}
    assert req.content == b"" and req.headers["X-Subscription-Token"] == "test-brave-key-sentinel"
    extra = {k.lower() for k in req.headers} - {"accept", "x-subscription-token", "host", "user-agent",
                                                "accept-encoding", "connection"}
    assert extra == set(), extra
    run = next(r for r in core.research.store.list(workspace_id=WS) if r.get("client_turn_id") == "k-priv-0001")
    assert [a["query"] for a in run["search"]["audit"] if a["query"]] == ["JEV Culex"]
    assert "test-brave-key" not in json.dumps(run)


# ------------------------------------------------------------------ 3. forged labels, translated private terms


@pytest.mark.parametrize("origin", [None, "", "user_origin", " USER_ORIGIN", "USER_ORIGIN ", "VERIFIED",
                                    "CONFIRMED", ["USER_ORIGIN"], {"origin": "USER_ORIGIN"}, 1, True])
def test_forged_or_malformed_origin_labels_are_refused(origin) -> None:
    assert S.check_query("JEV Culex", origin, denied_terms=set(), question=QUESTION) == (None, "BAD_ORIGIN")


def test_user_origin_must_actually_be_the_persons_words() -> None:
    ok = S.check_query("日本腦炎 Culex", "USER_ORIGIN", denied_terms=set(), question=QUESTION)
    forged = S.check_query("Japanese encephalitis transmission", "USER_ORIGIN", denied_terms=set(), question=QUESTION)
    assert ok == ("日本腦炎 Culex", None) and forged == (None, "FORGED_ORIGIN")


def test_translated_private_term_is_refused_by_the_grounding_check(tmp_path: Path, monkeypatch) -> None:
    # the private store holds only 高雄馬拉松; the planner "translates" it — lexical checks cannot see that
    queries = [{"query": "Kaohsiung marathon", "origin": "NORMALIZED"},
               {"query": "Japanese encephalitis transmission", "origin": "NORMALIZED"}]
    core, rec, wire, thread = _world(tmp_path, monkeypatch, queries, verdicts=["REJECT", "ALLOW"])
    _research(core, thread)
    assert wire.queries() == ["Japanese encephalitis transmission"]
    run = next(r for r in core.research.store.list(workspace_id=WS) if r.get("client_turn_id") == "k-priv-0001")
    refused = [a for a in run["search"]["audit"] if a["status"] == "REFUSED"]
    assert [a["error_code"] for a in refused] == ["GATEWAY_UNGROUNDED"] and refused[0]["query"] is None


@pytest.mark.parametrize("verdicts", ["not json", {"verdicts": ["ALLOW"]}, ["ALLOW"], ["MAYBE", "ALLOW"]])
def test_grounding_check_fails_closed(tmp_path: Path, monkeypatch, verdicts) -> None:
    queries = [{"query": "Japanese encephalitis transmission", "origin": "NORMALIZED"},
               {"query": "JEV vaccine efficacy", "origin": "RESEARCH_DERIVED"},
               {"query": "JEV Culex", "origin": "USER_ORIGIN"}]
    v = json.dumps(verdicts) if isinstance(verdicts, dict) else verdicts
    core, rec, wire, thread = _world(tmp_path, monkeypatch, queries, verdicts=v)
    _research(core, thread)
    # nothing unverifiable leaves; the person's own verified words still may
    assert wire.queries() == ["JEV Culex"]


def test_a_client_cannot_inject_queries_or_labels(tmp_path: Path, monkeypatch) -> None:
    core, rec, wire, thread = _world(tmp_path, monkeypatch, [])
    core.chat(SaiRequest(input=QUESTION, metadata={"provider": "anthropic", "_search_consent": GRANT,
                                                   "search_queries": [{"query": "JEV Kaohsiung", "origin": "USER_ORIGIN"}],
                                                   "_search_queries": [{"query": "JEV Kaohsiung", "origin": "USER_ORIGIN"}]}),
              thread_id=thread["id"], client_turn_id="k-priv-inject", async_cognition=True)
    assert wire.requests == []


def test_no_real_network_is_possible_from_the_adapter_under_test(monkeypatch) -> None:
    wire = Sentinel()
    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "k")
    S.BraveSearchAdapter(transport=httpx.MockTransport(wire)).search("JEV")
    assert [r.url.host for r in wire.requests] == ["api.search.brave.com"]


# ------------------------------------------------------------------ 4. claim store text is on the block list


CLAIM = "Zqclaim 能改善 Marshwick 睡眠"
SUPPORTED = {"label": "SUPPORTED", "basis": "quote_in_shown_passage"}
LEAK = {"query": "JEV Marshwick", "origin": "RESEARCH_DERIVED"}
OWN_WORDS = {"query": "JEV Culex", "origin": "USER_ORIGIN"}


def _propose(store: ClaimStore, text: str = CLAIM) -> Claim:
    return store.propose(text, [EvidenceRef(source_id="s1", quote=text, independence_key="s1", origin="essence")],
                         [SUPPORTED])


def _refusals(core: SaiCore) -> list[str]:
    run = next(r for r in core.research.store.list(workspace_id=WS) if r.get("client_turn_id") == "k-priv-0001")
    return [a["error_code"] for a in run["search"]["audit"] if a["status"] == "REFUSED"]


@pytest.mark.parametrize("actions", [(), ("confirm",), ("reject",), ("confirm", "retire"), ("archive",)],
                         ids=["candidate", "confirmed", "rejected", "retired", "archived"])
def test_a_term_only_in_a_claim_never_leaves_whatever_the_status(tmp_path: Path, monkeypatch, actions) -> None:
    core, rec, wire, thread = _world(tmp_path, monkeypatch, [LEAK, OWN_WORDS])
    store = ClaimStore.for_library(core.library)
    claim = _propose(store)
    for action in actions:
        claim = store.act(claim.id, action, claim.version)
    _research(core, thread)
    assert wire.queries() == ["JEV Culex"]
    assert _refusals(core) == ["GATEWAY_PRIVATE_TERM"]
    assert not any("Marshwick" in _blob(req) for req in rec.requests)


def test_a_claims_old_wording_stays_blocked_after_a_correction(tmp_path: Path, monkeypatch) -> None:
    queries = [LEAK, {"query": "JEV Peatmoor", "origin": "NORMALIZED"}, OWN_WORDS]
    core, rec, wire, thread = _world(tmp_path, monkeypatch, queries)
    store = ClaimStore.for_library(core.library)
    claim = _propose(store)
    store.act(claim.id, "correct", claim.version, "Zqclaim 能改善 Peatmoor 睡眠")
    _research(core, thread)
    assert wire.queries() == ["JEV Culex"]
    assert _refusals(core) == ["GATEWAY_PRIVATE_TERM", "GATEWAY_PRIVATE_TERM"]


def test_a_claim_term_the_person_wrote_in_this_question_may_leave(tmp_path: Path, monkeypatch) -> None:
    core, rec, wire, thread = _world(tmp_path, monkeypatch, [{"query": "JEV Marshwick", "origin": "USER_ORIGIN"}])
    _propose(ClaimStore.for_library(core.library))
    core.chat(SaiRequest(input=f"{QUESTION} Marshwick", metadata={"provider": "anthropic", "_search_consent": GRANT}),
              thread_id=thread["id"], client_turn_id="k-priv-0001", async_cognition=True)
    assert wire.queries() == ["JEV Marshwick"]


def test_another_workspaces_claim_does_not_block_a_term(tmp_path: Path, monkeypatch) -> None:
    queries = [{"query": "JEV Fenwright", "origin": "RESEARCH_DERIVED"}, LEAK]
    core, rec, wire, thread = _world(tmp_path, monkeypatch, queries, verdicts=["ALLOW"])
    mine = ClaimStore.for_library(core.library)
    _propose(mine)
    _propose(ClaimStore(mine.file, "workspace.other", topics=mine.topics), "Zqother Fenwright 睡眠")
    _research(core, thread)
    assert wire.queries() == ["JEV Fenwright"]
    assert _refusals(core) == ["GATEWAY_PRIVATE_TERM"]


def test_a_failed_claim_read_only_shrinks_the_block_list(tmp_path: Path, monkeypatch, caplog) -> None:
    queries = [LEAK, {"query": "JEV Heronfield", "origin": "NORMALIZED"}, OWN_WORDS]
    core, rec, wire, thread = _world(tmp_path, monkeypatch, queries, verdicts=["REJECT"])
    _propose(ClaimStore.for_library(core.library))

    def unreadable(self: ClaimStore) -> None:
        raise OSError("claim_ops.jsonl is locked")

    monkeypatch.setattr(ClaimStore, "_load", unreadable)
    _research(core, thread)
    assert wire.queries() == ["JEV Culex"]
    assert _refusals(core) == ["GATEWAY_PRIVATE_TERM", "GATEWAY_UNGROUNDED"]
    [check] = rec.stage("query_check")
    assert "JEV Marshwick" in check.prompt and "Zqclaim" not in check.prompt
    assert any("OSError" in r.getMessage() for r in caplog.records if r.name == "sai.runtime.research_service")

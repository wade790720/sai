"""ADR-074: Jev shadow placement and plain-language Domain names.

Shadow placement is logged beside formation's placements and never writes one.
Name suggestions save nothing; only the person's PATCH {display_name} does, and
`label` never changes. Both are off by default, each behind its own switch.
Every test uses a fake provider and a fake model: none may reach TypeSafe."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate
from sai.cognition.universe import UniverseRef
from sai.models.provider_settings import ProviderSettingsStore
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.domain_formation import DomainFormationService, FormationResult
from sai.runtime.domain_placement import DomainPlacement, DomainPlacementStore
from sai.runtime.reflex import MAX_DOMAINS, JevProvider, ReflexShadow
from tests.test_runtime_settings_002 import _post

WS = "ws_test"


class NoulProvider:
    name = "fake"
    model = "fake-1"

    def __init__(self, p_yes: dict | None = None, fail: bool = False) -> None:
        self.p_yes, self.fail = p_yes or {}, fail
        self.calls: list[tuple] = []

    def ask(self, state, questions):
        self.calls.append((state, questions))
        if self.fail:
            raise TimeoutError("slow")
        return {k: {"type": "noul", "noul": self.p_yes.get(k, 0.5)} for k in questions}


@pytest.fixture(autouse=True)
def _no_real_jev(monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("a test reached TypeSafe")
    monkeypatch.setattr(JevProvider, "ask", refuse)


def shadow(provider, **switches) -> ReflexShadow:
    s = ProviderSettingsStore(None)
    if switches:
        s.update_reflex(**switches)
    return ReflexShadow(settings=s, provider=provider, configured=lambda: True)


def domains(store: DomainCandidateStore, *labels: str, ws: str = WS):
    return [store.form_or_reinforce(workspace_id=ws, label=label, observation=DomainObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref=f"t_{label}")) for label in labels]


def concept(title: str, summary: str = "") -> KnowledgeCandidate:
    return KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace(WS), title=title,
                              payload={"summary": summary}, provenance={"origin": "test"})



def test_placement_has_its_own_switch_and_is_off_by_default():
    store = DomainCandidateStore(persist=False)
    ds = domains(store, "認知工程與系統設計")
    for on in ({}, {"jev_shadow": True}):
        p = NoulProvider()
        s = shadow(p, **on)
        assert s.domain_placement("Title", "secret note", ds, []) is False
        s.flush()
        assert p.calls == [] and s.records == []


def test_placement_logs_jev_beside_the_baseline_and_never_the_text(tmp_path: Path):
    store = DomainCandidateStore(persist=False)
    a, b, c = domains(store, "讀書", "工作", "健康")
    p = NoulProvider({a.id: 0.97, b.id: 0.89, c.id: 0.02})
    s = shadow(p, jev_domain_shadow=True)
    s.path = tmp_path / "shadow.jsonl"
    assert s.domain_placement("深度閱讀法", "每天讀一章 " * 400, [a, b, c], [b.id], run_id="run_1") is True
    s.flush()
    state, questions = p.calls[0]
    assert set(questions) == {a.id, b.id, c.id} and all(q["type"] == "noul" for q in questions.values())
    assert '"讀書"' in questions[a.id]["instructions"] and len(state["knowledge"]) == 1200
    rec = json.loads(s.path.read_text(encoding="utf-8").strip())
    assert rec["reflex_type"] == "domain_placement"
    assert rec["decision"] == [a.id] and rec["baseline"] == [b.id]
    assert rec["confidence"] == {a.id: 0.97, b.id: 0.89, c.id: 0.02}
    assert rec["agreed"] is False and rec["accepted"] is False
    assert "深度閱讀法" not in s.path.read_text(encoding="utf-8")


def test_placement_agreement_metrics():
    from sai.runtime.reflex import placement_agreement

    recs = [
        {"reflex_type": "domain_placement", "decision": ["a"], "baseline": ["b"],
         "confidence": {"a": 0.95, "b": 0.5, "c": 0.05}, "latency_ms": 300.0},
        {"reflex_type": "domain_placement", "decision": [], "baseline": [],
         "confidence": {"a": 0.02}, "latency_ms": 100.0},
        {"reflex_type": "domain_placement", "decision": None, "baseline": [], "confidence": None,
         "latency_ms": 0.0, "error": "too_many_domains"},
        {"reflex_type": "model_route", "decision": "CODING", "baseline": "GENERAL"},
    ]
    m = placement_agreement(recs)
    assert m["pairs"] == 4 and m["pair_agreement"] == 0.5
    assert (m["jev_only"], m["baseline_only"], m["coverage"]) == (1, 1, 0.75)
    assert m["median_latency_ms_by_domain_count"] == {1: 100.0, 3: 300.0}
    assert placement_agreement([])["pair_agreement"] is None


def test_too_many_domains_is_skipped_and_logged_without_a_call():
    store = DomainCandidateStore(persist=False)
    ds = domains(store, *(f"領域{i}" for i in range(MAX_DOMAINS + 1)))
    p = NoulProvider()
    s = shadow(p, jev_domain_shadow=True)
    assert s.domain_placement("t", "", ds, []) is False
    assert p.calls == [] and s.records[-1]["error"] == "too_many_domains"
    assert s.records[-1]["decision"] is None and s.records[-1]["agreed"] is None


def test_formation_shadow_uses_this_pass_placements_and_writes_none():
    store, placements = DomainCandidateStore(persist=False), DomainPlacementStore(persist=False)
    a, _ = domains(store, "讀書", "工作")
    k1, k2, claim = concept("閱讀"), concept("會議"), SimpleNamespace(kind=CandidateKind.EVIDENCE)
    p = NoulProvider({a.id: 0.95})
    svc = DomainFormationService(workspace_id=WS, personal_context=None, domain_signals=None,
                                 domain_candidates=store, domain_placements=placements, enabled=True)
    svc.reflex = shadow(p, jev_domain_shadow=True)
    result = FormationResult(placements=[DomainPlacement(workspace_id=WS, knowledge_ref=k1.id, domain_ref=a.id)])
    svc.shadow_place([k1, k2, claim], result, run_id="run_9")
    svc.reflex.flush()
    assert len(p.calls) == 2
    by_baseline = {tuple(r["baseline"]): r for r in svc.reflex.records}
    assert by_baseline[(a.id,)]["agreed"] is True
    assert by_baseline[()]["decision"] == [a.id] and by_baseline[()]["agreed"] is False
    assert placements.list_all(workspace_id=WS) == []

    svc.enabled = False
    svc.shadow_place([k1], result, run_id="run_10")
    assert len(p.calls) == 2



def _router(text: str):
    seen = []

    def generate_request(request, **kw):
        seen.append((request, kw))
        return SimpleNamespace(text=text)
    return SimpleNamespace(generate_request=generate_request, seen=seen)


def test_display_name_keeps_id_and_label_and_persists(tmp_path: Path):
    store = DomainCandidateStore(persist=True, persist_dir=tmp_path)
    (d,) = domains(store, "認知工程與系統設計")
    store.set_display_name(d.id, workspace_id=WS, name="想事情的方法")
    again = DomainCandidateStore(persist=True, persist_dir=tmp_path).get(d.id, workspace_id=WS)
    assert again is not None
    assert (again.id, again.label, again.display_name) == (d.id, "認知工程與系統設計", "想事情的方法")
    assert again.lifecycle == d.lifecycle
    cleared = store.set_display_name(d.id, workspace_id=WS, name=None)
    assert cleared is not None and cleared.display_name is None
    with pytest.raises(ValueError):
        store.set_display_name(d.id, workspace_id=WS, name="長" * 41)


def test_old_settings_with_domain_names_still_load(tmp_path: Path):
    path = tmp_path / "p.json"
    path.write_text(json.dumps({"reflex": {"domain_names": True, "jev_domain_shadow": True}}), encoding="utf-8")
    settings = ProviderSettingsStore(path)
    assert settings.skipped_files == 0
    status = ReflexShadow(settings=settings, provider=NoulProvider(), configured=lambda: True).status()
    assert status["jev_domain_shadow"] is True and "domain_names" not in status
    with pytest.raises(ValueError):
        settings.update_reflex(domain_names=True)


def _patch(url: str, body: dict) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="PATCH",
                                 headers={"Content-Type": "application/json", "Origin": "http://localhost:5173"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def test_http_display_name(monkeypatch, tmp_path: Path):
    from sai.models.routing import ModelRouter
    from sai.runtime import server as server_module
    from sai.runtime.core import SaiCore

    core = SaiCore(router=ModelRouter(settings=ProviderSettingsStore(tmp_path / "p.json")), prefer_mock=True,
                   development_mode=True, growth_enabled=False)
    assert core.domain_formation.reflex is core.reflex
    (d,) = domains(core.domain_candidates, "認知工程與系統設計", ws=core.workspace_id)
    monkeypatch.setattr(server_module, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        assert _post(f"{base}/v1/settings/reflex", {"nope": True})[0] == 400
        status, body = _patch(f"{base}/v1/world/domains/{d.id}", {"display_name": "想事情的方法"})
        assert status == 200 and body["domain"]["display_name"] == "想事情的方法"
        assert body["domain"]["label"] == "認知工程與系統設計" and body["domain"]["id"] == d.id
    finally:
        httpd.shutdown()

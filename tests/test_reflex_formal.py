"""ADR-121 — formal evidence: Jev may make a research ledger row stricter, never add a SUPPORTS.

Off by default. On, Jev decides only while the approved go-live conditions hold in the shadow log;
otherwise, and on any failure, the current path decides and the round records why. Every test uses a
fake provider: none may reach TypeSafe."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from sai.models.provider_settings import ProviderSettingsStore
from sai.runtime import reflex as rx
from sai.runtime.reflex import JevProvider, ReflexShadow


class Fake:
    name, model = "fake", "fake-1"

    def __init__(self, choice: str = "INSUFFICIENT", confidence: float = 0.95, fail: bool = False) -> None:
        self.choice, self.confidence, self.fail, self.calls = choice, confidence, fail, []

    def ask(self, state, questions):
        self.calls.append(state)
        if self.fail:
            raise TimeoutError("slow")
        return {next(iter(questions)): {"type": "choice", "choice": self.choice, "confidence": self.confidence}}


@pytest.fixture(autouse=True)
def _no_real_jev(monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("a test reached TypeSafe")
    monkeypatch.setattr(JevProvider, "ask", refuse)


def healthy_log(path: Path, n: int = 40, days: int = 7) -> Path:
    """A shadow log that meets every approved condition. Old rows carry no version field."""
    rows = [{"reflex_type": "evidence", "timestamp": f"2026-11-{1 + i % days:02d}T08:00:00+00:00",
             "decision": "SUPPORTS", "confidence": 0.95, "baseline": "SUPPORTS", "agreed": True,
             "latency_ms": 300.0, "accepted": False, "error": None} for i in range(n)]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def make(tmp_path: Path, provider=None, *, formal: bool = True, shadow_on: bool = True, log: bool = True,
         **kw) -> ReflexShadow:
    tmp_path.mkdir(parents=True, exist_ok=True)
    s = ProviderSettingsStore(None)
    switches = {"jev_shadow": shadow_on}
    if formal:
        switches["jev_evidence_formal"] = True
    s.update_reflex(**switches)
    path = healthy_log(tmp_path / "shadow.jsonl") if log else tmp_path / "shadow.jsonl"
    return ReflexShadow(settings=s, provider=provider or Fake(), path=path,
                        configured=kw.pop("configured", lambda: True), **kw)


def row(relation: str, claim: str = "Sales doubled in 2024.", quote: str = "Sales rose in 2024") -> dict:
    return {"claim_text": claim, "quote": quote, "quote_found": True, "relation": relation,
            "model_relation": relation, "downgrade_reason": None}


def log_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# -- switch ------------------------------------------------------------------------

def test_formal_switch_is_off_by_default_and_listed_in_status():
    status = ReflexShadow(settings=ProviderSettingsStore(None), provider=Fake(), configured=lambda: True).status()
    assert status["jev_evidence_formal"] is False


def test_off_leaves_rows_exactly_as_today_and_keeps_the_shadow(tmp_path: Path):
    p = Fake("INSUFFICIENT")
    s = make(tmp_path, p, formal=False)
    rows = [row("SUPPORTS"), row("CHALLENGES", claim="other")]
    before = copy.deepcopy(rows)
    out = s.evidence_formal(rows, run_id="run_1")
    s.flush()
    assert rows == before, "off: not one field of a ledger row changes"
    assert out == {"version": 1, "decided_by": "current", "reason": "formal_off", "gate_failed": {}, "rows": {}}
    assert len(p.calls) == 2, "the shadow still runs, in the background, as before"
    assert all(r["accepted"] is False and r["decided_by"] == "current" for r in s.records)


# -- Jev decides -------------------------------------------------------------------

def test_gate_met_lets_jev_make_supports_and_challenges_stricter(tmp_path: Path):
    s = make(tmp_path, Fake("INSUFFICIENT"))
    rows = [row("SUPPORTS"), row("CHALLENGES", claim="other")]
    out = s.evidence_formal(rows, run_id="run_2")
    assert out["decided_by"] == "jev" and out["reason"] == "gate_met" and out["rows"] == {"stricter": 2}
    for r, was in zip(rows, ("SUPPORTS", "CHALLENGES")):
        assert r["relation"] == "INSUFFICIENT" and r["model_relation"] == was
        assert r["downgrade_reason"] == "JEV_EVIDENCE" and r["decided_by"] == "jev"
    new = log_rows(s.path)[-2:]
    assert all(r["version"] == 2 and r["accepted"] is True and r["decided_by"] == "jev"
               and r["formal_reason"] == "stricter" and r["run_id"] == "run_2" for r in new)
    assert "Sales" not in s.path.read_text(encoding="utf-8"), "only a hash of the text is kept"


def test_contradicts_on_a_supports_row_only_removes_the_support(tmp_path: Path):
    rows = [row("SUPPORTS")]
    make(tmp_path, Fake("CONTRADICTS")).evidence_formal(rows)
    assert rows[0]["relation"] == "INSUFFICIENT", "never a new CHALLENGES"


def test_agreement_is_recorded_as_jevs_decision_without_a_change(tmp_path: Path):
    rows = [row("SUPPORTS")]
    out = make(tmp_path, Fake("SUPPORTS")).evidence_formal(rows)
    assert rows[0]["relation"] == "SUPPORTS" and rows[0]["downgrade_reason"] is None
    assert rows[0]["decided_by"] == "jev" and out["rows"] == {"agreed": 1}


@pytest.mark.parametrize("relation", ["INSUFFICIENT", "CONTEXT_ONLY", "CHALLENGES"])
def test_jev_can_never_add_a_supports(tmp_path: Path, relation: str):
    rows = [row(relation)]
    out = make(tmp_path, Fake("SUPPORTS", confidence=0.99)).evidence_formal(rows)
    assert rows[0]["relation"] == relation and rows[0]["decided_by"] == "current"
    assert rows[0]["decision_reason"] == "would_add_supports" and out["rows"] == {"would_add_supports": 1}
    assert log_rows(tmp_path / "shadow.jsonl")[-1]["accepted"] is False


@pytest.mark.parametrize("relation", ["INSUFFICIENT", "CONTEXT_ONLY"])
def test_jev_can_never_add_a_challenges(tmp_path: Path, relation: str):
    rows = [row(relation)]
    make(tmp_path, Fake("CONTRADICTS", confidence=0.99)).evidence_formal(rows)
    assert rows[0]["relation"] == relation and rows[0]["decision_reason"] == "would_add_challenges"


def test_low_confidence_keeps_the_current_path(tmp_path: Path):
    rows = [row("SUPPORTS")]
    make(tmp_path, Fake("INSUFFICIENT", confidence=0.6)).evidence_formal(rows)
    assert rows[0]["relation"] == "SUPPORTS" and rows[0]["decision_reason"] == "low_confidence"


def test_a_missing_quote_is_not_sent(tmp_path: Path):
    p = Fake()
    rows = [{**row("QUOTE_MISMATCH"), "quote_found": False}]
    make(tmp_path, p).evidence_formal(rows)
    assert p.calls == [] and rows[0]["relation"] == "QUOTE_MISMATCH"


# -- fallback ----------------------------------------------------------------------

def test_jev_failure_falls_back_per_row_and_is_recorded(tmp_path: Path):
    s = make(tmp_path, Fake(fail=True))
    rows = [row("SUPPORTS")]
    out = s.evidence_formal(rows)
    assert rows[0]["relation"] == "SUPPORTS" and rows[0]["decided_by"] == "current"
    assert rows[0]["decision_reason"] == "jev_error" and out["rows"] == {"jev_error": 1}
    rec = log_rows(s.path)[-1]
    assert rec["error"] == "TimeoutError" and rec["accepted"] is False and rec["formal_reason"] == "jev_error"


def test_gate_not_met_falls_back_and_names_the_failed_conditions(tmp_path: Path):
    s = make(tmp_path, Fake("INSUFFICIENT"), log=False)
    healthy_log(s.path, n=10, days=2)
    rows = [row("SUPPORTS")]
    out = s.evidence_formal(rows)
    s.flush()
    assert rows[0]["relation"] == "SUPPORTS" and "decided_by" not in rows[0]
    assert out["decided_by"] == "current" and out["reason"] == "gate_not_met"
    assert out["gate_failed"] == {"min_decided": 10, "min_days": 2}
    assert s.records[-1]["accepted"] is False, "the shadow keeps collecting toward the gate"


@pytest.mark.parametrize("change, reason", [
    ({"shadow_on": False}, "shadow_off"),
    ({"configured": lambda: False}, "no_key"),
    ({"allowed": False}, "not_allowed"),
])
def test_formal_needs_consent_a_key_and_permission(tmp_path: Path, change, reason):
    p = Fake()
    rows = [row("SUPPORTS")]
    out = make(tmp_path, p, **change).evidence_formal(rows)
    assert out["reason"] == reason and rows[0]["relation"] == "SUPPORTS" and p.calls == []


def test_the_runtime_gate_uses_the_approved_conditions():
    assert rx.GATE == {"min_decided": 30, "min_days": 7, "max_error_rate": 0.02, "max_p95_latency_ms": 750}
    assert rx.MIN_HIGH_CONF_COVERAGE == {"model_route": 0.75, "evidence": 0.70}
    assert rx.MIN_AGREEMENT == {"evidence": 0.80}


def test_old_shadow_rows_without_a_version_still_count(tmp_path: Path):
    rows, _ = rx.read_jsonl_safe(healthy_log(tmp_path / "old.jsonl"))
    assert "version" not in rows[0]
    assert rx.gate(rx.summarize(rows))["evidence"]["met"] is True


# -- research round ----------------------------------------------------------------

def test_a_research_round_records_who_decided_and_jev_only_removes_support(tmp_path: Path):
    from tests.test_living_004b import FakeFetcher, Scripted, _chat, _core, _runs

    pages = {"https://solo.example/s": ("Solo", "Aedes albopictus was first recorded on the island in 2021.")}
    entries = [{"claim": "Aedes albopictus was first recorded on the island in 2021.", "source": "S1",
                "relation": "SUPPORTS", "quote": "Aedes albopictus was first recorded on the island in 2021"}]

    def run(reflex) -> dict:
        core = _core(tmp_path / str(id(reflex)), router=Scripted(ledger={"entries": entries}, answer="Answer."),
                     fetcher=FakeFetcher(pages), reflex=reflex)
        _chat(core, "幫我研究 https://solo.example/s", "k-formal-0001")
        [r] = _runs(core)
        return r

    off = run(make(tmp_path / "off", Fake("INSUFFICIENT"), formal=False))
    assert off["evidence_decision"]["decided_by"] == "current"
    assert off["evidence_decision"]["reason"] == "formal_off"
    assert off["claims"][0]["status"] == "TEXTUALLY_SUPPORTED_SINGLE_SOURCE"

    on = run(make(tmp_path / "on", Fake("INSUFFICIENT")))
    assert on["evidence_decision"]["decided_by"] == "jev" and on["evidence_decision"]["version"] == 1
    [claim] = on["claims"]
    assert claim["status"] == "INSUFFICIENT" and not claim["supporting"]
    assert "JEV_EVIDENCE" in claim["limitations"] and "CLAIM_DETAIL_NOT_IN_QUOTE" not in claim["limitations"]
    assert on["ledger"][0]["decided_by"] == "jev"

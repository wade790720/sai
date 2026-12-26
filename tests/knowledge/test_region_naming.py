from __future__ import annotations

import json
from typing import Any

import pytest

from sai.knowledge.library_jobs import CANCELLED, SUCCEEDED, WAITING_APPROVAL, LibraryJobs
from sai.models.schema import Capability, ModelResponse
from tests.knowledge.test_sai408_organise_default_limits import WS, SimQwen, _library, _press_organise, _router

PLAN = ["健康", "園藝", "行銷"]


class ProcessDied(BaseException):
    pass


class Namer(SimQwen):
    def __init__(
        self,
        plan: Any = None,
        *,
        error: str | None = None,
        dies: bool = False,
        invent: bool = False,
        models: tuple[str, ...] = ("m", "n"),
    ) -> None:
        super().__init__({model: (1.0, 10.0) for model in models})
        self.plan, self.error, self.dies, self.invent = plan, error, dies, invent
        self.naming: list[Any] = []
        self.batches: list[str] = []

    def generate_request(self, req, **kw):
        if "CATALOGUE:" not in req.prompt:
            self.naming.append((req, kw))
            if self.dies:
                raise ProcessDied()
            if self.error:
                return ModelResponse(text="", provider="qwen", model="m", status="error", error="x", error_code=self.error)
            text = self.plan if isinstance(self.plan, str) else json.dumps({"regions": self.plan}, ensure_ascii=False)
            return ModelResponse(text=text, provider="qwen", model="m", status="ok", latency_ms=1.0)
        self.batches.append(req.prompt)
        rows = [json.loads(line) for line in req.prompt.split("CATALOGUE:\n", 1)[1].splitlines()[:-1]]
        listed = [] if self.invent else _listed(req.prompt)
        text = json.dumps({"proposals": [{"source_id": r["id"], "new_region": listed[0] if listed else f"窄{len(self.batches)}{i}"}
                                         for i, r in enumerate(rows)]}, ensure_ascii=False)
        return ModelResponse(text=text, provider="qwen", model="m", status="ok", latency_ms=1.0)


def _listed(prompt: str) -> list[str]:
    return json.loads(prompt.split("SUGGESTED NEW REGIONS: ", 1)[1].split("\n", 1)[0])


def _names(reorg) -> set[str]:
    return {p["to"]["new_region"] for p in reorg.pending() if p["to"]["new_region"]}


def test_the_names_come_from_the_naming_call_and_every_batch_gets_the_same_list(tmp_path):
    sim = Namer(PLAN)
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    done = _press_organise(jobs, reorg)
    assert done["state"] == SUCCEEDED and done["naming"]["status"] == "done" and done["naming"]["names"] == PLAN
    assert len(sim.naming) == 1 and [sorted(_listed(p)) for p in sim.batches] == [sorted(PLAN)] * 3
    assert all("NEW REGION SLOTS: 0" in p for p in sim.batches)
    assert _names(reorg) == {"健康"}


def test_a_batch_cannot_add_a_name_outside_the_list(tmp_path):
    sim = Namer(PLAN, invent=True)
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    done = _press_organise(jobs, reorg)
    assert done["result"]["counts"]["not_planned"] == 20 and _names(reorg) == set()


def test_the_naming_call_sees_every_source_and_lets_the_model_think(tmp_path):
    sim = Namer(PLAN)
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    _press_organise(jobs, reorg)
    request, kw = sim.naming[0]
    assert all(f"doc{i:03d}" in request.prompt for i in range(20))
    assert request.capability == Capability.REASONING.value and kw["timeout"] == 300


def test_the_consent_counts_the_naming_call(tmp_path):
    jobs, reorg = _library(tmp_path, 20, _router(Namer(PLAN)))
    view = reorg.preview()
    assert (view["batches"], view["naming_calls"], view["max_calls"]) == (3, 1, 10)
    done = _press_organise(jobs, reorg)
    assert jobs.get_grant(done["grant_id"])["used_calls"] == 4


def test_one_batch_needs_no_naming_call(tmp_path):
    sim = Namer(PLAN)
    jobs, reorg = _library(tmp_path, 8, _router(sim))
    assert reorg.preview()["naming_calls"] == 0 and reorg.preview()["max_calls"] == 3
    done = _press_organise(jobs, reorg)
    assert done["state"] == SUCCEEDED and "naming" not in done and sim.naming == []


def test_no_free_slot_needs_no_naming_call(tmp_path, monkeypatch):
    sim = Namer(PLAN)
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    monkeypatch.setattr(reorg, "regions", lambda: {f"dom_{i}": f"區{i}" for i in range(8)})
    assert reorg.preview()["naming_calls"] == 0
    _press_organise(jobs, reorg)
    assert sim.naming == []


@pytest.mark.parametrize("plan, error, reason", [
    ([f"題{i}" for i in range(9)], None, "region_full"),
    (["健康", "這個名稱超過八個字了"], None, "unclear_name"),
    (["其他"], None, "unclear_name"),
    ([], None, "no_names"),
    ("好的，以下是名稱：", None, "not_json"),
    (None, "PROVIDER_ERROR", "PROVIDER_ERROR"),
])
def test_a_failed_naming_call_is_recorded_and_the_batches_name_as_before(tmp_path, plan, error, reason):
    sim = Namer(plan, error=error)
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    job = jobs.create(jobs.grant(consent=_consent(reorg))["id"])
    done = jobs.process(job["id"])
    assert done["state"] == SUCCEEDED
    assert (done["naming"]["status"], done["naming"]["reason"]) == ("failed", reason)
    assert len(sim.naming) == 1 and "NEW REGION SLOTS: 8" in sim.batches[0]
    assert 0 < len(_names(reorg)) <= 8


@pytest.mark.parametrize("error", ["TIMEOUT", "NETWORK", "PROVIDER_ERROR", "UNKNOWN", "RATE_LIMITED"])
def test_a_passing_naming_failure_leaves_the_only_model_open_for_the_batches(tmp_path, error):
    sim = Namer(error=error, models=("m",))
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    done = _press_organise(jobs, reorg)
    assert done["naming"]["reason"] == error
    assert done["state"] == SUCCEEDED and len(sim.batches) == 3 and len(sim.naming) == 1


@pytest.mark.parametrize("error", ["QUOTA_EXHAUSTED", "BILLING_REQUIRED", "AUTH_FAILED", "INVALID_MODEL"])
def test_a_lasting_naming_failure_still_closes_the_model(tmp_path, error):
    sim = Namer(error=error, models=("m",))
    router = _router(sim)
    jobs, reorg = _library(tmp_path, 20, router)
    done = _press_organise(jobs, reorg)
    assert router.route_refusal("qwen", "m") == error
    assert done["state"] == WAITING_APPROVAL and sim.batches == []


def _consent(reorg) -> dict[str, Any]:
    view = reorg.preview()
    return {"purpose": view["purpose"], "provider": view["provider"], "chain": view["chain"], "scope": view["scope"]}


def test_a_restart_after_the_answer_uses_the_stored_names(tmp_path):
    sim = Namer(PLAN)
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    job = jobs.create(jobs.grant(consent=_consent(reorg))["id"])

    def die(*_a: Any) -> None:
        raise ProcessDied()

    jobs._run_batch = die
    with pytest.raises(ProcessDied):
        jobs.process(job["id"])
    again = LibraryJobs(reorg)
    again.recover()
    done = again.process(job["id"])
    assert done["state"] == SUCCEEDED and len(sim.naming) == 1 and _names(reorg) == {"健康"}


def test_a_restart_while_the_naming_call_was_out_does_not_send_it_again(tmp_path):
    sim = Namer(PLAN, dies=True)
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    job = jobs.create(jobs.grant(consent=_consent(reorg))["id"])
    with pytest.raises(ProcessDied):
        jobs.process(job["id"])
    assert jobs.get(job["id"])["naming"]["status"] == "sent"
    again = LibraryJobs(reorg)
    again.recover()
    done = again.process(job["id"])
    assert done["state"] == SUCCEEDED and len(sim.naming) == 1
    assert (done["naming"]["status"], done["naming"]["reason"]) == ("failed", "ambiguous")


def test_a_grant_with_calls_for_the_batches_only_spends_none_on_naming(tmp_path):
    sim = Namer(PLAN)
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    done = jobs.process(jobs.create(jobs.grant(consent=_consent(reorg), max_calls=3)["id"])["id"])
    assert done["state"] == SUCCEEDED and sim.naming == [] and done["naming"]["reason"] == "calls_used_up"


@pytest.mark.parametrize(("left", "batches"), [("one batch", 1), ("half of each batch", 2)])
def test_a_resumed_job_sends_a_naming_call_only_when_its_consent_named_one(tmp_path, monkeypatch, left, batches):
    sim = Namer(PLAN)
    jobs, reorg = _library(tmp_path, 16, _router(sim))
    with monkeypatch.context() as down:
        down.setattr(reorg.router, "eligible_providers", lambda **_k: [])
        job = jobs.process(jobs.create(jobs.grant(consent=_consent(reorg))["id"])["id"])
    assert job["state"] == WAITING_APPROVAL and job["naming"] == {"status": "pending"}
    ids = reorg.preview()["source_ids"]
    for sid in ids[:8] if left == "one batch" else ids[:4] + ids[8:12]:
        reorg._append({"v": 2, "id": f"r_{sid}", "source_id": sid, "status": "REJECTED", "to": {}})
    view = jobs.preview()
    assert (view["batches"], view["naming_calls"]) == (batches, batches - 1)
    done = _press_organise(jobs, reorg)
    assert done["id"] == job["id"] and done["state"] == SUCCEEDED
    assert (len(sim.batches), len(sim.naming)) == (batches, batches - 1)


@pytest.mark.parametrize("limit", [
    {"max_tokens": 30_000},
    {"max_cost_usd": 0.03, "price_per_mtok_usd": 1.0, "max_tokens": 10**6},
])
def test_naming_is_skipped_when_the_batches_would_not_fit_the_budget_after_it(tmp_path, limit):
    sim = Namer(PLAN)
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    done = jobs.process(jobs.create(jobs.grant(consent=_consent(reorg), **limit)["id"])["id"])
    assert done["state"] == SUCCEEDED and sim.naming == [] and len(sim.batches) == 3
    assert done["naming"]["reason"].startswith(("token_budget", "cost_budget"))


def _stopped_after_naming(jobs, reorg, sim) -> dict[str, Any]:
    grant = jobs.grant(consent=_consent(reorg))
    job = jobs.create(grant["id"])
    real = sim.generate_request

    def revoke_then_answer(req, **kw):
        jobs.revoke(grant["id"])
        return real(req, **kw)

    sim.generate_request = revoke_then_answer
    job = jobs.process(job["id"])
    sim.generate_request = real
    assert job["state"] == WAITING_APPROVAL and job["naming"]["names"] == sim.plan and sim.batches == []
    return job


@pytest.mark.parametrize("later", ["suggestion", "region"])
def test_stored_names_are_dropped_when_another_name_appeared_after_naming(tmp_path, monkeypatch, later):
    sim = Namer(["理財", "健康"])
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    job = _stopped_after_naming(jobs, reorg, sim)
    if later == "suggestion":
        reorg._append({"v": 2, "id": "other", "source_id": "src_other", "status": "PENDING",
                       "to": {"new_region": "投資理財"}})
    else:
        monkeypatch.setattr(reorg, "regions", lambda: {"dom_new": "投資理財"})
    done = _press_organise(jobs, reorg)
    assert done["id"] == job["id"] and done["state"] == SUCCEEDED and len(sim.naming) == 1
    assert "理財" not in _listed(sim.batches[0]) and "NEW REGION SLOTS: 7" in sim.batches[0]
    assert (done["naming"]["status"], done["naming"]["reason"]) == ("failed", "names_changed")


def test_stored_names_stay_when_only_names_the_naming_call_knew_became_regions(tmp_path, monkeypatch):
    sim = Namer(["理財", "健康"])
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    reorg._append({"v": 2, "id": "early", "source_id": "src_early", "status": "PENDING", "to": {"new_region": "園藝"}})
    _stopped_after_naming(jobs, reorg, sim)
    monkeypatch.setattr(reorg, "regions", lambda: {"dom_1": "園藝", "dom_2": "健康"})
    done = _press_organise(jobs, reorg)
    assert done["naming"]["status"] == "done" and [_listed(p) for p in sim.batches] == [["理財"]] * 3


def test_a_cancel_during_the_naming_call_stops_the_run(tmp_path):
    sim = Namer(PLAN)
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    job = jobs.create(jobs.grant(consent=_consent(reorg))["id"])
    real = sim.generate_request

    def cancel_then_answer(req, **kw):
        jobs.cancel(job["id"])
        return real(req, **kw)

    sim.generate_request = cancel_then_answer
    assert jobs.process(job["id"])["state"] == CANCELLED
    assert len(sim.naming) == 1 and sim.batches == []


def test_a_grant_and_a_job_stored_before_naming_still_finish(tmp_path):
    sim = Namer(PLAN)
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    ids = reorg.preview()["source_ids"]
    sources = [{"id": sid, "content_hash": reorg.library.page(sid)["content_hash"]} for sid in ids]
    plan = {"batch_size": 8, "batches": 3, "retries_per_batch": 2}
    scope = reorg.scope(ids)
    jobs._append(jobs.grants_file, {
        "id": "grant_old", "purpose": "library_reorg", "workspace_id": WS, "sources": sources, "scope": scope,
        "provider": "qwen", "model": "m", "chain": ["m"], "egress_host": "unknown", "max_calls": 9,
        "max_tokens": 10**6, "plan": plan, "max_cost_usd": None, "price_per_mtok_usd": None,
        "expires_at": "2999-01-01T00:00:00+00:00", "revoked_at": None, "used_calls": 0, "used_tokens_est": 0})
    jobs._append(jobs.jobs_file, {
        "v": 2, "id": "ljob_old", "workspace_id": WS, "kind": "library_reorg", "grant_id": "grant_old",
        "inputs": {"sources": sources, "scope": scope, **plan, "held_by_jobs": {}},
        "pipeline_version": "library-reorg/4", "state": "RUNNING", "reason": None, "provider": "qwen",
        "batches": [{"source_ids": ids[i:i + 8], "status": "pending", "reason": None, "calls": 0} for i in (0, 8, 16)],
        "checkpoint": {"answers": {}}, "cancel_requested_at": None, "result": None,
        "created_at": "2026-12-01T00:00:00+00:00", "at": "2026-12-01T00:00:00+00:00"})
    assert jobs.recover() == ["ljob_old"]
    done = jobs.process("ljob_old")
    assert done["state"] == SUCCEEDED and sim.naming == [] and "NEW REGION SLOTS: 8" in sim.batches[0]

"""SAI-408: one organise run under the Owner's default limits, through the product path.

The product path is the one the 整理 button takes: preview, an Owner grant made the way the UI makes it,
a background job (LibraryJobs.process), the real ModelRouter with the shipped per-call timeout
(config/models.yaml library_call_timeout_seconds) and the request's own max_tokens.

The provider is simulated, no network: its speed and answer length per source come from the SAI-396 run
(docs/reports/2026-11-12-sai-396-placement-suggestion-accuracy.md). A call whose simulated duration passes
the timeout the router hands it is a TIMEOUT; an answer longer than max_tokens is cut off (not JSON).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from sai.knowledge.ingestion.collection import CollectionService
from sai.knowledge.library import Library
from sai.knowledge.library_jobs import FAILED, PARTIAL, SUCCEEDED, WAITING_APPROVAL, LibraryJobs
from sai.knowledge.library_reorg import BATCH_SIZE, LibraryReorg
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse

WS = "workspace.local-default"
#: The shipped config, read from the repository: the sandbox SAI_ROOT has no config folder.
SHIPPED = yaml.safe_load((Path(__file__).resolve().parents[2] / "config" / "models.yaml").read_text(encoding="utf-8"))
SUBJECTS = ["健康", "園藝", "投資理財", "攝影", "歷史", "烘焙", "程式設計", "行銷"]

#: Seconds and answer tokens per source, measured in SAI-396. glm-5.1: a 40-source round took 475.6 s
#: and 11.6k answer tokens (an upper bound: the round includes the failed calls before it answered).
#: deepseek-v4-pro: 18 sources answered in 79.5 s with about 2.6k answer tokens.
GLM_51 = (475.6 / 40, 23156 / 2 / 40)
DEEPSEEK_V4_PRO = (79.5 / 18, 2580 / 18)
#: A fast model that writes long answers (deepseek-v4.1-flash and glm-5.2 used all 4000 tokens on 40 sources).
CUT_OFF = (1.0, 16000 / 4 / 40 * 1.5)


class SimQwen:
    """A Qwen-like provider. rates: model -> (seconds per source, answer tokens per source).
    `garbage` answers that many calls with plain text first. `quota` lists models with no free quota."""

    def __init__(self, rates: dict[str, tuple[float, float]], *, garbage: int = 0,
                 quota: tuple[str, ...] = ()) -> None:
        self.name, self.model = "qwen", next(iter(rates))
        self.rates, self.garbage, self.quota = rates, garbage, set(quota)
        self.calls: list[dict[str, Any]] = []

    def available(self) -> bool:
        return True

    def configured(self) -> bool:
        return True

    def generate_request(self, req: ModelRequest, **kw: Any) -> ModelResponse:
        model = kw.get("model") or self.model
        rows = [json.loads(line) for line in req.prompt.split("CATALOGUE:\n", 1)[1].splitlines() if line.startswith("{")]
        per_s, per_tok = self.rates[model]
        seconds, tokens = per_s * len(rows), per_tok * len(rows)
        self.calls.append({"model": model, "sources": len(rows), "seconds": seconds, "timeout": kw.get("timeout"),
                           "max_tokens": req.max_tokens})
        if model in self.quota:
            return ModelResponse(text="", provider="qwen", model=model, status="error", error="quota",
                                 error_code="QUOTA_EXHAUSTED")
        if kw.get("timeout") is not None and seconds > float(kw["timeout"]):
            return ModelResponse(text="", provider="qwen", model=model, status="error", error="read timed out",
                                 error_code="TIMEOUT")
        if self.garbage:
            self.garbage -= 1
            return ModelResponse(text="好的，以下是建議：", provider="qwen", model=model, status="ok", latency_ms=1.0)
        text = json.dumps({"proposals": [{"source_id": r["id"], "region_id": None,
                                          "new_region": r["head"].split()[0], "title": None, "reason": "主題"}
                                         for r in rows]}, ensure_ascii=False)
        if tokens > (req.max_tokens or 10**9):
            text = text[: int(len(text) * req.max_tokens / tokens)]  # cut off at the token limit
        return ModelResponse(text=text, provider="qwen", model=model, status="ok", latency_ms=seconds * 1000)

    def generate(self, prompt: str, **kw: Any) -> ModelResponse:
        return self.generate_request(ModelRequest(prompt=prompt), **kw)


def _router(provider: SimQwen) -> ModelRouter:
    chain = list(provider.rates)
    cfg = {
        "providers": {"mock": {"enabled": True}, "qwen": {"model": chain[0], "model_chain": {"GENERAL": chain}}},
        "routing_rules": {"library": ["qwen", "mock"], "default": ["qwen", "mock"]},
        "privacy_preference": {"balanced": {"allow": ["mock", "qwen"]}},
        # The shipped default, not a test value.
        "library_call_timeout_seconds": SHIPPED["library_call_timeout_seconds"],
    }
    r = ModelRouter(config=cfg)
    r.providers = {"mock": SimQwen({"mock-v0": (0, 0)}), "qwen": provider}
    r.model_sources = {"qwen": {"env_var": "QWEN_MODEL", "env_model": None, "config_model": chain[0]}}
    r.apply_settings()
    return r


def _html(title: str, body: str) -> bytes:
    return f"<html><head><title>{title}</title></head><body><h1>{title}</h1><p>{body}</p></body></html>".encode()


def _library(tmp_path, count: int, router: ModelRouter) -> tuple[LibraryJobs, LibraryReorg]:
    staging = tmp_path / "staging"
    library = Library(WS, root=tmp_path / "knowledge", staging_root=staging)
    service = CollectionService(root=tmp_path / "col", staging_root=staging)
    service.library = library
    cid = service.create(WS, "匯入")["id"]
    for i in range(count):
        data = _html(f"doc{i:03d}", f"{SUBJECTS[i % len(SUBJECTS)]} 第 {i} 份筆記的內容")
        service.add_file(cid, WS, f"d/doc{i:03d}.html", lambda sink, d=data: (sink(d), len(d))[1])
    service.inventory(cid, WS)
    reorg = LibraryReorg(library, router=router)
    return LibraryJobs(reorg), reorg


def _press_organise(jobs: LibraryJobs, reorg: LibraryReorg) -> dict[str, Any]:
    """What the button does: preview, a grant for exactly the calls the preview names, one job, run it."""
    view = reorg.preview()
    consent = {"purpose": view["purpose"], "provider": view["provider"], "chain": view["chain"],
               "scope": view["scope"]}
    grant = jobs.grant(consent=consent, max_calls=view["max_calls"], ttl_hours=24)
    assert grant["max_calls"] == view["max_calls"]
    return jobs.process(jobs.create(grant["id"])["id"])


def test_the_default_timeout_is_the_shipped_one():
    assert SHIPPED["library_call_timeout_seconds"] == 120


def test_a_slow_fallback_model_finishes_100_sources_in_batches(tmp_path):
    """Before SAI-408 one call carried 40 sources: 476 s on this model, so TIMEOUT and FAILED provider_error."""
    sim = SimQwen({"qwen3.8-max": DEEPSEEK_V4_PRO, "glm-5.1": GLM_51}, quota=("qwen3.8-max",))
    jobs, reorg = _library(tmp_path, 100, _router(sim))
    done = _press_organise(jobs, reorg)
    assert done["state"] == SUCCEEDED, (done["state"], done["reason"])
    assert len(done["batches"]) == 13 and all(b["status"] == "done" for b in done["batches"])
    assert len(reorg.pending()) == 100
    answered = [c for c in sim.calls if c["model"] == "glm-5.1"]
    assert all(c["sources"] <= BATCH_SIZE and c["seconds"] < c["timeout"] * 0.8 for c in answered)


def test_a_cut_off_answer_is_retried_within_the_batch_budget(tmp_path):
    """Before SAI-408: 40 sources cut off at 4000 tokens, the retry needed a second call the one-call grant
    did not have, so FAILED not_json. Now each batch fits the token limit."""
    sim = SimQwen({"deepseek-v4.1-flash": CUT_OFF})
    jobs, reorg = _library(tmp_path, 40, _router(sim))
    done = _press_organise(jobs, reorg)
    assert done["state"] == SUCCEEDED, (done["state"], done["reason"])
    assert len(reorg.pending()) == 40
    assert all(c["sources"] * CUT_OFF[1] <= c["max_tokens"] for c in sim.calls)


def test_one_answer_that_is_not_json_costs_one_retry_the_consent_named(tmp_path):
    """Before SAI-408: the UI grant had max_calls 1, so the not_json retry was refused (FAILED not_json)."""
    sim = SimQwen({"deepseek-v4-pro": DEEPSEEK_V4_PRO}, garbage=1)
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    done = _press_organise(jobs, reorg)
    assert done["state"] == SUCCEEDED, (done["state"], done["reason"])
    assert [b["calls"] for b in done["batches"]] == [2, 1, 1]
    assert jobs.get_grant(done["grant_id"])["used_calls"] == 4 <= jobs.get_grant(done["grant_id"])["max_calls"]


def test_a_timeout_fails_its_batch_keeps_the_others_and_a_second_press_covers_the_rest(tmp_path):
    # 9 s per source: a batch of 8 (72 s) fits the 120 s timeout. The second batch meets a slow spell (160 s).
    # The timed-out model then cools down, so the third batch starts on the next model of the chain.
    sim = SimQwen({"deepseek-v4-pro": (9.0, 100.0), "glm-5.1": (9.0, 100.0)})
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    real = reorg.build_request

    def slow_second(rows, *rest):
        sim.rates["deepseek-v4-pro"] = (20.0, 100.0) if len(sim.calls) == 1 else (9.0, 100.0)
        return real(rows, *rest)

    reorg.build_request = slow_second
    done = _press_organise(jobs, reorg)
    reorg.build_request = real
    assert done["state"] == PARTIAL and done["reason"] == "batches_failed"
    assert [b["status"] for b in done["batches"]] == ["done", "failed", "done"]
    assert done["batches"][1]["reason"] == "timed_out" and done["batches"][1]["calls"] == 1
    assert len(reorg.pending()) == 12
    # The second press covers only the 8 sources that still have no suggestion, and duplicates nothing.
    view = reorg.preview()
    assert sorted(view["source_ids"]) == sorted(done["batches"][1]["source_ids"])
    again = _press_organise(jobs, reorg)
    assert again["state"] == SUCCEEDED and len(reorg.pending()) == 20
    assert len({p["source_id"] for p in reorg.pending()}) == 20


def test_no_free_quota_stops_the_run_and_says_so(tmp_path):
    sim = SimQwen({"qwen3.8-max": DEEPSEEK_V4_PRO, "glm-5.1": GLM_51}, quota=("qwen3.8-max", "glm-5.1"))
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    done = _press_organise(jobs, reorg)
    assert done["state"] == WAITING_APPROVAL and done["reason"] == "no_free_quota"
    assert done["batches"][0]["reason"] == "no_free_quota"
    assert [b["status"] for b in done["batches"][1:]] == ["pending", "pending"]
    assert reorg.pending() == []


def test_the_grant_never_pays_more_than_the_consent_named(tmp_path):
    # Every answer is plain text: each batch uses its call and its retries, never more, then fails not_json.
    sim = SimQwen({"a": DEEPSEEK_V4_PRO, "b": DEEPSEEK_V4_PRO, "c": DEEPSEEK_V4_PRO}, garbage=10**6)
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    view = reorg.preview()
    done = _press_organise(jobs, reorg)
    grant = jobs.get_grant(done["grant_id"])
    assert done["state"] == FAILED and done["reason"] == "batches_failed"
    assert all(b["reason"] == "not_json" for b in done["batches"])
    assert grant["used_calls"] == len(sim.calls) == view["max_calls"] == 9


def test_a_used_up_grant_stops_the_run_before_any_call(tmp_path):
    sim = SimQwen({"deepseek-v4-pro": DEEPSEEK_V4_PRO})
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    view = reorg.preview()
    consent = {"purpose": view["purpose"], "provider": view["provider"], "chain": view["chain"],
               "scope": view["scope"]}
    grant = jobs.grant(consent=consent, max_calls=1)  # the Owner may give less than the plan, never more
    done = jobs.process(jobs.create(grant["id"])["id"])
    assert done["state"] == WAITING_APPROVAL and done["reason"] == "calls_used_up"
    assert [b["status"] for b in done["batches"]] == ["done", "pending", "pending"]
    assert len(sim.calls) == 1


def test_later_batches_see_new_names_suggested_earlier_and_the_cap_holds(tmp_path):
    seen: list[str] = []

    class Inventive(SimQwen):
        """Each batch invents fresh names unless the prompt lists suggested ones; it never reuses them."""

        def generate_request(self, req, **kw):
            seen.append(req.prompt)
            rows = [json.loads(line) for line in req.prompt.split("CATALOGUE:\n", 1)[1].splitlines()]
            text = json.dumps({"proposals": [{"source_id": r["id"], "new_region": f"題{len(seen)}{i}"}
                                             for i, r in enumerate(rows)]}, ensure_ascii=False)
            return ModelResponse(text=text, provider="qwen", model="m", status="ok", latency_ms=1.0)

    sim = Inventive({"m": (1.0, 10.0)})
    jobs, reorg = _library(tmp_path, 24, _router(sim))
    done = _press_organise(jobs, reorg)
    assert done["state"] == SUCCEEDED
    names = {p["to"]["new_region"] for p in reorg.pending() if p["to"]["new_region"]}
    assert len(names) == 8  # 8 regions at most across the run
    # The second batch was shown the first batch's names and the slots they took.
    assert "SUGGESTED NEW REGIONS:" in seen[1] and "題10" in seen[1] and "NEW REGION SLOTS: 0" in seen[1]
    assert done["result"]["counts"]["region_full"] == 16
    # Every batch sees the titles of the whole run (24), not only its own 8.
    assert all(len(json.loads(p.split("RUN TITLES: ", 1)[1].split("\n", 1)[0])) == 24 for p in seen)


@pytest.mark.parametrize("old", [
    {"id": "ljob_old", "workspace_id": WS, "kind": "library_reorg", "grant_id": "g", "inputs": {"sources": [],
     "scope": "x"}, "state": "FAILED", "reason": "provider_error",
     "phases": {"catalogue": {"status": "SUCCEEDED", "attempts": 1, "error": None}},
     "provider_call": {"status": "answered", "provider": "qwen", "model": "m"}, "checkpoint": {},
     "cancel_requested_at": None, "result": None, "created_at": "2026-11-12T00:00:00+00:00",
     "at": "2026-11-12T00:00:00+00:00"},
])
def test_a_job_row_from_before_batches_still_loads(tmp_path, old):
    sim = SimQwen({"m": (1.0, 10.0)})
    jobs, _reorg = _library(tmp_path, 1, _router(sim))
    jobs._append(jobs.jobs_file, old)
    assert jobs.get("ljob_old")["reason"] == "provider_error" and jobs.list()[0]["id"] == "ljob_old"
    from sai.knowledge.library_reorg import ReorgError

    with pytest.raises(ReorgError) as err:
        jobs.retry("ljob_old")
    assert err.value.code == "outdated_job"


# -- review fixes --------------------------------------------------------------------------


def test_the_benchmark_presses_the_button_and_covers_every_source(monkeypatch, tmp_path):
    """The direct route is gone (404); the benchmark's press goes through grant and job and covers all sources,
    not the first batch only."""
    import sys
    import threading
    from http.server import ThreadingHTTPServer

    from sai.runtime import server as srv
    from sai.runtime.core import SaiCore
    from tests.test_runtime_settings_002 import _post

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import library_benchmark as lb

    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True)
    cid = core.collections.create(WS, "c")["id"]
    for i in range(10):
        data = _html(f"doc{i:02d}", f"{SUBJECTS[i % len(SUBJECTS)]} 第 {i} 份")
        core.collections.add_file(cid, WS, f"d/doc{i:02d}.html", lambda sink, d=data: (sink(d), len(d))[1])
    core.collections.inventory(cid, WS)
    sim = SimQwen({"deepseek-v4-pro": DEEPSEEK_V4_PRO})
    core.router = _router(sim)
    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        assert _post(f"{base}/v1/library/reorganize", {"consent": {}})[0] == 404
        press = lb.press_organise(lb.Runtime(base), poll=0.1)
    finally:
        httpd.shutdown()
    assert press["state"] == SUCCEEDED and press["catalogue"] == 10 and press["planned_batches"] == 2
    assert press["proposals"] == 10 and press["used_calls"] == 2 == len(sim.calls)


def test_a_second_press_while_a_run_moves_gets_that_run_and_pays_nothing(tmp_path):
    sim = SimQwen({"deepseek-v4-pro": DEEPSEEK_V4_PRO})
    jobs, reorg = _library(tmp_path, 20, _router(sim))
    view = reorg.preview()
    consent = {"purpose": view["purpose"], "provider": view["provider"], "chain": view["chain"],
               "scope": view["scope"]}
    first, second = (jobs.grant(consent=consent, max_calls=view["max_calls"]) for _ in range(2))
    job = jobs.create(first["id"])
    assert jobs.create(second["id"])["id"] == job["id"]  # the same run, not a second one
    done = jobs.process(job["id"])
    assert done["state"] == SUCCEEDED and len(sim.calls) == 3
    assert jobs.get_grant(second["id"])["used_calls"] == 0
    assert len([j for j in jobs.list() if j.get("kind") == "library_reorg"]) == 1


def test_sources_already_asked_go_behind_sources_never_sent(monkeypatch, tmp_path):
    from sai.knowledge import library_reorg

    monkeypatch.setattr(library_reorg, "MAX_CATALOGUE", 3)
    sim = SimQwen({"deepseek-v4-pro": DEEPSEEK_V4_PRO})
    jobs, reorg = _library(tmp_path, 5, _router(sim))
    first = reorg.preview()["source_ids"]
    assert _press_organise(jobs, reorg)["state"] == SUCCEEDED
    for proposal in reorg.pending():
        reorg.reject(proposal["id"])  # the Owner says no to all three
    # Rejected sources stay out; the two never sent fill the run.
    assert reorg.preview()["source_ids"] == [sid for sid in reorg.preview()["source_ids"] if sid not in first]
    assert reorg.preview()["count"] == 2


def test_retry_keeps_an_answered_batch_and_does_not_pay_for_it_again(tmp_path):
    sim = SimQwen({"deepseek-v4-pro": DEEPSEEK_V4_PRO})
    jobs, reorg = _library(tmp_path, 10, _router(sim))
    done = _press_organise(jobs, reorg)
    assert done["state"] == SUCCEEDED and len(sim.calls) == 2
    # As if the run stopped after the second answer was kept but before it was written.
    batches = [done["batches"][0], {**done["batches"][1], "status": "answered"}]
    jobs._save(done, state=FAILED, reason="batches_failed", batches=batches)
    paid = jobs.get_grant(done["grant_id"])["used_calls"]
    retried = jobs.retry(done["id"])
    assert [b["status"] for b in retried["batches"]] == ["done", "answered"]
    again = jobs.process(done["id"])
    assert again["state"] == SUCCEEDED and len(sim.calls) == 2  # no new call
    assert jobs.get_grant(done["grant_id"])["used_calls"] == paid and len(reorg.pending()) == 10


def test_two_presses_at_the_same_moment_make_one_run(tmp_path):
    """The check for a running job and the write of a new one happen under one lock: a press that arrives while
    the other is still writing its job waits for it, then gets it."""
    import threading
    import time

    sim = SimQwen({"deepseek-v4-pro": DEEPSEEK_V4_PRO})
    jobs, reorg = _library(tmp_path, 10, _router(sim))
    view = reorg.preview()
    consent = {"purpose": view["purpose"], "provider": view["provider"], "chain": view["chain"],
               "scope": view["scope"]}
    grants = [jobs.grant(consent=consent, max_calls=view["max_calls"]) for _ in range(2)]
    real = jobs._append

    def slow_append(path, row):
        if path == jobs.jobs_file:
            time.sleep(0.3)  # the other press arrives while this job is being written
        return real(path, row)

    jobs._append = slow_append
    made: list[dict] = []
    threads = [threading.Thread(target=lambda g=g: made.append(jobs.create(g["id"]))) for g in grants]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert len(made) == 2 and made[0]["id"] == made[1]["id"]
    assert len([j for j in jobs.list() if j.get("kind") == "library_reorg"]) == 1


def _sent(sim: SimQwen) -> int:
    return sum(call["sources"] for call in sim.calls)


def test_rejected_sources_stay_out_of_later_runs_until_asked_again(tmp_path):
    sim = SimQwen({"deepseek-v4-pro": DEEPSEEK_V4_PRO})
    jobs, reorg = _library(tmp_path, 125, _router(sim))
    assert _press_organise(jobs, reorg)["state"] == SUCCEEDED and _sent(sim) == 120
    pending = reorg.pending()
    assert len(pending) == 120
    for proposal in pending:
        reorg.reject(proposal["id"])
    rejected = {p["source_id"] for p in pending}

    view = reorg.preview()
    assert view["count"] == 5 and not set(view["source_ids"]) & rejected
    assert set(view["excluded_ids"]) == rejected
    sim.calls.clear()
    assert _press_organise(jobs, reorg)["state"] == SUCCEEDED
    assert _sent(sim) == 5  # the grant and the sent catalogue hold only the five never asked

    for proposal in reorg.pending():
        reorg.reject(proposal["id"])
    assert reorg.preview()["count"] == 0
    back = sorted(rejected)[0]
    assert reorg.ask_again(back) == {"source_id": back, "cleared": 1}
    view = reorg.preview()
    assert view["source_ids"] == [back] and back not in view["excluded_ids"]
    sim.calls.clear()
    assert _press_organise(jobs, reorg)["state"] == SUCCEEDED and _sent(sim) == 1
    # The same suggestion as the one rejected is shown again: the Owner asked again.
    assert [p["source_id"] for p in reorg.pending()] == [back]


def test_ask_again_needs_a_rejected_source(tmp_path):
    from sai.knowledge.library_reorg import ReorgError

    _jobs, reorg = _library(tmp_path, 1, _router(SimQwen({"deepseek-v4-pro": DEEPSEEK_V4_PRO})))
    with pytest.raises(ReorgError) as err:
        reorg.ask_again(reorg.preview()["source_ids"][0])
    assert err.value.code == "not_rejected"


def test_a_new_revision_of_a_rejected_source_comes_back(tmp_path):
    sim = SimQwen({"deepseek-v4-pro": DEEPSEEK_V4_PRO})
    jobs, reorg = _library(tmp_path, 2, _router(sim))
    _press_organise(jobs, reorg)
    for proposal in reorg.pending():
        reorg.reject(proposal["id"])
    assert reorg.preview()["count"] == 0
    service = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    service.library = reorg.library
    cid = service.create(WS, "改版")["id"]
    data = _html("doc000", "健康 改寫過的內容")
    service.add_file(cid, WS, "d/doc000.html", lambda sink: (sink(data), len(data))[1])
    item = service.inventory(cid, WS)["items"][0]
    assert item.get("revision") == 2
    view = reorg.preview()
    assert view["source_ids"] == [f"source.ingest.{item['run_id']}"] and len(view["excluded_ids"]) == 1


def test_a_rejected_row_from_before_ask_again_still_loads_and_excludes(tmp_path):
    _jobs, reorg = _library(tmp_path, 2, _router(SimQwen({"deepseek-v4-pro": DEEPSEEK_V4_PRO})))
    sid = reorg.preview()["source_ids"][0]
    old = {"v": 2, "id": "prop_old", "source_id": sid, "from": {"region_id": None, "region_name": None, "title": "t"},
           "to": {"region_id": None, "region_name": None, "new_region": "健康", "title": "t"}, "reason": "",
           "by": "sai", "status": "REJECTED", "request_id": "r", "pipeline_version": "library-reorg/4",
           "model": "m", "provider": "qwen", "consent_scope": "s", "at": "2026-11-12T00:00:00+00:00"}
    reorg.file.parent.mkdir(parents=True, exist_ok=True)
    reorg.file.write_text(json.dumps(old, ensure_ascii=False) + "\n", encoding="utf-8")
    assert reorg.excluded() == {sid} and sid not in reorg.preview()["source_ids"]
    reorg.ask_again(sid)
    lines = reorg.file.read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0]) == old and len(lines) == 2  # append-only: the old row is untouched
    assert sid in reorg.preview()["source_ids"]

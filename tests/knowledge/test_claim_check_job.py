"""The region page's checks as a job (SAI-432): one condition for 「還沒檢查意思」, batches, the job status and the
kept result. Fake router only; every file lives under tmp_path."""

from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace

import pytest

from sai.knowledge import claim_check
from sai.knowledge.claims import ClaimError, ClaimStore, awaits_model
from sai.runtime import essence, support
from tests.knowledge.test_claim_store_library import _get, _post, _serve, regions
from tests.knowledge.test_claim_support_check import ROUTE, _consent, _labels, _region_with_claim
from tests.knowledge.test_library_reorg import FILES, FakeRouter, _core, _setup


def _region_with_claims(tmp_path, texts):
    library, _s, ids, _v = _setup(tmp_path, FILES)
    a = ids["note.html"]
    (rid,) = regions(library, "護理")
    library.move_to_region(a, rid)
    reply = json.dumps({"logic": [{"text": t, "source_ids": [a], "kind": "stated",
                                   "support": [{"source_id": a, "quote": "血壓 高血壓 護理 評估"}]} for t in texts],
                        "stances": []}, ensure_ascii=False)
    essence.respond(_core(library, FakeRouter(reply)), {"region_id": rid, "language": "zh-TW"})
    return library, ClaimStore.for_library(library), rid


def _wait(store, job_id):
    for _ in range(200):
        seen = claim_check.job(store, job_id)
        if seen["state"] != "running":
            return seen
        time.sleep(0.05)
    raise AssertionError("job still running")


class Down(FakeRouter):
    def generate_request(self, request, task_type=None, **kw):
        self.requests.append(request)
        return SimpleNamespace(status="error", text="", error="boom", error_code="PROVIDER_ERROR",
                               model="m", provider="fakeprov")


MIXED = [{"check": "negation", "result": "fail", "label": "NEUTRAL", "uncertain": True},
         {"check": "numbers", "result": "fail", "label": "NEUTRAL"}]
UNCERTAIN = [{"check": "negation", "result": "fail", "label": "NEUTRAL", "uncertain": True}]


def test_an_uncertain_check_beside_a_firm_failure_is_not_counted_as_unchecked(tmp_path, monkeypatch):
    """The seed data of 2026-11-09: an uncertain negation check named the label and a firm numbers check also
    failed. The card counted 「還沒檢查意思 1」 and the support check found nothing to ask."""
    monkeypatch.setattr(support, "local_checks", lambda *a, **k: [dict(c) for c in MIXED])
    assert support.combine(MIXED) == ("NEUTRAL", "negation")
    assert not awaits_model(MIXED, None) and awaits_model(UNCERTAIN, None)
    assert not awaits_model(UNCERTAIN, "NEUTRAL")
    _library, store, region_id = _region_with_claim(tmp_path)
    claim = store.list(region_id=region_id)[0]
    assert (claim.quote_only_count, claim.mismatch_count) == (0, 1)
    assert store.to_check(region_id) == []


def test_the_unchecked_count_and_the_support_check_use_one_condition(tmp_path, monkeypatch):
    monkeypatch.setattr(support, "local_checks", lambda *a, **k: [dict(c) for c in UNCERTAIN])
    _library, store, region_id = _region_with_claims(tmp_path, ["評估血壓很重要", "護理要評估血壓"])
    claims = store.list(region_id=region_id)
    asked = {row["id"] for row in store.to_check(region_id)}
    assert asked == {e.id for c in claims for e in c.support if e.counted == "quote_only"}
    assert len(asked) == 2 and sum(c.quote_only_count for c in claims) == 2


def test_a_check_is_sent_in_batches_and_counts_its_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(claim_check, "BATCH", 1)
    _library, store, region_id = _region_with_claims(tmp_path, ["評估血壓很重要", "護理要評估血壓"])
    router = FakeRouter(_labels("NEUTRAL"))
    view, asked = claim_check._plan(store, router, ROUTE, region_id)
    assert (view["evidence"], view["calls"]) == (2, 2)
    seen = []
    out = claim_check._execute(store, router, ROUTE, region_id, view, asked, "support", seen.append)
    assert len(router.requests) == 2 and seen == [0, 1, 2]
    assert (out["calls"], out["asked"], out["labelled"]) == (2, 2, 2)
    assert {r["outcome"] for r in out["results"]} == {"unclear"}
    assert {r["claim_id"] for r in out["results"]} == {c.id for c in store.list(region_id=region_id)}


def test_a_finished_check_is_kept_and_read_back_after_a_reload(tmp_path):
    library, store, region_id = _region_with_claim(tmp_path)
    router = FakeRouter(_labels("ENTAILED"))
    assert claim_check.last(store, region_id) is None
    body = {"region_id": region_id, "consent": _consent(claim_check.preview(store, router, ROUTE, region_id))}
    out = claim_check.run(store, router, ROUTE, body)
    again = ClaimStore.for_library(library)  # a new store reads the file again, as a restart does
    kept = claim_check.last(again, region_id)
    assert kept == out["check"] and kept["v"] == claim_check.RESULT_VERSION
    assert (kept["asked"], kept["results"][0]["outcome"]) == (1, "supports")
    assert claim_check.last(again, region_id, "contradictions") is None
    assert claim_check.last(again, "dom_other") is None


def test_a_version_one_row_still_loads_and_an_unknown_version_is_skipped(tmp_path):
    _library, store, region_id = _region_with_claim(tmp_path)
    row = {"v": 1, "kind": "support", "region_id": region_id, "tenant_id": store.tenant_id,
           "at": "2026-11-14T08:00:00+00:00", "provider": "p", "model": "m", "calls": 1, "planned_calls": 1,
           "asked": 1, "labelled": 1, "error": None,
           "results": [{"claim_id": "clm_x", "text": "t", "quote": "q", "model_label": "ENTAILED",
                        "outcome": "supports"}]}
    path = store.file.with_name(claim_check.FILE_NAME)
    path.write_text(json.dumps(row) + "\n" + json.dumps({**row, "v": 99}) + "\n", encoding="utf-8")
    assert claim_check.last(store, region_id) == row


def test_a_check_job_reports_n_of_n_and_keeps_its_result(tmp_path):
    _library, store, region_id = _region_with_claim(tmp_path)
    gate = threading.Event()

    def answer(request):
        gate.wait(10)
        return _labels("ENTAILED")(request)

    router = FakeRouter(answer)
    body = {"region_id": region_id, "consent": _consent(claim_check.preview(store, router, ROUTE, region_id))}
    job = claim_check.start(store, router, ROUTE, body)
    assert (job["state"], job["done"], job["total"]) == ("running", 0, 1)
    assert claim_check.running(store, region_id)["id"] == job["id"]
    with pytest.raises(ClaimError) as err:
        claim_check.start(store, router, ROUTE, body)
    assert (err.value.code, err.value.status) == ("check_running", 409)
    gate.set()
    seen = _wait(store, job["id"])
    assert (seen["state"], seen["done"], seen["total"], seen["error"]) == ("done", 1, 1, None)
    assert seen["check"] == claim_check.last(store, region_id)
    assert claim_check.running(store, region_id) is None
    assert store.list(region_id=region_id)[0].support_count == 1


def test_the_sync_check_and_the_job_share_one_running_slot(tmp_path):
    """The old sync route asked the model about the same evidence as a running job. Now the second one gets 409,
    whichever came first, and the model is asked once."""
    _library, store, region_id = _region_with_claim(tmp_path)
    gate = threading.Event()

    def answer(request):
        gate.wait(10)
        return _labels("ENTAILED")(request)

    router = FakeRouter(answer)
    body = {"region_id": region_id, "consent": _consent(claim_check.preview(store, router, ROUTE, region_id))}
    job = claim_check.start(store, router, ROUTE, body)
    with pytest.raises(ClaimError) as err:
        claim_check.run(store, router, ROUTE, body)
    assert (err.value.code, err.value.status) == ("check_running", 409)
    gate.set()
    assert _wait(store, job["id"])["state"] == "done" and len(router.requests) == 1

    _library, store, region_id = _region_with_claim(tmp_path / "second")
    gate.clear()
    body = {"region_id": region_id, "consent": _consent(claim_check.preview(store, router, ROUTE, region_id))}
    sync = threading.Thread(target=claim_check.run, args=(store, router, ROUTE, body))
    sync.start()
    for _ in range(200):
        if claim_check.running(store, region_id):
            break
        time.sleep(0.01)
    with pytest.raises(ClaimError) as err:
        claim_check.start(store, router, ROUTE, body)
    assert (err.value.code, err.value.status) == ("check_running", 409)
    gate.set()
    sync.join(10)
    assert claim_check.running(store, region_id) is None and len(router.requests) == 2


def test_a_sync_check_that_raises_frees_its_slot(tmp_path, monkeypatch):
    _library, store, region_id = _region_with_claim(tmp_path)
    router = FakeRouter(_labels("ENTAILED"))
    body = {"region_id": region_id, "consent": _consent(claim_check.preview(store, router, ROUTE, region_id))}

    def boom(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(claim_check, "append_jsonl_line", boom)
    with pytest.raises(OSError):
        claim_check.run(store, router, ROUTE, body)
    assert claim_check.running(store, region_id) is None


def test_a_check_still_planning_holds_the_slot(tmp_path, monkeypatch):
    """A plan built outside the slot could hold the evidence a running check is answering, and the model would be
    asked about it twice. The slot is taken before the plan, so a second check that starts meanwhile gets 409."""
    _library, store, region_id = _region_with_claim(tmp_path)
    router = FakeRouter(_labels("ENTAILED"))
    body = {"region_id": region_id, "consent": _consent(claim_check.preview(store, router, ROUTE, region_id))}
    planning, release = threading.Event(), threading.Event()
    plan = claim_check._plan

    def slow_plan(*args, **kwargs):
        if not planning.is_set():
            planning.set()
            release.wait(10)
        return plan(*args, **kwargs)

    monkeypatch.setattr(claim_check, "_plan", slow_plan)
    sync = threading.Thread(target=claim_check.run, args=(store, router, ROUTE, body))
    sync.start()
    assert planning.wait(10)
    with pytest.raises(ClaimError) as err:
        claim_check.start(store, router, ROUTE, body)
    assert (err.value.code, err.value.status) == ("check_running", 409)
    release.set()
    sync.join(10)
    assert claim_check.running(store, region_id) is None and len(router.requests) == 1


@pytest.mark.parametrize("change", ["consent", "nothing_to_check"])
def test_a_refused_check_frees_its_slot(tmp_path, change):
    _library, store, region_id = _region_with_claim(tmp_path)
    router = FakeRouter(_labels("ENTAILED"))
    consent = _consent(claim_check.preview(store, router, ROUTE, region_id))
    if change == "consent":
        consent["scope"] = "other"
    else:
        claim_check.run(store, router, ROUTE, {"region_id": region_id, "consent": consent})
    for check in (claim_check.run, claim_check.start):
        with pytest.raises(ClaimError) as err:
            check(store, router, ROUTE, {"region_id": region_id, "consent": consent})
        assert err.value.status == 409 and err.value.code != "check_running"
        assert claim_check.running(store, region_id) is None


def test_a_job_whose_thread_cannot_start_frees_its_slot(tmp_path, monkeypatch):
    _library, store, region_id = _region_with_claim(tmp_path)
    router = FakeRouter(_labels("ENTAILED"))
    body = {"region_id": region_id, "consent": _consent(claim_check.preview(store, router, ROUTE, region_id))}

    class NoThread:
        def __init__(self, *_a, **_k):
            pass

        def start(self):
            raise RuntimeError("can't start new thread")

    monkeypatch.setattr(claim_check, "threading", SimpleNamespace(Thread=NoThread))
    with pytest.raises(RuntimeError):
        claim_check.start(store, router, ROUTE, body)
    assert claim_check.running(store, region_id) is None


def _log(store, region_id, n_other=300):
    row = {"v": 1, "kind": "support", "region_id": region_id, "tenant_id": store.tenant_id, "at": "t",
           "results": [{"text": "長句" * 40}]}
    other = {**row, "region_id": "dom_other"}
    lines = [json.dumps({**row, "at": "old"}, ensure_ascii=False), "{torn"]
    lines += [json.dumps({**other, "at": str(i)}, ensure_ascii=False) for i in range(n_other)]
    path = store.file.with_name(claim_check.FILE_NAME)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path, row


def _scans(monkeypatch):
    seen = []
    scan = claim_check._scan

    def spy(f, start, rows):
        end = scan(f, start, rows)
        seen.append((start, end))
        return end

    monkeypatch.setattr(claim_check, "_scan", spy)
    return seen


def test_last_reads_one_row_through_the_index_and_still_finds_an_old_row(tmp_path, monkeypatch):
    """SAI-490: a region never checked (common for contradictions) read the whole log back to its first line."""
    _library, store, region_id = _region_with_claim(tmp_path)
    path, row = _log(store, region_id)
    seen = _scans(monkeypatch)
    assert claim_check.last(store, region_id)["at"] == "old"  # written before the index existed
    assert seen == [(0, path.stat().st_size)] and path.with_name(claim_check.INDEX_NAME).exists()
    seen.clear()
    assert claim_check.last(store, "dom_never") is None
    assert claim_check.last(store, region_id, "contradictions") is None
    assert claim_check.last(store, "dom_other")["at"] == "299"
    assert seen == []  # nothing appended: no read of the log beyond the one row
    size = path.stat().st_size
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({**row, "at": "new"}) + "\n" + json.dumps({**row, "at": "torn"}))
    assert claim_check.last(store, region_id)["at"] == "new"
    assert seen[0][0] == size  # only what was appended since
    assert claim_check.last(store, region_id)["at"] == "new"  # the torn tail is not indexed yet
    with path.open("a", encoding="utf-8") as f:
        f.write("\n")
    assert claim_check.last(store, region_id)["at"] == "torn"


@pytest.mark.parametrize("damage", ["garbage", "bad_offset", "longer_than_log", "other_version"])
def test_a_broken_index_is_rebuilt(tmp_path, damage):
    _library, store, region_id = _region_with_claim(tmp_path)
    path, _row = _log(store, region_id, n_other=3)
    index = path.with_name(claim_check.INDEX_NAME)
    assert claim_check.last(store, region_id)["at"] == "old"
    idx = json.loads(index.read_text(encoding="utf-8"))
    if damage == "garbage":
        index.write_text("{not json", encoding="utf-8")
    elif damage == "bad_offset":
        idx["rows"] = {k: 3 for k in idx["rows"]}  # inside the first row: parses as no row
        index.write_text(json.dumps(idx), encoding="utf-8")
    elif damage == "longer_than_log":
        idx["size"] += 10 ** 6
        index.write_text(json.dumps(idx), encoding="utf-8")
    else:
        index.write_text(json.dumps({**idx, "v": 99}), encoding="utf-8")
    assert claim_check.last(store, region_id)["at"] == "old"
    assert claim_check.last(store, "dom_other")["at"] == "2"
    assert json.loads(index.read_text(encoding="utf-8"))["size"] == path.stat().st_size


def test_last_without_a_log_is_none_and_writes_no_index(tmp_path):
    _library, store, region_id = _region_with_claim(tmp_path)
    assert claim_check.last(store, region_id) is None
    assert not store.file.with_name(claim_check.INDEX_NAME).exists()


def test_a_cancelled_job_keeps_the_batches_asked_and_skips_the_rest(tmp_path, monkeypatch):
    monkeypatch.setattr(claim_check, "BATCH", 1)
    _library, store, region_id = _region_with_claims(tmp_path, ["評估血壓很重要", "護理要評估血壓"])
    asking, gate = threading.Event(), threading.Event()

    def answer(request):
        asking.set()
        gate.wait(10)
        return _labels("ENTAILED")(request)

    router = FakeRouter(answer)
    view = claim_check.preview(store, router, ROUTE, region_id)
    assert view["calls"] == 2
    job = claim_check.start(store, router, ROUTE, {"region_id": region_id, "consent": _consent(view)})
    assert asking.wait(10)
    assert claim_check.cancel(store, job["id"])["state"] == "running"  # the call in flight finishes
    gate.set()
    seen = _wait(store, job["id"])
    assert (seen["state"], seen["error"], seen["done"], seen["total"]) == ("cancelled", None, 1, 2)
    assert len(router.requests) == 1
    kept = claim_check.last(store, region_id)
    assert kept == seen["check"] and kept["cancelled"] is True
    assert (kept["calls"], kept["planned_calls"], kept["asked"], kept["labelled"]) == (1, 2, 1, 1)
    assert claim_check.preview(store, router, ROUTE, region_id)["evidence"] == 1  # not asked: still to check
    assert claim_check.cancel(store, job["id"])["state"] == "cancelled"  # a finished job stays as it was
    assert claim_check.cancel(store, "nope") is None
    assert claim_check.cancel(ClaimStore.for_library(_region_with_claim(tmp_path / "b")[0]), job["id"]) is None


def test_a_cancel_before_the_first_batch_appends_no_row_and_keeps_the_last_check(tmp_path):
    _library, store, region_id = _region_with_claim(tmp_path)
    router = FakeRouter(_labels("ENTAILED"))
    view = claim_check.preview(store, router, ROUTE, region_id)
    first = claim_check.run(store, router, ROUTE, {"region_id": region_id, "consent": _consent(view)})
    before = claim_check.last(store, region_id)
    assert before and first["ok"]
    row = claim_check._execute(store, router, ROUTE, region_id, view, [{"id": "x", "text": "t", "quote": "q"}],
                               "support", stop=lambda: True)
    assert (row["cancelled"], row["calls"]) == (True, 0)
    assert claim_check.last(store, region_id) == before


def test_a_failed_job_says_so_and_keeps_its_record(tmp_path):
    _library, store, region_id = _region_with_claim(tmp_path)
    router = Down("")
    body = {"region_id": region_id, "consent": _consent(claim_check.preview(store, router, ROUTE, region_id))}
    seen = _wait(store, claim_check.start(store, router, ROUTE, body)["id"])
    assert (seen["state"], seen["error"]) == ("failed", "model_failed")
    assert seen["check"]["error"] and seen["check"]["asked"] == 0
    assert store.list(region_id=region_id)[0].quote_only_count == 1


def test_http_check_job_routes(tmp_path, monkeypatch):
    library, _store, region_id = _region_with_claim(tmp_path)
    router = FakeRouter(_labels("CONTRADICTED"))
    reorg = SimpleNamespace(router=None, route=lambda: ROUTE)
    core = SimpleNamespace(library=library, router=router, library_reorg=reorg, workspace_id=library.workspace_id)
    httpd, base = _serve(monkeypatch, core)
    try:
        status, body = _get(f"{base}/v1/claims/support-check?region_id={region_id}")
        assert status == 200 and body["last"] is None and body["job"] is None
        consent = _consent(body["preview"])
        status, body = _post(f"{base}/v1/claims/support-check/jobs", {"region_id": region_id})
        assert (status, body["error"]) == (400, "consent_required")
        assert _post(f"{base}/v1/claims/support-check/jobs", {"region_id": region_id, "consent": consent},
                     origin="http://evil.example")[0] == 403
        status, body = _post(f"{base}/v1/claims/support-check/jobs", {"region_id": region_id, "consent": consent})
        assert status == 202 and body["job"]["total"] == 1
        job_id = body["job"]["id"]
        for _ in range(200):
            status, body = _get(f"{base}/v1/claims/support-check/jobs/{job_id}")
            if body["job"]["state"] != "running":
                break
            time.sleep(0.05)
        assert status == 200 and (body["job"]["state"], body["job"]["done"]) == ("done", 1)
        assert body["job"]["check"]["results"][0]["outcome"] == "opposite"
        assert _get(f"{base}/v1/claims/contradiction-check/jobs/{job_id}")[0] == 404  # another kind
        assert _get(f"{base}/v1/claims/support-check/jobs/nope")[0] == 404
        assert _post(f"{base}/v1/claims/support-check/jobs/nope/cancel", {})[0] == 404
        assert _post(f"{base}/v1/claims/contradiction-check/jobs/{job_id}/cancel", {})[0] == 404  # another kind
        status, body = _post(f"{base}/v1/claims/support-check/jobs/{job_id}/cancel", {})
        assert status == 200 and body["job"]["state"] == "done"  # already finished: left as it is
        status, body = _get(f"{base}/v1/claims/support-check?region_id={region_id}")
        assert body["last"]["results"][0]["outcome"] == "opposite"
        assert body["preview"]["error"] == "nothing_to_check"
    finally:
        httpd.shutdown()

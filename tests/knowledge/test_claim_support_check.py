"""The region page's semantic support check: the Owner starts it, a preview sends nothing, labels land via set_support.

Fake router only; every file lives under tmp_path.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from sai.knowledge import claim_check
from sai.knowledge.claims import ClaimError, ClaimStore
from sai.runtime import essence
from tests.knowledge.test_claim_store_library import _get, _post, _reply, _serve, regions
from tests.knowledge.test_library_reorg import FILES, FakeRouter, _core, _setup

ROUTE = ("fakeprov", None)


def _labels(label: str):
    def answer(request) -> str:
        ids = [line for line in request.prompt.splitlines()[1:] if line and not line.startswith(" ")]
        return json.dumps({"labels": [{"id": i, "label": label} for i in ids]})
    return answer


def _region_with_claim(tmp_path):
    library, _s, ids, _v = _setup(tmp_path, FILES)
    a = ids["note.html"]
    (rid,) = regions(library, "護理")
    library.move_to_region(a, rid)
    essence.respond(_core(library, FakeRouter(_reply("評估血壓很重要", a, "血壓 高血壓 護理 評估"))),
                    {"region_id": rid, "language": "zh-TW"})
    store = ClaimStore.for_library(library)
    claim = store.list(scope="library")[0]
    assert claim.region_ids == [rid]
    return library, store, rid


def _consent(view: dict) -> dict:
    return {k: view[k] for k in ("purpose", "provider", "models", "scope")}


def test_preview_sends_nothing_and_names_what_a_check_would_send(tmp_path):
    _library, store, region_id = _region_with_claim(tmp_path)
    router = FakeRouter(_labels("ENTAILED"))
    view = claim_check.preview(store, router, ROUTE, region_id)
    assert router.requests == []
    assert view["ok"] and view["provider"] == "fakeprov" and view["evidence"] == 1 and view["calls"] == 1
    assert view["tokens_est"] > 0 and view["price"] is None
    assert claim_check.preview(store, router, (None, None), region_id)["error"] == "no_model"
    assert claim_check.preview(store, router, ROUTE, "tpc_none")["error"] == "nothing_to_check"


def test_without_consent_nothing_is_sent(tmp_path):
    _library, store, region_id = _region_with_claim(tmp_path)
    router = FakeRouter(_labels("ENTAILED"))
    view = claim_check.preview(store, router, ROUTE, region_id)
    for body in ({"region_id": region_id}, {"region_id": region_id, "consent": True},
                 {"region_id": region_id, "consent": {**_consent(view), "purpose": "essence"}}):
        with pytest.raises(ClaimError) as err:
            claim_check.run(store, router, ROUTE, body)
        assert err.value.code == "consent_required"
    with pytest.raises(ClaimError) as err:
        claim_check.run(store, router, ROUTE, {"region_id": region_id, "consent": {**_consent(view), "scope": "x"}})
    assert (err.value.code, err.value.extra["reason"]) == ("consent_mismatch", "scope_changed")
    with pytest.raises(ClaimError) as err:
        claim_check.run(store, router, (None, None), {"region_id": region_id, "consent": _consent(view)})
    assert err.value.code == "no_model"
    assert router.requests == []
    assert store.list(region_id=region_id)[0].quote_only_count == 1


def test_a_consented_check_writes_the_model_labels(tmp_path):
    _library, store, region_id = _region_with_claim(tmp_path)
    router = FakeRouter(_labels("ENTAILED"))
    view = claim_check.preview(store, router, ROUTE, region_id)
    out = claim_check.run(store, router, ROUTE, {"region_id": region_id, "consent": _consent(view)})
    assert len(router.requests) == 1
    assert (out["asked"], out["labelled"], out["model"]) == (1, 1, "mock-model")
    claim = out["claims"][0]
    assert (claim["support_count"], claim["quote_only_count"]) == (1, 0)
    assert claim["support"][0]["model"] == "fakeprov/mock-model"
    assert claim_check.preview(store, router, ROUTE, region_id)["error"] == "nothing_to_check"  # checked once


def test_a_model_failure_writes_nothing(tmp_path):
    _library, store, region_id = _region_with_claim(tmp_path)

    class Down(FakeRouter):
        def generate_request(self, request, task_type=None, **kw):
            self.requests.append(request)
            return SimpleNamespace(status="error", text="", error="boom", error_code="PROVIDER_ERROR",
                                   model="m", provider="fakeprov")

    router = Down("")
    view = claim_check.preview(store, router, ROUTE, region_id)
    with pytest.raises(ClaimError) as err:
        claim_check.run(store, router, ROUTE, {"region_id": region_id, "consent": _consent(view)})
    assert (err.value.code, err.value.status) == ("model_failed", 502)
    assert store.list(region_id=region_id)[0].quote_only_count == 1


@pytest.mark.parametrize("models, saved", [(["m1"], "fakeprov/m1"), ([], None)])
def test_a_label_never_saves_with_an_empty_model_name(tmp_path, monkeypatch, models, saved):
    _library, store, region_id = _region_with_claim(tmp_path)
    router = FakeRouter(_labels("ENTAILED"))
    real_plan, real_check = claim_check._plan, claim_check.support.model_check
    monkeypatch.setattr(claim_check, "_plan", lambda *a: ({**real_plan(*a)[0], "models": models}, real_plan(*a)[1]))
    monkeypatch.setattr(claim_check.support, "model_check",
                        lambda *a, **kw: (lambda r: (r[0], {**r[1], "answered_model": None}))(real_check(*a, **kw)))
    body = {"region_id": region_id, "consent": _consent({**real_plan(store, router, ROUTE, region_id)[0], "models": models})}
    if saved:
        out = claim_check.run(store, router, ROUTE, body)
        assert out["claims"][0]["support"][0]["model"] == saved
    else:
        with pytest.raises(ClaimError) as err:
            claim_check.run(store, router, ROUTE, body)
        assert (err.value.code, err.value.status) == ("model_failed", 502)
        assert err.value.extra["reason"] == "no_model_name"
        assert store.list(region_id=region_id)[0].quote_only_count == 1


def test_http_support_check_routes(tmp_path, monkeypatch):
    library, store, region_id = _region_with_claim(tmp_path)
    router = FakeRouter(_labels("ENTAILED"))
    reorg = SimpleNamespace(router=None, route=lambda: ROUTE)
    core = SimpleNamespace(library=library, router=router, library_reorg=reorg, workspace_id=library.workspace_id)
    httpd, base = _serve(monkeypatch, core)
    try:
        status, body = _get(f"{base}/v1/claims/support-check?region_id={region_id}")
        assert status == 200 and body["preview"]["evidence"] == 1
        assert _get(f"{base}/v1/claims/support-check")[1]["error"] == "scope_required"
        assert _get(f"{base}/v1/claims?region_id={region_id}")[0] == 200
        assert router.requests == []  # reading the page and the preview never calls a model
        consent = _consent(body["preview"])
        assert _post(f"{base}/v1/claims/support-check", {"region_id": region_id, "consent": consent},
                     origin="http://evil.example")[0] == 403
        status, body = _post(f"{base}/v1/claims/support-check", {"region_id": region_id})
        assert (status, body["error"]) == (400, "consent_required")
        assert router.requests == []
        status, body = _post(f"{base}/v1/claims/support-check", {"region_id": region_id, "consent": consent, "x": 1})
        assert (status, body["error"]) == (400, "field_not_allowed")
        assert router.requests == []
        status, body = _post(f"{base}/v1/claims/support-check", {"region_id": region_id, "consent": consent})
        assert status == 200 and body["labelled"] == 1 and body["claims"][0]["support_count"] == 1
    finally:
        httpd.shutdown()

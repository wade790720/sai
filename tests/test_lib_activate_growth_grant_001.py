"""LIB-ACTIVATE-GROWTH-GRANT-001 (ADR-087): growth on source activation is a library call.

Without an Owner grant, growth is skipped (grant_missing) and nothing is sent: never normal
KNOWLEDGE_EXTRACTION routing, never mock. With a grant, growth walks only that grant's provider
chain. The grant purpose for this is `library_activate_growth`, built from staging run ids and
content hashes (the source is not on a shelf yet), never from the reorg preview.

Mock providers only. No network, no keys, no paid calls.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge.library_reorg import ReorgError
from sai.models.schema import ModelResponse, ProviderErrorCode
from tests.knowledge.test_intake_collection import http, page, post, put
from tests.knowledge.test_lib_grant_chain_001 import CHAIN, _consent, _others_untouched, _router, _setup
from tests.test_growth_provider_bind_001 import ChainSpy, assert_only_alpha
from tests.test_living_003 import concept, proposal, service

PAYLOAD = proposal(concepts=[concept("Alpha Idea")])
TEXT = "Alpha Idea is a reusable principle."
TIMEOUT = ProviderErrorCode.TIMEOUT.value

# -- growth service ------------------------------------------------------------------------


@pytest.mark.parametrize("grant", [
    None,
    {},
    {"provider": "alpha"},  # no chain
    {"provider": "alpha", "chain": []},
    {"chain": ["a1"]},  # no provider
], ids=["none", "empty", "no_chain", "empty_chain", "no_provider"])
def test_activated_growth_without_grant_skips_and_calls_nothing(tmp_path: Path, grant: Any) -> None:
    svc = service(tmp_path, PAYLOAD)
    spy = ChainSpy()
    svc.router = spy

    outcome = svc.from_activated_source(run_id="ing_run_1", text=TEXT, source_ref="web:example", title="t",
                                        grant=grant)

    assert outcome.ran is False and outcome.no_change_reason == "grant_missing"
    assert outcome.ok is True
    assert spy.calls == []  # not even the old KNOWLEDGE_EXTRACTION route
    assert svc.list_candidates() == []


def test_activated_growth_without_grant_never_reaches_a_router_with_a_normal_route(tmp_path: Path) -> None:
    svc = service(tmp_path, PAYLOAD)  # FakeRouter: would answer anything it is asked

    outcome = svc.from_activated_source(run_id="ing_run_1", text=TEXT, source_ref="web:example")

    assert outcome.no_change_reason == "grant_missing"
    assert svc.router.requests == []


class TimeoutSpy(ChainSpy):
    """alpha's first model times out."""

    def generate_request(self, request: Any, **kw: Any) -> ModelResponse:
        if kw.get("provider") == "alpha" and (kw.get("model") or "a1") == "a1":
            self.calls.append({"provider": "alpha", "model": kw.get("model"),
                               "allow_fallback": kw.get("allow_fallback"), "only_providers": kw.get("only_providers")})
            return ModelResponse(text="", provider="alpha", model="a1", status="error", error="timed out",
                                 error_code=TIMEOUT)
        return super().generate_request(request, **kw)


def test_activated_growth_with_grant_walks_only_that_chain(tmp_path: Path) -> None:
    svc = service(tmp_path, PAYLOAD)
    spy = ChainSpy(alpha_fails=("a1",))
    svc.router = spy

    outcome = svc.from_activated_source(run_id="ing_run_1", text=TEXT, source_ref="web:example",
                                        grant={"provider": "alpha", "chain": ["a1", "a2"]})

    assert outcome.ok and outcome.ran and outcome.provider == "alpha" and outcome.model == "a2"
    assert [c["model"] for c in spy.calls] == ["a1", "a2"]
    assert_only_alpha(spy)  # beta (the normal route) is never touched


def test_a_timeout_stops_the_walk_and_does_not_call_the_next_model(tmp_path: Path) -> None:
    svc = service(tmp_path, PAYLOAD)
    spy = TimeoutSpy()
    svc.router = spy

    outcome = svc.from_activated_source(run_id="ing_run_1", text=TEXT, source_ref="web:example",
                                        grant={"provider": "alpha", "chain": ["a1", "a2"]})

    assert outcome.ok is False and outcome.ran is False
    assert [c["model"] for c in spy.calls] == ["a1"]  # a2 never called
    assert_only_alpha(spy)


# -- the grant purpose ----------------------------------------------------------------------


def _staged(reorg: Any) -> list[str]:
    root = reorg.library.staging_root
    return sorted(p.name for p in root.iterdir() if p.is_dir())


def _activate_consent(view: dict[str, Any], sources: list[dict[str, Any]], **over: Any) -> dict[str, Any]:
    return {"purpose": view["purpose"], "provider": view["provider"], "scope": view["scope"],
            "chain": view["chain"], "sources": sources, **over}


def test_activate_growth_grant_from_staging_scope(tmp_path: Path) -> None:
    from sai.knowledge import activate_growth as ag

    r = _router()
    jobs, reorg = _setup(tmp_path, r)
    run_ids = _staged(reorg)
    assert len(run_ids) == 2
    sources = ag.staged_sources(run_ids, staging_root=reorg.library.staging_root)
    assert [s["id"] for s in sources] == run_ids and all(s["content_hash"] for s in sources)

    view = ag.preview(router=r, sources=sources)
    assert view["purpose"] == "library_activate_growth" == ag.PURPOSE
    assert view["provider"] == "qwen" and view["chain"] == CHAIN
    assert view["run_ids"] == run_ids and view["count"] == 2 and view["scope"] == ag.scope(sources)
    assert r.providers["qwen"].calls == []  # a preview sends nothing

    grant = jobs.grant(consent=_activate_consent(view, sources))
    assert grant["purpose"] == "library_activate_growth"
    assert grant["provider"] == "qwen" and grant["chain"] == CHAIN and grant["scope"] == view["scope"]
    assert grant["sources"] == sources
    assert grant["max_calls"] >= len(run_ids)  # one growth pass per activated source
    assert r.providers["qwen"].calls == []

    # The same call that finds the grant again, per run.
    found, reason = jobs.activate_growth_grant(grant["id"], run_ids[0])
    assert reason is None and found["id"] == grant["id"]


def test_the_scope_hash_follows_the_content_hash() -> None:
    from sai.knowledge import activate_growth as ag

    a = [{"id": "r1", "content_hash": "h1"}, {"id": "r2", "content_hash": "h2"}]
    assert ag.scope(a) == ag.scope(list(reversed(a)))
    assert ag.scope(a) != ag.scope([{"id": "r1", "content_hash": "h1"}, {"id": "r2", "content_hash": "CHANGED"}])
    assert len(ag.scope(a)) == 16


def test_a_forged_activate_consent_is_refused(tmp_path: Path) -> None:
    from sai.knowledge import activate_growth as ag

    r = _router()
    jobs, reorg = _setup(tmp_path, r)
    run_ids = _staged(reorg)
    sources = ag.staged_sources(run_ids, staging_root=reorg.library.staging_root)
    view = ag.preview(router=r, sources=sources)

    forged_hash = [{**sources[0], "content_hash": "0" * 64}, sources[1]]
    for bad in (_activate_consent(view, forged_hash, scope=ag.scope(forged_hash)),  # not what staging holds
                _activate_consent(view, sources, scope="0" * 16),
                _activate_consent(view, sources, provider="openai"),
                _activate_consent(view, sources, chain=["qwen-a"])):
        with pytest.raises(ReorgError) as err:
            jobs.grant(consent=bad)
        assert err.value.code == "consent_mismatch" and err.value.status == 409
    with pytest.raises(ReorgError) as err:
        jobs.grant(consent=_activate_consent(view, []))  # nothing to grow from
    assert err.value.code == "nothing_to_grow"
    assert not jobs.grants_file.exists()
    _others_untouched(r)


def test_grant_rejects_library_reorg_purpose_for_activate_scope(tmp_path: Path) -> None:
    from sai.knowledge import activate_growth as ag

    r = _router()
    jobs, reorg = _setup(tmp_path, r)
    run_ids = _staged(reorg)
    sources = ag.staged_sources(run_ids, staging_root=reorg.library.staging_root)

    # 1. a reorg grant is a reorg grant: it never pays for activate growth.
    reorg_grant = jobs.grant(consent=_consent(reorg, chain=CHAIN))
    assert reorg_grant["purpose"] == "library_reorg"
    found, reason = jobs.activate_growth_grant(reorg_grant["id"], run_ids[0])
    assert found is None and reason == "grant_wrong_purpose"

    # 2. an activate-purpose consent whose scope is the reorg scope is refused.
    view = ag.preview(router=r, sources=sources)
    with pytest.raises(ReorgError) as err:
        jobs.grant(consent=_activate_consent(view, sources, scope=reorg.preview()["scope"]))
    assert err.value.code == "consent_mismatch"

    # 3. an activate grant cannot start a reorganize job, and cannot be attached to one.
    grant = jobs.grant(consent=_activate_consent(view, sources))
    with pytest.raises(ReorgError) as err:
        jobs.create(grant["id"])
    assert err.value.code == "grant_wrong_purpose"
    other = jobs.create(reorg_grant["id"])
    with pytest.raises(ReorgError) as err:
        jobs.retry(other["id"], grant_id=grant["id"])
    assert err.value.status == 409
    # 4. any other purpose is not a consent at all.
    with pytest.raises(ReorgError) as err:
        jobs.grant(consent=_activate_consent(view, sources, purpose="library_anything"))
    assert err.value.code == "consent_required"


def test_activate_growth_grant_problems_are_named(tmp_path: Path) -> None:
    from sai.knowledge import activate_growth as ag

    r = _router()
    jobs, reorg = _setup(tmp_path, r)
    run_ids = _staged(reorg)
    sources = ag.staged_sources(run_ids, staging_root=reorg.library.staging_root)
    view = ag.preview(router=r, sources=sources)
    grant = jobs.grant(consent=_activate_consent(view, sources))

    assert jobs.activate_growth_grant("grant_nope", run_ids[0]) == (None, "grant_not_found")
    assert jobs.activate_growth_grant(grant["id"], "ingest-other") == (None, "grant_not_covering_run")
    assert jobs.activate_growth_grant(grant["id"], run_ids[0])[1] is None
    assert jobs.activate_growth_grant(grant["id"], run_ids[1])[1] is None
    jobs.revoke(grant["id"])
    assert jobs.activate_growth_grant(grant["id"], run_ids[0]) == (None, "grant_revoked")


def _grant_setup(tmp_path: Path, **budget: Any):
    from sai.knowledge import activate_growth as ag

    r = _router()
    jobs, reorg = _setup(tmp_path, r)
    run_ids = _staged(reorg)
    sources = ag.staged_sources(run_ids, staging_root=reorg.library.staging_root)
    view = ag.preview(router=r, sources=sources)
    grant = jobs.grant(consent=_activate_consent(view, sources), **budget)
    return jobs, reorg, run_ids, sources, view, grant


def test_preview_carries_the_token_cap_and_one_call_per_source(tmp_path: Path) -> None:
    from sai.knowledge import activate_growth as ag

    *_, sources, view, _grant = _grant_setup(tmp_path)
    assert len(sources) == 2
    assert view["max_tokens"] == 2 * ag.TOKENS_PER_SOURCE == 60_000 and view["calls_per_source"] == 1
    assert view["tokens_per_source"] == 30_000
    assert view["money"] == "free_quota" and view["max_cost_usd"] is None and view["price_per_mtok_usd"] is None
    assert view["max_calls"] == view["count"] == 2

    one = ag.preview(router=_router(), sources=sources[:1])
    assert one["max_tokens"] == 30_000 and one["count"] == 1


def test_grant_defaults_the_token_cap_and_stores_budgets(tmp_path: Path) -> None:
    from sai.knowledge import activate_growth as ag

    jobs, _reorg, _ids, sources, view, grant = _grant_setup(tmp_path)
    assert grant["max_tokens"] == 60_000  # 2 sources x 30000
    assert grant["max_cost_usd"] is None and grant["price_per_mtok_usd"] is None

    one = ag.preview(router=_router(), sources=sources[:1])
    single = jobs.grant(consent=_activate_consent(one, sources[:1]))
    assert single["max_tokens"] == 30_000

    lowered = jobs.grant(consent=_activate_consent(view, sources), max_tokens=20_000)
    assert lowered["max_tokens"] == 20_000

    *_, grant = _grant_setup(tmp_path / "b", max_tokens=50_000, max_cost_usd=0.5, price_per_mtok_usd=2.0, max_calls=1)
    assert grant["max_tokens"] == 50_000 and grant["max_cost_usd"] == 0.5 and grant["price_per_mtok_usd"] == 2.0
    assert grant["max_calls"] == 1


def test_a_money_cap_without_a_price_is_refused(tmp_path: Path) -> None:
    jobs, _reorg, _ids, sources, view, _g = _grant_setup(tmp_path)
    with pytest.raises(ReorgError) as err:
        jobs.grant(consent=_activate_consent(view, sources), max_cost_usd=1.0)
    assert err.value.code == "price_required"


@pytest.mark.parametrize("budget", [
    {"max_tokens": 0}, {"max_tokens": -5}, {"max_tokens": float("nan")}, {"max_tokens": True},
    {"max_cost_usd": -1.0, "price_per_mtok_usd": 1.0}, {"price_per_mtok_usd": 0}, {"max_calls": 0},
    {"ttl_hours": float("inf")},
])
def test_invalid_budgets_are_budget_invalid(tmp_path: Path, budget: dict[str, Any]) -> None:
    jobs, _reorg, _ids, sources, view, _g = _grant_setup(tmp_path)
    with pytest.raises(ReorgError) as err:
        jobs.grant(consent=_activate_consent(view, sources), **budget)
    assert err.value.code == "budget_invalid"


def test_a_charge_over_the_token_cap_is_refused_and_not_counted(tmp_path: Path) -> None:
    jobs, _reorg, run_ids, _s, _v, _g = _grant_setup(tmp_path)
    # One growth call is bounded by its text + the prompt and answer allowance: far above 100.
    small = jobs.grant(consent=_activate_consent(_v, _s), max_tokens=100)
    found, reason = jobs.activate_growth_grant(small["id"], run_ids[0], charge=True)
    assert found is None and reason == "token_budget"
    row = jobs.get_grant(small["id"])
    assert row["used_calls"] == 0 and row["used_runs"] == [] and row["used_tokens_est"] == 0


def test_a_charge_over_the_money_cap_is_refused_and_not_counted(tmp_path: Path) -> None:
    jobs, _reorg, run_ids, sources, view, _g = _grant_setup(tmp_path)
    grant = jobs.grant(consent=_activate_consent(view, sources), max_cost_usd=0.0001, price_per_mtok_usd=10.0)
    found, reason = jobs.activate_growth_grant(grant["id"], run_ids[0], charge=True)
    assert found is None and reason == "cost_budget"
    row = jobs.get_grant(grant["id"])
    assert row["used_calls"] == 0 and row["used_runs"] == [] and row["used_tokens_est"] == 0


def test_a_charge_adds_the_estimate_once_and_the_cap_is_for_the_whole_grant(tmp_path: Path) -> None:
    from sai.knowledge import activate_growth as ag

    jobs, reorg, run_ids, sources, view, _g = _grant_setup(tmp_path)
    one = ag.estimate_run_tokens(run_ids[0], staging_root=reorg.library.staging_root)
    two = ag.estimate_run_tokens(run_ids[1], staging_root=reorg.library.staging_root)
    # Room for the first run and not the second.
    grant = jobs.grant(consent=_activate_consent(view, sources), max_tokens=one + two - 1)

    first, reason = jobs.activate_growth_grant(grant["id"], run_ids[0], charge=True)
    assert reason is None and first["used_calls"] == 1 and first["used_tokens_est"] == one
    again, reason = jobs.activate_growth_grant(grant["id"], run_ids[0], charge=True)  # same run: paid once
    assert reason is None and again["used_calls"] == 1 and again["used_tokens_est"] == one

    second, reason = jobs.activate_growth_grant(grant["id"], run_ids[1], charge=True)
    assert second is None and reason == "token_budget"
    row = jobs.get_grant(grant["id"])
    assert row["used_calls"] == 1 and row["used_runs"] == [run_ids[0]] and row["used_tokens_est"] == one


def test_an_unreadable_text_charges_a_slice_of_the_token_cap(tmp_path: Path) -> None:
    from sai.knowledge import activate_growth as ag

    jobs, reorg, run_ids, sources, view, _g = _grant_setup(tmp_path)
    grant = jobs.grant(consent=_activate_consent(view, sources), max_tokens=60_000)
    (reorg.library.staging_root / run_ids[0] / "normalized.txt").unlink()
    assert ag.estimate_run_tokens(run_ids[0], staging_root=reorg.library.staging_root, fallback=30_000) == 30_000
    found, reason = jobs.activate_growth_grant(grant["id"], run_ids[0], charge=True)
    assert reason is None and found["used_tokens_est"] == 30_000  # 60_000 // 2 calls


# -- HTTP ------------------------------------------------------------------------------------


@pytest.fixture()
def server(tmp_path: Path):
    from tests.test_audit_corr_001 import _serve

    httpd, core, base = _serve(tmp_path)
    router = _router()
    router.providers["qwen"].reply = json.dumps(PAYLOAD)
    core.router = core.growth.router = core.library_reorg.router = router
    core.growth.enabled = True
    yield core, base, router
    httpd.shutdown()


def stage(base: str, files: dict[str, str]) -> tuple[str, dict[str, str]]:
    """A collection with these pages, inventoried and confirmed. Returns (id, folder -> run_id)."""
    status, body = post(base, "/v1/collections", {"name": "drop"})
    cid = body["collection"]["id"]
    assert status == 201
    for path, title in files.items():
        assert put(base, cid, path, page(title, f"{title} 是一個可重複使用的原則"))[0] == 201
    status, body = post(base, f"/v1/collections/{cid}/inventory", {})
    assert status == 200
    assert post(base, f"/v1/collections/{cid}/confirm", {"routes": {}})[0] == 200
    items = http("GET", f"{base}/v1/collections/{cid}")[1]["collection"]["items"]
    return cid, {i["folder"]: i["run_id"] for i in items if i.get("run_id")}


def preview_and_grant(base: str, run_ids: list[str]) -> dict[str, Any]:
    status, view = post(base, "/v1/library/activate-growth/preview", {"run_ids": run_ids})
    assert status == 200 and view["purpose"] == "library_activate_growth" and view["count"] == len(run_ids)
    consent = {k: view[k] for k in ("purpose", "provider", "scope", "chain", "sources")}
    status, body = post(base, "/v1/library/grants", {"consent": consent})
    assert status == 201, body
    return body["grant"]


def test_http_collection_activate_without_grant_skips_growth_but_activates(server) -> None:
    core, base, router = server
    cid, runs = stage(base, {"A/a.html": "甲", "B/b.html": "乙"})

    status, body = post(base, f"/v1/collections/{cid}/activate", {"folder": "A"})

    assert status == 200 and body["activated"] == [runs["A"]]  # activation itself succeeds
    assert [(g["ran"], g["no_change_reason"]) for g in body["growth"]] == [(False, "grant_missing")]
    assert router.providers["qwen"].calls == [] and router.providers["mock"].calls == []


def test_http_collection_activate_with_grant_uses_the_grant_provider(server) -> None:
    core, base, router = server
    cid, runs = stage(base, {"A/a.html": "甲", "B/b.html": "乙"})
    grant = preview_and_grant(base, [runs["B"]])
    assert grant["provider"] == "qwen" and grant["chain"] == CHAIN

    status, body = post(base, f"/v1/collections/{cid}/activate", {"folder": "B", "grant_id": grant["id"]})

    assert status == 200 and body["activated"] == [runs["B"]]
    assert [(g["run_id"], g["ran"]) for g in body["growth"]] == [(runs["B"], True)]
    assert router.providers["qwen"].calls == ["qwen-a"]
    _others_untouched(router)
    # The grant covers B only: A, activated with the same grant, skips with a reason.
    status, body = post(base, f"/v1/collections/{cid}/activate", {"grant_id": grant["id"]})
    assert status == 200 and body["activated"] == [runs["A"]]
    assert [(g["ran"], g["no_change_reason"]) for g in body["growth"]] == [(False, "grant_not_covering_run")]
    assert router.providers["qwen"].calls == ["qwen-a"]


def test_http_single_run_activate_without_and_with_grant(server) -> None:
    core, base, router = server
    _cid, runs = stage(base, {"A/a.html": "甲", "B/b.html": "乙"})

    status, body = post(base, f"/v1/knowledge/{runs['A']}/activate", {})
    assert status == 200 and body["growth"]["no_change_reason"] == "grant_missing"
    assert router.providers["qwen"].calls == []

    grant = preview_and_grant(base, [runs["B"]])
    status, body = post(base, f"/v1/knowledge/{runs['B']}/activate", {"grant_id": grant["id"]})
    assert status == 200 and body["growth"]["ran"] is True
    assert router.providers["qwen"].calls == ["qwen-a"]
    _others_untouched(router)


def test_http_a_stale_grant_id_skips_growth_and_still_activates(server) -> None:
    core, base, router = server
    _cid, runs = stage(base, {"A/a.html": "甲", "B/b.html": "乙"})

    status, body = post(base, f"/v1/knowledge/{runs['A']}/activate", {"grant_id": "grant_nope"})

    assert status == 200 and body["bundle_id"]
    assert body["growth"]["ran"] is False and body["growth"]["no_change_reason"] == "grant_not_found"
    assert router.providers["qwen"].calls == []


def test_http_grant_over_the_token_cap_skips_growth_and_still_activates(server) -> None:
    core, base, router = server
    _cid, runs = stage(base, {"A/a.html": "甲", "B/b.html": "乙"})
    status, view = post(base, "/v1/library/activate-growth/preview", {"run_ids": [runs["A"]]})
    assert status == 200 and view["max_tokens"] == 30_000
    consent = {k: view[k] for k in ("purpose", "provider", "scope", "chain", "sources")}
    status, body = post(base, "/v1/library/grants", {"consent": consent, "max_tokens": 100, "max_calls": 1})
    assert status == 201 and body["grant"]["max_tokens"] == 100
    status, body = post(base, "/v1/library/grants", {"consent": consent, "max_cost_usd": 1})
    assert status == 400 and body["error"] == "price_required"

    status, body = post(base, f"/v1/knowledge/{runs['A']}/activate", {"grant_id": _first_grant(core)})
    assert status == 200 and body["bundle_id"]
    assert body["growth"]["ran"] is False and body["growth"]["no_change_reason"] == "token_budget"
    assert router.providers["qwen"].calls == []


def _first_grant(core: Any) -> str:
    return next(iter(core.library_jobs._latest(core.library_jobs.grants_file)))


def test_http_later_consent_reactivates_an_active_source_and_grows_once(server) -> None:
    """Owner follow-up: a source activated without consent grows later from the library source page."""
    core, base, router = server
    _cid, runs = stage(base, {"A/a.html": "甲", "B/b.html": "乙"})

    status, body = post(base, f"/v1/knowledge/{runs['A']}/activate", {})  # no consent: activates, grows nothing
    assert status == 200 and body["growth"]["no_change_reason"] == "grant_missing"
    assert router.providers["qwen"].calls == []

    grant = preview_and_grant(base, [runs["A"]])
    status, body = post(base, f"/v1/knowledge/{runs['A']}/activate", {"grant_id": grant["id"]})  # later consent
    assert status == 200 and body["growth"]["ran"] is True
    assert router.providers["qwen"].calls == ["qwen-a"]

    status, body = post(base, f"/v1/knowledge/{runs['A']}/activate", {"grant_id": grant["id"]})  # again: no second call
    assert status == 200 and body["growth"]["already_grown"] is True
    assert router.providers["qwen"].calls == ["qwen-a"]
    _others_untouched(router)

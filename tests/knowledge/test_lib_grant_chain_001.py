"""LIB-GRANT-CHAIN-001 (ADR-087): a library request walks one provider's model chain.

Synthetic providers on a real ModelRouter. No network, no keys, no paid calls.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from sai.cognition.candidates import KnowledgeCandidateStore
from sai.cognition.capabilities import CognitivePlane
from sai.cognition.growth import GrowthEventStore
from sai.cognition.growth_engine import GrowthInput, GrowthOrigin, KnowledgeGrowthEngine
from sai.cognition.universe import UniverseRef
from sai.knowledge.ingestion.collection import CollectionService
from sai.knowledge.library import Library
from sai.knowledge.library_jobs import FAILED, SUCCEEDED, WAITING_APPROVAL, LibraryJobs
from sai.knowledge.library_reorg import LibraryReorg
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime import essence

WS = "workspace.local-default"
CHAIN = ["qwen-a", "qwen-b", "qwen-c"]


class Fake:
    """One provider. `script` maps a model to the error code it answers with; others answer `reply`."""

    def __init__(self, name: str, model: str, script: Optional[dict[str, str]] = None) -> None:
        self.name, self.model, self.script = name, model, dict(script or {})
        self.reply = "{}"
        self.calls: list[str] = []
        self.on_call = None

    def available(self) -> bool:
        return True

    def configured(self) -> bool:
        return True

    def generate_request(self, req: ModelRequest, model: Optional[str] = None) -> ModelResponse:
        m = model or self.model
        self.calls.append(m)
        if self.on_call:
            self.on_call(m)
        code = self.script.get(m)
        if code is None:
            return ModelResponse(text=self.reply, provider=self.name, model=m, status="ok", latency_ms=1.0,
                                 usage={"total_tokens": 10})
        return ModelResponse(text="", provider=self.name, model=m, status="error", error=f"{code} from {m}",
                             error_code=code, latency_ms=1.0)

    def generate(self, prompt: str, **kw: Any) -> ModelResponse:
        return self.generate_request(ModelRequest(prompt=prompt), **kw)


def _router(script: Optional[dict[str, str]] = None) -> ModelRouter:
    cfg = {
        "providers": {"mock": {"enabled": True}, "qwen": {"model": "qwen-a", "model_chain": {"GENERAL": CHAIN}}},
        "routing_rules": {"default": ["qwen", "local_openai_compatible", "mock"]},
        "privacy_preference": {"balanced": {"allow": ["mock", "qwen", "local_openai_compatible"]}},
    }
    r = ModelRouter(config=cfg)
    r.providers = {
        "mock": Fake("mock", "mock-v0"),
        "qwen": Fake("qwen", "qwen-a", script),
        "local_openai_compatible": Fake("local_openai_compatible", "other-1"),
    }
    r.model_sources = {"qwen": {"env_var": "QWEN_MODEL", "env_model": None, "config_model": "qwen-a"}}
    r.apply_settings()
    return r


def _others_untouched(r: ModelRouter) -> None:
    assert r.providers["local_openai_compatible"].calls == []  # never another provider
    assert r.providers["mock"].calls == []  # never mock


def _html(title: str, body: str) -> bytes:
    return f"<html><head><title>{title}</title></head><body><h1>{title}</h1><p>{body}</p></body></html>".encode()


def _setup(tmp_path, r: ModelRouter):
    staging = tmp_path / "staging"
    library = Library(WS, root=tmp_path / "knowledge", staging_root=staging)
    service = CollectionService(root=tmp_path / "col", staging_root=staging)
    service.library = library
    cid = service.create(WS, "c")["id"]
    for path, data in {"d/a.html": _html("a", "血壓"), "d/b.html": _html("b", "胰島素")}.items():
        service.add_file(cid, WS, path, lambda sink, d=data: (sink(d), len(d))[1])
    ids = [f"source.ingest.{i['run_id']}" for i in service.inventory(cid, WS)["items"] if i["status"] == "STAGED"]
    reorg = LibraryReorg(library, router=r)
    r.providers["qwen"].reply = json.dumps({"proposals": [
        {"source_id": sid, "new_region": "醫學", "title": f"T{i}"} for i, sid in enumerate(ids)]},
        ensure_ascii=False)
    return LibraryJobs(reorg), reorg


def _consent(reorg: LibraryReorg, **extra: Any) -> dict[str, Any]:
    view = reorg.preview()
    return {"purpose": view["purpose"], "provider": view["provider"], "scope": view["scope"], **extra}


# -- the consent ----------------------------------------------------------------------


def test_the_preview_names_the_provider_and_lists_its_chain(tmp_path):
    jobs, reorg = _setup(tmp_path, _router())
    view = reorg.preview()
    assert view["provider"] == "qwen" and view["chain"] == CHAIN
    grant = jobs.grant(consent=_consent(reorg, chain=view["chain"]))
    assert grant["chain"] == CHAIN and grant["model"] is None
    other = _consent(reorg, chain=["qwen-a"])
    assert reorg.reorganize(consent=other)["error"] == "consent_mismatch"


# -- moving along the chain -----------------------------------------------------------


def test_quota_moves_to_the_next_model_of_the_same_provider(tmp_path):
    r = _router({"qwen-a": "QUOTA_EXHAUSTED"})
    _jobs, reorg = _setup(tmp_path, r)
    out = reorg.reorganize(consent=_consent(reorg, chain=CHAIN))
    assert out["ok"] and len(out["proposals"]) == 2
    assert r.providers["qwen"].calls == ["qwen-a", "qwen-b"]
    assert {p["model"] for p in out["proposals"]} == {"qwen-b"}  # the model that answered is recorded
    _others_untouched(r)


def test_a_rate_limited_job_moves_on_records_the_model_and_pays_once(tmp_path):
    r = _router({"qwen-a": "RATE_LIMITED"})
    jobs, reorg = _setup(tmp_path, r)
    grant = jobs.grant(consent=_consent(reorg, chain=CHAIN), max_calls=1)
    done = jobs.process(jobs.create(grant["id"])["id"])
    assert done["state"] == SUCCEEDED
    batch = done["batches"][0]
    assert batch["model"] == "qwen-b"
    assert [a["model"] for a in batch["attempts"]] == ["qwen-a", "qwen-b"]
    paid = jobs.get_grant(grant["id"])
    assert paid["used_calls"] == 1 and paid["used_tokens_est"] == batch["tokens_est"]
    assert {p["model"] for p in reorg.pending()} == {"qwen-b"}
    _others_untouched(r)


def test_a_used_up_chain_fails_with_its_reason_and_never_reaches_another_provider(tmp_path):
    r = _router({m: "QUOTA_EXHAUSTED" for m in CHAIN})
    jobs, reorg = _setup(tmp_path, r)
    grant = jobs.grant(consent=_consent(reorg, chain=CHAIN))
    done = jobs.process(jobs.create(grant["id"])["id"])
    # Every model refused before answering (no free quota): the run stops and says so.
    assert done["state"] == WAITING_APPROVAL and done["reason"] == "no_free_quota"
    assert done["batches"][0]["reason"] == "no_free_quota"
    assert r.providers["qwen"].calls == CHAIN
    _others_untouched(r)
    assert reorg.pending() == []
    # The next preview names the provider that can answer now: a new consent, never a silent switch.
    assert reorg.preview()["provider"] == "local_openai_compatible"


def test_a_used_up_chain_in_a_direct_call_says_so(tmp_path):
    r = _router({m: "QUOTA_EXHAUSTED" for m in CHAIN})
    _jobs, reorg = _setup(tmp_path, r)
    out = reorg.reorganize(consent=_consent(reorg, chain=CHAIN))
    assert out["ok"] is False and out["error"] == "model_chain_used_up" and out["proposals"] == []
    assert r.providers["qwen"].calls == CHAIN
    _others_untouched(r)


def test_another_error_ends_the_walk(tmp_path):
    """A timeout may have been served: the next model is not tried."""
    r = _router({"qwen-a": "TIMEOUT"})
    jobs, reorg = _setup(tmp_path, r)
    grant = jobs.grant(consent=_consent(reorg, chain=CHAIN))
    done = jobs.process(jobs.create(grant["id"])["id"])
    assert done["state"] == FAILED and done["batches"][0]["reason"] == "timed_out"
    assert r.providers["qwen"].calls == ["qwen-a"]
    _others_untouched(r)


# -- budgets across switches ----------------------------------------------------------


def test_the_grant_is_read_again_before_each_next_model(tmp_path):
    r = _router({"qwen-a": "QUOTA_EXHAUSTED"})
    jobs, reorg = _setup(tmp_path, r)
    grant = jobs.grant(consent=_consent(reorg, chain=CHAIN), max_calls=2)
    r.providers["qwen"].on_call = lambda model: jobs.revoke(grant["id"]) if model == "qwen-a" else None
    done = jobs.process(jobs.create(grant["id"])["id"])
    assert done["state"] == WAITING_APPROVAL and done["reason"] == "grant_revoked"
    assert r.providers["qwen"].calls == ["qwen-a"]  # qwen-b never sent
    assert done["batches"][0]["reason"] == "grant_revoked"
    _others_untouched(r)


def test_calls_tokens_and_money_are_counted_once_per_request(tmp_path):
    from sai.knowledge.library_jobs import estimate_tokens

    r = _router({"qwen-a": "QUOTA_EXHAUSTED", "qwen-b": "RATE_LIMITED"})
    jobs, reorg = _setup(tmp_path, r)
    tokens = estimate_tokens(reorg.build_request(reorg.catalogue()))
    # Room for one request: the switch from qwen-a to qwen-b to qwen-c costs nothing more.
    grant = jobs.grant(consent=_consent(reorg, chain=CHAIN), max_calls=2, max_tokens=tokens + 10,
                       max_cost_usd=tokens * 1.5 / 1_000_000, price_per_mtok_usd=1.0)
    first = jobs.process(jobs.create(grant["id"])["id"])
    assert first["state"] == SUCCEEDED and first["batches"][0]["model"] == "qwen-c"
    paid = jobs.get_grant(grant["id"])
    assert (paid["used_calls"], paid["used_tokens_est"]) == (1, tokens)
    second = jobs.process(jobs.create(grant["id"])["id"])
    assert second["state"] == WAITING_APPROVAL and second["reason"].startswith("token_budget")
    assert r.providers["qwen"].calls == CHAIN  # the second job sent nothing
    _others_untouched(r)


# -- grants written before ADR-087 ----------------------------------------------------


def test_a_one_model_grant_keeps_its_one_model(tmp_path):
    """ADR-087: an existing grant that names one model is not widened."""
    r = _router({"qwen-a": "QUOTA_EXHAUSTED"})
    jobs, reorg = _setup(tmp_path, r)
    grant = jobs.grant(consent=_consent(reorg, model=reorg.preview()["model"]))
    assert grant["chain"] == ["qwen-a"] and grant["model"] == "qwen-a"
    legacy = {k: v for k, v in grant.items() if k != "chain"}  # a row written before ADR-087
    jobs._append(jobs.grants_file, legacy)
    done = jobs.process(jobs.create(grant["id"])["id"])
    assert done["state"] == WAITING_APPROVAL and done["reason"] == "no_free_quota"
    assert r.providers["qwen"].calls == ["qwen-a"]
    _others_untouched(r)


# -- growth and essence ---------------------------------------------------------------


def test_chat_turn_growth_keeps_the_old_route_and_fallback(tmp_path):
    """An unbound KnowledgeGrowthEngine.grow (a direct engine call with no provider) keeps the
    old route. Nothing in the product reaches it any more: a chat turn binds to its answering
    provider (GROWTH-PROVIDER-BIND-001), and source activation either binds to the library grant's
    provider or skips with grant_missing (LIB-ACTIVATE-GROWTH-GRANT-001), never this route.

    The KNOWLEDGE_EXTRACTION order is anthropic, openai, kimi, qwen, mock, and a failing
    provider still hands the pass to the next one, exactly as before LIB-GRANT-CHAIN-001.
    """
    cfg = {
        "providers": {"mock": {"enabled": True}, "qwen": {"model": "qwen-a", "model_chain": {"GENERAL": CHAIN}},
                      "groq": {"model": "groq-a"}, "openai": {"model": "oa-a"}},
        "routing_rules": {"knowledge_extraction": ["anthropic", "openai", "kimi", "qwen", "mock"],
                          "default": ["groq", "qwen", "mock"]},
        "privacy_preference": {"balanced": {"allow": ["mock", "qwen", "groq", "openai"]}},
    }
    r = ModelRouter(config=cfg)
    r.providers = {"mock": Fake("mock", "mock-v0"), "groq": Fake("groq", "groq-a"),
                   "openai": Fake("openai", "oa-a", {"oa-a": "QUOTA_EXHAUSTED"}), "qwen": Fake("qwen", "qwen-a")}
    r.model_sources = {}
    r.providers["qwen"].reply = json.dumps({"no_change_reason": "nothing new", "concepts": [], "relations": [],
                                            "evidence": [], "strengthen": [], "challenge": []})
    plane = CognitivePlane(UniverseRef.default(),
                           candidates=KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "c"),
                           growth=GrowthEventStore(persist=True, persist_dir=tmp_path / "g"), run_id="run_test")
    outcome = KnowledgeGrowthEngine(plane, router=r).grow(
        GrowthInput(origin=GrowthOrigin.CONVERSATION, text="a reusable idea", reference="thr_1", run_id="run_1"))
    assert r.providers["openai"].calls == ["oa-a"]  # the first configured route of the old order
    assert outcome.ok and outcome.provider not in ("openai", "mock")  # the old fallback moved to another provider
    # Exactly what the plain router call does, unchanged by ADR-087.
    r.providers["openai"].calls.clear()
    from sai.models.schema import Capability
    plain = r.generate_request(ModelRequest(prompt="x", capability=Capability.KNOWLEDGE_EXTRACTION.value),
                               task_type="knowledge_extraction")
    assert plain.provider == outcome.provider


def test_essence_walks_the_chain_and_never_reaches_mock():
    sources = [{"id": "s1", "title": "a", "text": "血壓的控制方法。"}]
    r = _router({"qwen-a": "RATE_LIMITED"})
    essence.synthesize(r, sources, "血壓")
    assert r.providers["qwen"].calls == ["qwen-a", "qwen-b"]
    _others_untouched(r)
    r = _router({m: "QUOTA_EXHAUSTED" for m in CHAIN})
    assert essence.synthesize(r, sources, "血壓")["error"] == "model_chain_used_up"
    _others_untouched(r)


def test_a_budget_that_is_not_a_finite_positive_number_is_refused(tmp_path):
    """Verifier finding: a NaN cap or a negative price passed every later comparison."""
    import pytest

    from sai.knowledge.library_reorg import ReorgError

    jobs, reorg = _setup(tmp_path, _router())
    consent = _consent(reorg, chain=CHAIN)
    for bad in ({"max_cost_usd": float("nan"), "price_per_mtok_usd": 1.0},
                {"max_cost_usd": 1.0, "price_per_mtok_usd": -1.0},
                {"max_cost_usd": float("inf"), "price_per_mtok_usd": 1.0},
                {"max_tokens": 0}, {"max_calls": -1}, {"ttl_hours": float("nan")}):
        with pytest.raises(ReorgError) as err:
            jobs.grant(consent=consent, **bad)
        assert err.value.code == "budget_invalid", bad
    assert jobs.grant(consent=consent, max_cost_usd=0.5, price_per_mtok_usd=1.0)["max_cost_usd"] == 0.5

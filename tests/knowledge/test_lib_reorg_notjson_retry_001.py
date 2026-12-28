from __future__ import annotations

import json
from typing import Any

from sai.knowledge.ingestion.collection import CollectionService
from sai.knowledge.library import Library
from sai.knowledge.library_jobs import FAILED, SUCCEEDED, LibraryJobs
from sai.knowledge.library_reorg import LibraryReorg
from sai.models.provider_chain import JSON_ONLY_HINT
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse
from tests.knowledge.test_library import _feed

WS = "workspace.local-default"
CHAIN = ["qwen-a", "qwen-b", "qwen-c"]


class Fake:
    def __init__(
        self, name: str, model: str, *, replies: list[str] | None = None, script: dict[str, str] | None = None
    ) -> None:
        self.name, self.model = name, model
        self.replies = list(replies or [])
        self.script = dict(script or {})
        self.calls: list[str] = []
        self.requests: list[ModelRequest] = []
        self.fallback = json.dumps({"proposals": []})

    def available(self) -> bool:
        return True

    def configured(self) -> bool:
        return True

    def generate_request(self, req: ModelRequest, model: str | None = None) -> ModelResponse:
        m = model or self.model
        self.calls.append(m)
        self.requests.append(req)
        code = self.script.get(m) if m in self.script and not self.replies else None
        if self.replies:
            text = self.replies.pop(0)
            return ModelResponse(text=text, provider=self.name, model=m, status="ok", latency_ms=1.0,
                                 usage={"total_tokens": 10})
        if m in self.script:
            code = self.script[m]
            return ModelResponse(text="", provider=self.name, model=m, status="error", error=f"{code} from {m}",
                                 error_code=code, latency_ms=1.0)
        return ModelResponse(text=self.fallback, provider=self.name, model=m, status="ok", latency_ms=1.0,
                             usage={"total_tokens": 10})

    def generate(self, prompt: str, **kw: Any) -> ModelResponse:
        return self.generate_request(ModelRequest(prompt=prompt), **kw)


def _router(*, replies: list[str] | None = None, script: dict[str, str] | None = None) -> ModelRouter:
    cfg = {
        "providers": {"mock": {"enabled": True}, "qwen": {"model": "qwen-a", "model_chain": {"GENERAL": CHAIN}}},
        "privacy_preference": {"balanced": {"allow": ["mock", "qwen"]}},
    }
    r = ModelRouter(config=cfg)
    r.providers = {"mock": Fake("mock", "mock-v0"), "qwen": Fake("qwen", "qwen-a", replies=replies, script=script)}
    r.model_sources = {"qwen": {"env_var": "QWEN_MODEL", "env_model": None, "config_model": "qwen-a"}}
    r.apply_settings()
    return r


def _html(title: str, body: str) -> bytes:
    return f"<html><head><title>{title}</title></head><body><h1>{title}</h1><p>{body}</p></body></html>".encode()


def _setup(tmp_path, r: ModelRouter):
    staging = tmp_path / "staging"
    library = Library(WS, root=tmp_path / "knowledge", staging_root=staging)
    service = CollectionService(root=tmp_path / "col", staging_root=staging)
    service.library = library
    cid = service.create(WS, "c")["id"]
    for path, data in {"d/a.html": _html("a", "血壓"), "d/b.html": _html("b", "胰島素")}.items():
        service.add_file(cid, WS, path, _feed(data))
    ids = [f"source.ingest.{i['run_id']}" for i in service.inventory(cid, WS)["items"] if i["status"] == "STAGED"]
    good = json.dumps({"proposals": [
        {"source_id": sid, "new_region": "醫學", "title": f"T{i}"} for i, sid in enumerate(ids)
    ]}, ensure_ascii=False)
    return LibraryJobs(LibraryReorg(library, router=r)), LibraryReorg(library, router=r), ids, good


def _consent(reorg: LibraryReorg, **extra: Any) -> dict[str, Any]:
    view = reorg.preview()
    return {
        "purpose": view["purpose"],
        "provider": view["provider"],
        "egress_host": view["egress_host"],
        "scope": view["scope"],
        **extra,
    }


def test_first_not_json_second_json_succeeds_with_two_calls(tmp_path):
    r = _router()
    jobs, reorg, _ids, good = _setup(tmp_path, r)
    r.providers["qwen"].replies = ["not json at all", good]
    grant = jobs.grant(consent=_consent(reorg, chain=CHAIN), max_calls=3)
    done = jobs.process(jobs.create(grant["id"])["id"])
    assert done["state"] == SUCCEEDED
    assert r.providers["qwen"].calls == ["qwen-a", "qwen-a"]
    assert jobs.get_grant(grant["id"])["used_calls"] == 2
    assert JSON_ONLY_HINT in (r.providers["qwen"].requests[1].prompt or "")
    assert len(reorg.pending()) == 2


def test_both_not_json_switches_to_next_model(tmp_path):
    r = _router()
    jobs, reorg, _ids, good = _setup(tmp_path, r)
    r.providers["qwen"].replies = ["nope", "still nope", good]
    grant = jobs.grant(consent=_consent(reorg, chain=CHAIN), max_calls=3)
    done = jobs.process(jobs.create(grant["id"])["id"])
    assert done["state"] == SUCCEEDED
    assert r.providers["qwen"].calls == ["qwen-a", "qwen-a", "qwen-b"]
    assert done["batches"][0]["model"] == "qwen-b"
    assert jobs.get_grant(grant["id"])["used_calls"] == 3
    assert {p["model"] for p in reorg.pending()} == {"qwen-b"}


def test_whole_chain_not_json_fails_and_charges(tmp_path):
    r = _router()
    jobs, reorg, _ids, _good = _setup(tmp_path, r)
    r.providers["qwen"].replies = ["x", "y", "z", "w", "u", "v"]
    grant = jobs.grant(consent=_consent(reorg, chain=CHAIN), max_calls=3)
    done = jobs.process(jobs.create(grant["id"])["id"])
    assert done["state"] == FAILED and done["batches"][0]["reason"] == "not_json"
    assert r.providers["qwen"].calls == ["qwen-a", "qwen-a", "qwen-b"]
    paid = jobs.get_grant(grant["id"])
    assert paid["used_calls"] == 3
    assert reorg.pending() == []


def test_timeout_still_does_not_switch_model(tmp_path):
    r = _router(script={"qwen-a": "TIMEOUT"})
    jobs, reorg, _ids, _good = _setup(tmp_path, r)
    grant = jobs.grant(consent=_consent(reorg, chain=CHAIN), max_calls=3)
    done = jobs.process(jobs.create(grant["id"])["id"])
    assert done["state"] == FAILED and done["batches"][0]["reason"] == "timed_out"
    assert r.providers["qwen"].calls == ["qwen-a"]


def test_a_model_known_to_refuse_gets_no_call_and_no_charge():
    from types import SimpleNamespace

    from sai.models.provider_chain import walk_json

    called: list[str] = []
    charged: list[int] = []

    def generate_request(request: Any, **kw: Any) -> ModelResponse:
        called.append(kw["model"])
        return ModelResponse(text="{}", provider="qwen", model=kw["model"], status="ok")

    router = SimpleNamespace(
        generate_request=generate_request,
        route_refusal=lambda provider, model: "QUOTA_EXHAUSTED" if model == "qwen-a" else None,
    )
    response, attempts, stop, parsed = walk_json(
        router,
        ModelRequest(prompt="x"),
        provider="qwen",
        models=["qwen-a", "qwen-b"],
        task_type="library_reorg",
        parse_fn=json.loads,
        charge=lambda: charged.append(1),
    )
    assert (called, charged, stop, parsed) == (["qwen-b"], [], None, {})
    assert attempts[0] == {
        "model": "qwen-a",
        "ok": False,
        "error_code": "QUOTA_EXHAUSTED",
        "skipped_known": True,
        "outcome": "SKIPPED_REFUSED",
    }
    assert response.model == "qwen-b"

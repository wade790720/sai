"""SAI-355: a region is read in batches of eight, then joined."""

from __future__ import annotations

import json
from types import SimpleNamespace

from sai.cognition.grounding import normalize
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse, ProviderErrorCode
from sai.runtime import essence, essence_batches
from sai.runtime.core import SaiCore
from tests.knowledge.test_claim_store_library import regions

WS = "workspace.local-default"
LABELS = {"SUPPORTED", "INFERRED", "INSUFFICIENT"}


def _html(title: str, body: str) -> bytes:
    return f"<html><head><title>{title}</title></head><body><h1>{title}</h1><p>{body}</p></body></html>".encode()


def _feed(data: bytes):
    def stream(sink):
        sink(data)
        return len(data)

    return stream


def _rows(prompt: str) -> list[dict]:
    raw = prompt.split("CATALOGUE:\n", 1)[-1]
    rows = []
    for line in raw.splitlines():
        line = line.strip()
        if line.startswith("{"):
            rows.append(json.loads(line))
    return rows


def _reply(prompt: str) -> str:
    rows = _rows(prompt)
    logic = []
    for row in rows:
        quote = next((x for x in row["text"].splitlines() if x and not x.startswith("#")), "")[:24]
        if len(quote) < 4:
            continue
        logic.append({
            "text": "這份來源寫了這段話。",
            "source_ids": [row["id"]],
            "kind": "stated",
            "support": [{"source_id": row["id"], "quote": quote}],
        })
    if rows:
        logic.append({
            "text": "這是從這批來源做出的推論。",
            "source_ids": [rows[0]["id"]],
            "kind": "inferred",
        })
        logic.append({
            "text": "這句沒有對上的引文。",
            "source_ids": [rows[0]["id"]],
            "kind": "stated",
            "support": [{"source_id": rows[0]["id"], "quote": "這段文字不在來源裡"}],
        })
    return json.dumps({
        "summary": "MOCK 摘要只重述這一批來源。",
        "logic": logic,
        "stances": [{"source_id": rows[0]["id"], "position": "來源如此記載。"}] if rows else [],
        "conflicts": [],
    }, ensure_ascii=False)


class _Mock:
    def __init__(self, *, fail_on: int | None = None) -> None:
        self.fail_on = fail_on
        self.prompts: list[str] = []

    def generate_request(self, request, **_kwargs):
        self.prompts.append(request.prompt)
        n = len(self.prompts)
        if self.fail_on is not None and n == self.fail_on:
            return ModelResponse(
                text="", provider="mock", model="mock-v0", mock=True, status="error",
                error_code=ProviderErrorCode.TIMEOUT.value,
            )
        return ModelResponse(
            text=_reply(request.prompt), provider="mock", model="mock-v0", mock=True, status="ok",
        )


class _Shelf:
    def __init__(self, texts: dict[str, str]) -> None:
        self.texts = texts
        self.file = None

    def page(self, source_id: str):
        if source_id not in self.texts:
            return None
        return {"id": source_id, "title": f"標題{source_id}", "content_hash": "h", "source_folder": "血壓"}

    head = page

    def taken_away(self, _source_ids):
        return set()

    def list_sources(self, *, region_id: str = "", q: str = ""):
        return [{"id": sid, "title": f"標題{sid}", "source_folder": "血壓"} for sid in self.texts]

    def _text(self, source_id: str) -> str:
        return self.texts.get(source_id, "")

    def locate(self, source_id: str, quote: str):
        return {"segment_id": "segment.0001", "page": None} if normalize(quote) in normalize(self.texts[source_id]) else None

    def region_index(self, shelves=None):
        from sai.knowledge.primary_region import RegionIndex

        return RegionIndex(names={"dom_bp": "血壓"})


def _mem(n: int, router: _Mock):
    body = "甲" * 2000
    texts = {f"s{i:03d}": f"{body}標記{i:03d}" for i in range(n)}
    core = SimpleNamespace(library=_Shelf(texts), router=router, workspace_id=WS, knowledge=None)
    ids = list(texts)
    return core, ids


def _batches(router: _Mock) -> list[list[str]]:
    return [[row["id"] for row in _rows(prompt)] for prompt in router.prompts if "CATALOGUE:" in prompt]


def _assert_grounded(result: dict, texts: dict[str, str]) -> None:
    assert result["ok"] is True
    assert result["logic"]
    assert len(result["evidence"]) == len(result["logic"])
    labels = {row["label"] for row in result["evidence"]}
    assert labels <= LABELS
    assert "SUPPORTED" in labels
    for sentence, label in zip(result["logic"], result["evidence"]):
        assert sentence["source_ids"]
        for sid in sentence["source_ids"]:
            assert sid in texts
        for check in label["checks"]:
            if check.get("ok"):
                folded = normalize(check["quote"])
                assert folded and folded in normalize(texts[check["source_id"]])


def test_call_ceiling_matches_the_consent_screen():
    assert essence.call_ceiling(0) == 0
    assert essence.call_ceiling(1) == 3
    assert essence.call_ceiling(8) == 3
    assert essence.call_ceiling(9) == 7
    assert essence.call_ceiling(20) == 10
    assert essence.call_ceiling(80) == 30
    assert essence.call_ceiling(81) == 30


def test_eight_sources_stay_one_call_on_an_isolated_runtime():
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True)
    router = _Mock()
    core.router = router
    ids = _stage(core, 8)
    result = essence.respond(core, {"region_id": core.library.page(ids[0])["primary_region"]["id"], "question": "這些來源說了什麼", "language": "zh-TW"})
    texts = {sid: core.library._text(sid) for sid in ids}
    assert [len(batch) for batch in _batches(router)] == [8]
    assert set(_batches(router)[0]) == set(ids)
    assert result["calls"] == 1
    assert result["unread"] == []
    assert result["partial"] is False
    assert result["truncated"] is False
    assert set(result["used"]) == set(ids)
    assert 0 < result["chars_read"] < result["chars_total"]
    _assert_grounded(result, texts)
    assert set(result["evidence"][i]["label"] for i in range(len(result["evidence"]))) >= {"SUPPORTED", "INFERRED", "INSUFFICIENT"}


def test_twenty_sources_are_three_batches_joined_on_the_same_mock():
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True)
    router = _Mock()
    core.router = router
    ids = _stage(core, 20)
    result = essence.respond(core, {"region_id": core.library.page(ids[0])["primary_region"]["id"], "question": "這些來源說了什麼", "language": "zh-TW"})
    batches = _batches(router)
    assert [len(batch) for batch in batches] == [8, 8, 4]
    assert {sid for batch in batches for sid in batch} == set(ids)
    assert result["calls"] == 4
    assert router.prompts[-1].startswith("PARTS:")
    assert result["summary"] == "MOCK 摘要只重述這一批來源。"
    assert result["unread"] == []
    assert result["partial"] is False
    assert set(result["used"]) == set(ids)
    assert 0 < result["chars_read"] < result["chars_total"]
    _assert_grounded(result, {sid: core.library._text(sid) for sid in ids})


def test_a_large_region_keeps_the_call_cap_and_lists_what_it_did_not_read():
    """SAI-383: a region can be larger than a topic was. The run stops at RUN_MAX_CALLS, as before."""
    router = _Mock()
    core, ids = _mem(241, router)
    result = essence.respond(core, {"region_id": "dom_bp"})
    assert result["ok"] is True and len(router.prompts) == result["calls"] == essence.RUN_MAX_CALLS == 30
    assert [(row["id"], row["reason"]) for row in result["unread"]] == [(ids[-1], "call_limit")]
    assert result["partial"] is True


def test_the_thirty_first_batch_is_listed_unread():
    router = _Mock()
    core, ids = _mem(241, router)
    result = essence.respond(core, {"source_ids": ids, "question": "這些來源說了什麼"})
    assert result["ok"] is True
    assert result["calls"] == essence.RUN_MAX_CALLS
    assert result["partial"] is True
    assert [row["id"] for row in result["unread"]] == [ids[-1]]
    assert result["unread"][0]["reason"] == "call_limit"
    assert ids[-1] not in result["used"]
    assert set(result["used"]) == set(ids[:-1])
    _assert_grounded(result, core.library.texts)


def test_a_first_batch_failure_lists_every_source_and_keeps_no_sentences():
    router = _Mock(fail_on=1)
    core, ids = _mem(20, router)
    result = essence.respond(core, {"source_ids": ids, "question": "這些來源說了什麼"})
    assert result["ok"] is False
    assert result["partial"] is True
    assert result["error"] == "no_model"
    assert result["logic"] == []
    assert [row["id"] for row in result["unread"]] == ids


def test_a_failed_batch_keeps_what_was_read_and_names_the_rest():
    router = _Mock(fail_on=2)
    core, ids = _mem(20, router)
    result = essence.respond(core, {"source_ids": ids, "question": "這些來源說了什麼"})
    assert result["ok"] is True
    assert result["partial"] is True
    assert result["calls"] == 2
    assert result["used"] == ids[:8]
    assert [row["id"] for row in result["unread"]] == ids[8:]
    assert {row["reason"] for row in result["unread"]} == {"failed"}
    cited = {sid for sentence in result["logic"] for sid in sentence["source_ids"]}
    assert cited <= set(ids[:8])
    _assert_grounded(result, core.library.texts)


def test_a_second_batch_stays_on_the_provider_the_first_call_bound(monkeypatch):
    picks = {"n": 0}
    real = __import__("sai.models.provider_chain", fromlist=["answer_route"]).answer_route

    def _once(router, **kwargs):
        picks["n"] += 1
        if picks["n"] > 2:
            raise AssertionError("a later batch re-picked a provider")
        return real(router, **kwargs)

    monkeypatch.setattr("sai.models.provider_chain.answer_route", _once)
    router = _two_houses()
    sources = [{"id": f"s{i}", "title": f"t{i}", "text": f"來源{i}談血壓控制的日常記錄，內容足夠核對引文。"} for i in range(9)]
    result = essence_batches.read_in_batches(router, sources, "血壓")
    assert picks["n"] == 2
    assert result["ok"] is True
    assert result["calls"] == 3
    assert router.providers["local_openai_compatible"].calls == []
    assert router.providers["mock"].calls == []
    assert len(router.providers["qwen"].calls) == 3


def test_a_saved_row_without_the_new_fields_still_loads(tmp_path):
    library = SimpleNamespace(file=tmp_path / "shelves.jsonl")
    library.file.write_text("", encoding="utf-8")
    library.head = lambda sid: {"content_hash": "present"} if sid == "a" else None
    row = {
        "key": "sources:a", "language": "", "question": "",
        "deps": {"members": ["a"], "hashes": {"a": "present"}, "pipeline": essence.PIPELINE_VERSION},
        "at": "2026-11-01T00:00:00+00:00",
        "result": {
            "summary": "舊", "logic": [{"text": "一句", "source_ids": ["a"]}],
            "stances": [], "used": ["a"], "dropped": 0, "truncated": False,
            "evidence": [], "conflicts": [], "conflicts_dropped": 0,
        },
    }
    (tmp_path / "essence.jsonl").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    found = essence.saved(SimpleNamespace(library=library), {"source_ids": ["a"]})
    assert found["logic"] == [{"text": "一句", "source_ids": ["a"]}]
    assert found["stale"] is False


def _stage(core: SaiCore, n: int) -> list[str]:
    cid = core.collections.create(WS, "批次")["id"]
    body = ("甲" * 1500) + "血壓控制的日常記錄"
    for i in range(n):
        core.collections.add_file(cid, WS, f"血壓/n{i:02d}.html", _feed(_html(f"筆記{i:02d}", f"{body}標記{i:02d}")))
    ids = []
    for item in core.collections.inventory(cid, WS)["items"]:
        if item["status"] != "STAGED":
            continue
        sid = f"source.ingest.{item['run_id']}"
        ids.append(sid)
    assert len(ids) == n
    (rid,) = regions(core.library, "血壓")
    for sid in ids:
        core.library.move_to_region(sid, rid)
    return ids


class _House:
    def __init__(self, name: str, model: str) -> None:
        self.name, self.model = name, model
        self.calls: list[str] = []

    def available(self) -> bool:
        return True

    def configured(self) -> bool:
        return True

    def generate_request(self, req: ModelRequest, model: str | None = None, **_kwargs) -> ModelResponse:
        self.calls.append(model or self.model)
        return ModelResponse(
            text=_reply(req.prompt), provider=self.name, model=model or self.model,
            status="ok", mock=self.name == "mock",
        )

    def generate(self, prompt: str, **kw) -> ModelResponse:
        return self.generate_request(ModelRequest(prompt=prompt), **kw)


def _two_houses() -> ModelRouter:
    chain = ["qwen-a"]
    cfg = {
        "providers": {
            "mock": {"enabled": True},
            "qwen": {"model": chain[0], "model_chain": {"GENERAL": chain, "FAST": chain}},
            "local_openai_compatible": {
                "model": "other-1",
                "model_chain": {"GENERAL": ["other-1"], "FAST": ["other-1"]},
            },
        },
        "privacy_preference": {"balanced": {"allow": ["mock", "qwen", "local_openai_compatible"]}},
        "library_leaves_out": [],  # library work may use the local model here
    }
    router = ModelRouter(config=cfg)
    router.providers = {
        "mock": _House("mock", "mock-v0"),
        "qwen": _House("qwen", chain[0]),
        "local_openai_compatible": _House("local_openai_compatible", "other-1"),
    }
    router.model_sources = {
        "qwen": {"env_var": "QWEN_MODEL", "env_model": None, "config_model": chain[0]},
        "local_openai_compatible": {"env_var": "LOCAL_MODEL", "env_model": None, "config_model": "other-1"},
    }
    router.apply_settings()
    return router


class _Joiner(_Mock):
    def generate_request(self, request, **kwargs):
        if request.prompt.startswith("PARTS:"):
            self.prompts.append(request.prompt)
            text = json.dumps({"summary": "第一段講**重點一**。\n\n第二段講**重點二**。"}, ensure_ascii=False)
            return ModelResponse(text=text, provider="mock", model="mock-v0", mock=True, status="ok")
        return super().generate_request(request, **kwargs)


def test_two_batches_get_one_joined_summary_in_paragraphs():
    """Owner 2026-12-20: joined batch summaries repeated each other; one more call writes one summary."""
    router = _Joiner()
    core, ids = _mem(9, router)
    result = essence.respond(core, {"source_ids": ids, "question": "這些來源說了什麼"})
    assert result["calls"] == essence.call_ceiling(9) - 4 == 3
    assert "MOCK 摘要只重述這一批來源。" in router.prompts[-1]
    assert result["summary"] == "第一段講**重點一**。\n\n第二段講**重點二**。"


def test_a_failed_join_keeps_the_batch_summaries():
    router = _Mock(fail_on=3)
    core, ids = _mem(9, router)
    result = essence.respond(core, {"source_ids": ids, "question": "這些來源說了什麼"})
    assert result["ok"] is True and result["calls"] == 3
    assert result["summary"] == "MOCK 摘要只重述這一批來源。\n\nMOCK 摘要只重述這一批來源。"

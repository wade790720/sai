"""V1.5 end to end over HTTP: one real SaiCore, real stores, a scripted model.

Three sources go in through a collection and the activate route. The tests
check segment provenance, synonym dedupe, the same wording across runs, merge,
a source alias, essence with citations and cross-domain hints.
The model is MOCK: the scripted provider below. No network, temp root only.
"""

from __future__ import annotations

import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from typing import Any, Iterator

import pytest

from sai.models.providers.mock import MockProvider
from sai.models.routing import ModelRouter
from sai.models.schema import ModelResponse
from sai.runtime.core import SaiCore

WS = "workspace.local-default"
ORIGIN = "http://localhost:5173"
FAKE_QUOTE = "這一句不在任何段落裡"
QUOTE_CHARS = 20

# title -> (folder, body, concept names the scripted extractor proposes)
SOURCES = {
    "定價筆記": ("定價", "定價要看顧客願意付多少，而不是成本加成。", ["定價"]),
    "Pricing memo": ("pricing", "Pricing follows the value a customer sees, not the cost.", ["pricing"]),
    "行銷筆記": ("行銷", "行銷的定價實驗要先定一個對照組，再看轉換率。", ["定價", "通路"]),
}


class ScriptedProvider(MockProvider):
    """MOCK. Answers the extraction and essence prompts with fixed JSON."""

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        if "Read the source by segment" in prompt:
            return self._reply(self._extraction(prompt))
        if prompt.startswith("QUESTION:") and "\nCATALOGUE:\n" in prompt:
            return self._reply(self._essence(prompt))
        return super().generate(prompt, **kwargs)

    def _reply(self, text: str) -> ModelResponse:
        return ModelResponse(text=text, provider=self.name, model="scripted-e2e", mock=True, status="ok")

    @staticmethod
    def _extraction(prompt: str) -> str:
        title = (re.search(r"^  title: (.+)$", prompt, re.M) or [None, ""])[1].strip()
        sid, text = re.findall(r"^\[([^\]\n]+)\]\n(.+)$", prompt, re.M)[0]
        concepts = [
            {"canonical_name": name, "description": f"{name} (e2e)", "rationale": "e2e",
             "segment_id": sid, "support": text.strip()[:QUOTE_CHARS]}
            for name in SOURCES.get(title, ("", "", []))[2]
        ]
        concepts.append({"canonical_name": "假概念", "rationale": "e2e", "segment_id": sid, "support": FAKE_QUOTE})
        return json.dumps({"concepts": concepts}, ensure_ascii=False)

    @staticmethod
    def _essence(prompt: str) -> str:
        rows = [json.loads(line) for line in prompt.split("\nCATALOGUE:\n", 1)[1].splitlines() if line.strip()]
        ids = [row["id"] for row in rows]
        return json.dumps({
            "logic": [
                {"text": "價格跟著顧客看到的價值走。", "source_ids": ids[:2]},
                {"text": "這一句沒有出處。", "source_ids": []},
            ],
            "stances": [{"source_id": ids[0], "position": "看價值。"},
                        {"source_id": "source.not-here", "position": "不存在。"}],
        }, ensure_ascii=False)


def _router() -> ModelRouter:
    router = ModelRouter()
    router.providers = {"mock": ScriptedProvider()}
    router.model_sources = {}
    return router


def _html(title: str, body: str) -> bytes:
    filler = "這一段是測試用的正文，讓段落夠長。" * 6
    return (f"<html><head><title>{title}</title></head><body><h1>{title}</h1>"
            f"<p>{body}</p><p>{filler}</p></body></html>").encode("utf-8")


def _feed(data: bytes):
    def stream(sink):
        sink(data)
        return len(data)

    return stream


def _call(url: str, body: dict | None = None) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
    req = urllib.request.Request(url, data=data, method="GET" if body is None else "POST",
                                 headers={"Content-Type": "application/json", "Origin": ORIGIN})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


@pytest.fixture()
def world(monkeypatch) -> Iterator[dict[str, Any]]:
    """Three activated sources over HTTP. Yields base url, core, source ids and growth reports."""
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True,
                   router=_router(), growth_enabled=True)
    collection = core.collections.create(WS, "e2e")
    for title, (folder, body, _names) in SOURCES.items():
        core.collections.add_file(collection["id"], WS, f"{folder}/{title}.html", _feed(_html(title, body)))
    view = core.collections.inventory(collection["id"], WS)
    staged = [row for row in view["items"] if row["status"] == "STAGED"]
    assert len(staged) == 3, view

    from sai.runtime import server as srv

    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    ids: dict[str, str] = {}
    growth: list[dict] = []
    try:
        for row in staged:
            # LIB-ACTIVATE-GROWTH-GRANT-001: growth on activation runs only under an Owner grant.
            status, view = _call(f"{base}/v1/library/activate-growth/preview", {"run_ids": [row["run_id"]]})
            assert status == 200 and view["ok"], view
            consent = {k: view[k] for k in ("purpose", "provider", "scope", "chain", "sources")}
            status, made = _call(f"{base}/v1/library/grants", {"consent": consent})
            assert status == 201, made
            status, out = _call(f"{base}/v1/knowledge/{row['run_id']}/activate", {"grant_id": made["grant"]["id"]})
            assert status == 200 and out["ok"], out
            ids[out["sources"][0]["title"]] = out["sources"][0]["id"]
            growth.append(out["growth"])
        yield {"base": base, "core": core, "ids": ids, "growth": growth}
    finally:
        httpd.shutdown()


def _concepts(base: str) -> list[dict]:
    status, out = _call(f"{base}/v1/growth/candidates?kind=CONCEPT&limit=50")
    assert status == 200, out
    return out["candidates"]


def test_activation_keeps_segment_ids_drops_fake_quotes_and_dedupes(world):
    for report in world["growth"]:
        assert report["ok"] and report["ran"], report
        assert report["quotes_discarded"] == 1
        assert {"kind": "concept", "reason": "quote is not in the segment"} in report["rejected"]
    concepts = _concepts(world["base"])
    titles = sorted(c["title"] for c in concepts)
    # 定價 / pricing are one synonym group; 定價 again in the third source reinforces it (gap 2, option A).
    assert titles == ["pricing", "通路"], titles
    price = next(c for c in concepts if c["title"] == "pricing")
    assert price["provenance"]["segment_id"] == "segment.0001"
    assert price["metadata"]["synonym_hits"] == 2
    assert "定價" in price["payload"]["aliases"]
    assert len(price["source_refs"]) == 3
    assert all(c["title"] != "假概念" for c in concepts)


def _region_with(world, label: str, *titles: str) -> str:
    """A region the Owner named, with these sources moved into it over HTTP. Returns its id."""
    from sai.runtime.domain_candidate import DomainObservation, SupportKind

    region = world["core"].domain_candidates.form_or_reinforce(workspace_id=WS, label=label, observation=DomainObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref=f"form:{label}", explicit_user_named=True)).id
    for title in titles:
        status, _moved = _call(f"{world['base']}/v1/library/sources/{world['ids'][title]}/region", {"region_id": region})
        assert status == 200
    return region


def test_merge_alias_and_essence_over_http(world):
    base, ids = world["base"], world["ids"]
    keep = next(c["id"] for c in _concepts(base) if c["title"] == "pricing")

    status, made = _call(f"{base}/v1/growth/candidates", {"canonical_name": "價格策略"})
    assert status == 201, made
    drop = made["candidate"]["id"]
    status, merged = _call(f"{base}/v1/knowledge/merge", {"keep": keep, "drop": [drop]})
    assert status == 200 and merged["keep"] == keep and "價格策略" in merged["aliases"], merged
    status, resolved = _call(f"{base}/v1/growth/candidates/{drop}")
    assert status == 200 and resolved["candidate"]["id"] == keep
    status, bad = _call(f"{base}/v1/knowledge/merge", {"keep": keep})
    assert status == 400 and bad["error"] == "keep_and_drop_required"

    price = ids["定價筆記"]
    status, alias = _call(f"{base}/v1/library/sources/{price}/aliases", {"alias": "價值定價法"})
    assert status == 200 and alias["alias"]["source_id"] == price
    status, detail = _call(f"{base}/v1/library/sources/{price}")
    assert status == 200 and detail["source"]["aliases"] == ["價值定價法"]
    status, found = _call(f"{base}/v1/knowledge/search?q={urllib.parse.quote('價值定價法')}")
    assert status == 200 and {i["source_id"] for i in found["items"]} == {price}

    every = list(ids.values())
    status, ess = _call(f"{base}/v1/essence", {"source_ids": every, "question": "定價看什麼"})
    assert status == 200 and ess["ok"], ess
    assert ess["used"] == every
    assert ess["logic"] == [{"text": "價格跟著顧客看到的價值走。", "source_ids": every[:2]}]
    assert ess["logic_dropped"] == 1 and ess["dropped"] == 1
    assert [s["source_id"] for s in ess["stances"]] == [every[0]]
    assert ess["truncated"] is False

    region = _region_with(world, "定價", "定價筆記")
    status, by_region = _call(f"{base}/v1/essence", {"region_id": region})
    assert status == 200 and by_region["used"] == [price]
    status, empty = _call(f"{base}/v1/essence", {})
    assert status == 400 and empty["error"] == "target_required"
    status, retired = _call(f"{base}/v1/essence", {"topic": "定價"})
    assert status == 400 and retired["error"] == "target_required"
    status, nine = _call(f"{base}/v1/essence", {"source_ids": every + [f"source.x{i}" for i in range(6)]})
    assert status == 200 and nine["truncated"] is True and nine["used"] == every


def test_a_verified_quote_is_kept_on_the_candidate(world):
    price = next(c for c in _concepts(world["base"]) if c["title"] == "pricing")
    assert price["provenance"]["support"]


def test_a_personal_question_hints_at_the_other_domain(world):
    from sai.runtime.domain_candidate import DomainObservation, SupportKind

    base, ids, core = world["base"], world["ids"], world["core"]
    regions = {label: core.domain_candidates.form_or_reinforce(
        workspace_id=WS, label=label, observation=DomainObservation(
            support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref=f"form:{label}", explicit_user_named=True)).id
        for label in ("定價", "行銷")}
    for title, region in (("定價筆記", "定價"), ("Pricing memo", "定價"), ("行銷筆記", "行銷")):
        status, _moved = _call(f"{base}/v1/library/sources/{ids[title]}/region", {"region_id": regions[region]})
        assert status == 200
    for concept in _concepts(base):
        status, _ok = _call(f"{base}/v1/growth/candidates/{concept['id']}/confirm", {})
        assert status == 200
    status, chat = _call(f"{base}/v1/chat", {"input": "我的定價該怎麼看"})
    assert status == 200, chat
    metadata = chat["response"]["metadata"]
    assert any(item["source_id"] == ids["定價筆記"] for item in metadata["knowledge_basis"])
    assert [item["source_id"] for item in metadata.get("discovery", [])] == [ids["行銷筆記"]]


def _raw(url: str, origin: str | None = ORIGIN) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, headers={"Origin": origin} if origin else {})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def test_the_original_file_opens_from_the_source_page(world):
    """The uploaded bytes come back. HTML downloads, so no script in it runs with the UI origin."""
    base, price = world["base"], world["ids"]["定價筆記"]
    status, detail = _call(f"{base}/v1/library/sources/{price}")
    assert status == 200 and detail["source"]["original"]["file"] is True
    assert detail["source"]["original"]["inline"] is False  # HTML downloads
    status, headers, body = _raw(f"{base}/v1/library/sources/{price}/original")
    assert status == 200
    assert body == _html("定價筆記", SOURCES["定價筆記"][1])
    assert headers["Content-Type"] == "application/octet-stream"
    assert headers["Content-Disposition"].startswith("attachment;")
    assert "sandbox" in headers["Content-Security-Policy"]
    status, _h, _b = _raw(f"{base}/v1/library/sources/{price}/original", origin=None)
    assert status == 403
    status, _h, _b = _raw(f"{base}/v1/library/sources/source.not-here/original")
    assert status == 404


def test_a_saved_essence_comes_back_for_its_target_only(world):
    """Owner 2026-10-28: an essence shows again when its region or source opens. No model call to read it."""
    base, price = world["base"], world["ids"]["定價筆記"]
    status, none_yet = _call(f"{base}/v1/essence?source_ids={price}")
    assert status == 200 and none_yet["essence"] is None
    status, made = _call(f"{base}/v1/essence", {"source_ids": [price], "language": "zh-TW"})
    assert status == 200 and made["ok"] and made["at"]
    status, again = _call(f"{base}/v1/essence?source_ids={price}")
    assert status == 200 and again["essence"]["logic"] == made["logic"] and again["essence"]["at"] == made["at"]
    region = _region_with(world, "定價", "定價筆記")
    status, by_region = _call(f"{base}/v1/essence?region_id={region}&language=zh-TW")
    assert status == 200 and by_region["essence"] is None
    status, _ = _call(f"{base}/v1/essence", {"region_id": region, "language": "zh-TW"})
    status, region_saved = _call(f"{base}/v1/essence?region_id={region}&language=zh-TW")
    assert status == 200 and region_saved["essence"]["used"] == [price]
    status, empty = _call(f"{base}/v1/essence")
    assert status == 200 and empty["essence"] is None

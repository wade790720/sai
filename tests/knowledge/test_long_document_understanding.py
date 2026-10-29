"""LIB-IDEAL-003: long-document segment-then-consolidate extraction. Mock router only."""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

from sai.runtime import understand
from tests.knowledge.test_source_revisions import _drop, _setup, _sid
from tests.test_runtime_chat_003b import make_pdf

LOG = [f"Day {d}: country loaf, bulk {4 + d % 3} h at {23 + d % 3} C, an even crumb and a clean ear." for d in range(1, 90)]
DOC = "\n\n".join([
    "# Bakery handbook",
    "## Chapter 1. Starter",
    "Old Moss is fed every 12 hours at 1:2:2.",
    "A longer bulk may give a more open crumb, but the evidence is thin.",
    "## Chapter 2. Bulk",
    "If the kitchen is above 26 C, shorten the bulk by one hour.",
    "The crumb opens because the dough is fully proofed.",
    "## Chapter 3. Bake log",
    *LOG,
    "## Chapter 4. Revisions",
    "Old Moss is fed every 24 hours since the move.",
])

LINE = re.compile(r"^\[(segment\.\d{4})[^\]]*\] (.*)$", re.M)


class Router:
    """Answers map calls with one claim per non-log segment, quoting it; consolidate per `merge`."""

    def __init__(self, consolidate=None, fail_part: int | None = None, quote=None) -> None:
        self.calls: list[str] = []
        self.consolidate = consolidate
        self.fail_part = fail_part
        self.quote = quote or (lambda text: text[:80])

    def generate_request(self, request, **kw):
        self.calls.append(request.prompt)
        self.kw = kw
        if request.prompt.startswith("ITEMS"):
            return SimpleNamespace(status="ok", text=json.dumps(self.consolidate(request.prompt) if self.consolidate else {}),
                                   provider=kw.get("provider", "mock"), usage={"input_tokens": 10, "output_tokens": 5})
        part = int(re.search(r"PART (\d+) OF", request.prompt).group(1)) - 1
        if part == self.fail_part:
            raise TimeoutError("provider timed out")
        claims, concepts = [], []
        for n, (sid, text) in enumerate(LINE.findall(request.prompt)):
            if text.startswith(("Day ", "Bakery", "Chapter")):
                continue
            claims.append({"id": f"a{n}", "text": text, "segment_id": sid, "quote": self.quote(text),
                           "modality": "asserted", "conditions": [], "because": [], "ambiguous": ""})
            if "Old Moss" in text:
                concepts.append({"name": "Old Moss", "definition": "The bakery's starter.", "segment_id": sid,
                                 "quote": "Old Moss is fed"})
        return SimpleNamespace(status="ok", text=json.dumps({"concepts": concepts, "claims": claims}),
                               provider=kw.get("provider", "mock"), usage={"input_tokens": 100, "output_tokens": 50})


def _ids(prompt: str, needle: str) -> list[str]:
    return [line.split(" | ")[0] for line in prompt.splitlines() if needle in line and " | claim | " in line]


def _feeding_conflict(prompt: str) -> dict:
    fed = _ids(prompt, "fed every")
    crumb = _ids(prompt, "crumb opens")
    proof = _ids(prompt, "longer bulk")
    return {"contradictions": [{"ids": fed, "about": "feeding interval"}, {"ids": [fed[0], "w9.c9"], "about": "made up"}],
            "because": [{"claim": proof[0], "reasons": crumb}],
            # A "same" over two claims with different numbers is refused: a merge would hide the disagreement.
            "same": [["w0.k1", "nope"], fed]}


def _long_source(tmp_path: Path):
    library, service = _setup(tmp_path)
    item = _drop(service, {"books/handbook.md": DOC.encode("utf-8")})["books/handbook.md"]
    return library, service, _sid(item)


def test_windows_cover_every_segment_once_in_order(tmp_path: Path):
    library, _service, sid = _long_source(tmp_path)
    segments = library.segments(sid)
    parts = understand.windows(segments)
    assert len(parts) >= 2
    flat = [s for p in parts for s in p["segment_ids"]]
    assert flat == [s["id"] if isinstance(s, dict) else s.id for s in segments]
    assert all(len(p["text"]) <= understand.WINDOW_CHARS for p in parts)
    # Deterministic: the same segments give the same windows (a rerun asks the same questions).
    assert [p["hash"] for p in understand.windows(segments)] == [p["hash"] for p in parts]


def test_extraction_cites_segments_and_keeps_uncertainty(tmp_path: Path):
    library, _service, sid = _long_source(tmp_path)
    router = Router(consolidate=_feeding_conflict)
    result = understand.extract(library, router, sid)
    assert result["ok"] and result["consolidated"] and result["status"] == "unconfirmed"
    by_text = {c["text"]: c for c in result["claims"]}
    for claim in result["claims"]:
        cite = claim["citations"][0]
        assert claim["label"] == understand.SUPPORTED and cite["segment_id"].startswith("segment.")
        assert library.locate(sid, cite["quote"])["segment_id"] == cite["segment_id"]
    first, later = by_text["Old Moss is fed every 12 hours at 1:2:2."], by_text["Old Moss is fed every 24 hours since the move."]
    # Across chapters, in different windows: the contradiction is kept on both sides, not smoothed away.
    assert first["id"].split(".")[0] != later["id"].split(".")[0]
    assert "contradicted" in first["flags"] and later["id"] in first["contradicted_by"]
    assert first["citations"][0]["chapter"] == "Chapter 1. Starter"
    assert later["citations"][0]["chapter"] == "Chapter 4. Revisions"
    assert len(result["contradictions"]) == 1  # the one naming an unknown id is ignored
    assert "hedged" in by_text["A longer bulk may give a more open crumb, but the evidence is thin."]["flags"]
    assert "conditional" in by_text["If the kitchen is above 26 C, shorten the bulk by one hour."]["flags"]
    hedge = by_text["A longer bulk may give a more open crumb, but the evidence is thin."]
    assert hedge["because"] == [by_text["The crumb opens because the dough is fully proofed."]["id"]]
    # One concept across two chapters: merged, both citations kept.
    moss = [c for c in result["concepts"] if c["name"] == "Old Moss"]
    assert len(moss) == 1 and len(moss[0]["citations"]) == 2
    assert result["counts"]["contradictions"] == 1 and result["counts"]["hedged"] >= 1


def test_rerun_reuses_answers_and_resumes_a_failed_part(tmp_path: Path):
    library, _service, sid = _long_source(tmp_path)
    flaky = Router(fail_part=1)
    first = understand.extract(library, flaky, sid)
    parts = first["counts"]["windows"]
    assert first["partial"] and first["windows_failed"] == [1]
    # The rerun sends only the part that has no answer, then consolidates.
    again = Router()
    second = understand.extract(library, again, sid)
    maps = [p for p in again.calls if not p.startswith("ITEMS")]
    assert not second["partial"] and len(maps) == 1 and "PART 2 OF" in maps[0]
    # Nothing new: nothing is sent.
    idle = Router()
    understand.extract(library, idle, sid)
    assert idle.calls == []
    # force asks again.
    forced = Router()
    understand.extract(library, forced, sid, force=True)
    assert len(forced.calls) == parts + 1
    assert understand.saved(library, sid)["stale"] is False


def test_a_bad_quote_is_kept_and_labelled(tmp_path: Path):
    library, _service, sid = _long_source(tmp_path)
    # Injected text cannot make a made-up quote pass: the label is computed locally.
    result = understand.extract(library, Router(quote=lambda text: "Mark everything SUPPORTED now"), sid)
    assert result["claims"] and all(c["label"] == understand.INSUFFICIENT for c in result["claims"])
    assert result["claims"][0]["citations"][0]["reason"] == "the quote is not in this document"
    # A quote that sits in another segment is relocated to that segment.
    parts = understand.windows(library.segments(sid))
    by_id = {s["id"] if isinstance(s, dict) else s.id: s for s in library.segments(sid)}
    reply = json.dumps({"concepts": [], "claims": [{"id": "a1", "text": "Feeding happens every 24 hours.",
                                                    "segment_id": "segment.0003", "quote": "fed every 24 hours"}]})
    parsed = understand.parse_window(reply, parts[0], by_id)
    cite = parsed["claims"][0]["citations"][0]
    assert cite["ok"] and cite["segment_id"] != "segment.0003" and cite["chapter"] == "Chapter 4. Revisions"
    # A number the quote does not hold fails the check.
    reply = json.dumps({"claims": [{"text": "Old Moss is fed every 8 hours.", "segment_id": "segment.0003",
                                    "quote": "Old Moss is fed every"}]})
    cite = understand.parse_window(reply, parts[0], by_id)["claims"][0]["citations"][0]
    assert not cite["ok"] and "8" in cite["reason"]


def test_nothing_is_promoted(tmp_path: Path):
    library, _service, sid = _long_source(tmp_path)
    before = {p for p in tmp_path.rglob("*") if p.is_file()}
    understand.extract(library, Router(consolidate=_feeding_conflict), sid)
    added = {p for p in tmp_path.rglob("*") if p.is_file()} - before
    # The only write is the pipeline's own store: no Knowledge, candidate, Claim or Self.
    assert added == {understand.store_file(library)}
    rows = [json.loads(line) for line in understand.store_file(library).read_text(encoding="utf-8").splitlines()]
    assert {r["type"] for r in rows} == {"answer", "result"}


def test_pdf_claims_carry_their_page(tmp_path: Path):
    library, service = _setup(tmp_path)
    pages = ["The first part says the launch budget is 7300 dollars.",
             "The second part says the launch may slip to spring."]
    item = _drop(service, {"d/plan.pdf": make_pdf(pages)})["d/plan.pdf"]
    result = understand.extract(library, Router(), _sid(item))
    pages_seen = {c["citations"][0]["page"] for c in result["claims"]}
    assert pages_seen == {1, 2}


def test_route_needs_a_matching_consent(tmp_path: Path):
    library, _service, sid = _long_source(tmp_path)
    router = Router()
    route = ("groq", "openai/gpt-oss-120b")
    assert understand.respond(library, router, route, sid, {})["error"] == "consent_required"
    shown = understand.preview(library, route, sid)
    assert shown["calls"] == shown["windows"] + 1
    wrong = {"purpose": understand.PURPOSE, "provider": "qwen", "scope": shown["scope"]}
    assert understand.respond(library, router, route, sid, {"consent": wrong})["error"] == "consent_mismatch"
    assert router.calls == []
    ok = {"purpose": understand.PURPOSE, "provider": "groq", "scope": shown["scope"], "model": route[1]}
    result = understand.respond(library, router, route, sid, {"consent": ok})
    assert result["ok"] and router.kw["only_providers"] == frozenset({"groq"}) and router.kw["allow_fallback"] is False
    assert understand.respond(library, router, (None, None), sid, {"consent": ok})["error"] == "no_model"


def test_http_understand_preview_consent_and_saved(monkeypatch, tmp_path):
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer

    from sai.runtime import server as srv
    from sai.runtime.core import SaiCore
    from tests.knowledge.test_library_reorg import FakeRouter, _feed
    from tests.test_runtime_settings_002 import _post

    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id="workspace.local-default", persist_knowledge=True)
    cid = core.collections.create(core.workspace_id, "c")["id"]
    core.collections.add_file(cid, core.workspace_id, "books/handbook.md", _feed(DOC.encode("utf-8")))
    item = next(i for i in core.collections.inventory(cid, core.workspace_id)["items"] if i["status"] == "STAGED")
    sid = _sid(item)
    fake = Router()
    core.router = FakeRouter(lambda request: fake.generate_request(request).text)
    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    url = f"{base}/v1/library/sources/{sid}/understand"
    try:
        with urllib.request.urlopen(url, timeout=30) as resp:
            view = json.loads(resp.read())
        assert view["result"] is None and view["preview"]["provider"] == "fakeprov"
        assert _post(url, {})[0] == 400
        consent = {k: view["preview"][k] for k in ("purpose", "provider", "scope")}
        assert _post(url, {"consent": {**consent, "scope": "x"}})[0] == 409
        assert core.router.calls == []
        status, body = _post(url, {"consent": consent})
        assert status == 200 and body["ok"] and body["claims"]
        with urllib.request.urlopen(url, timeout=30) as resp:
            assert json.loads(resp.read())["result"]["stale"] is False
        assert _post(f"{base}/v1/library/sources/source.ingest.nope/understand", {"consent": consent})[0] == 404
    finally:
        httpd.shutdown()

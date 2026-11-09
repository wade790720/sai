"""SAI-353: rearrange one source into a refined document. Mock router only."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace

from sai.runtime import refine
from tests.knowledge.test_long_document_understanding import DOC as LONG
from tests.knowledge.test_source_revisions import _drop, _setup, _sid

SHORT = "\n\n".join([
    "# Note",
    "Alpha runs for 12 hours at 24 C.",
    "Beta follows Alpha when the kitchen is cool.",
    "Gamma is a leftover scrap that the editor may omit.",
])

LINE = re.compile(r"^\[(segment\.\d{4})[^\]]*\] (.*)$", re.M)


class Router:
    """Answers each refine window with one paragraph per non-heading segment."""

    def __init__(self, *, fail_part: int | None = None, bad_quote: bool = False,
                 bad_figure: bool = False, omit_last: bool = True) -> None:
        self.calls: list[str] = []
        self.fail_part = fail_part
        self.bad_quote = bad_quote
        self.bad_figure = bad_figure
        self.omit_last = omit_last
        self.providers = {"mock": SimpleNamespace(model="mock-a")}

    def generate_request(self, request, **kw):
        self.calls.append(request.prompt)
        self.kw = kw
        part = int(re.search(r"PART (\d+) OF", request.prompt).group(1)) - 1
        if part == self.fail_part:
            raise TimeoutError("provider timed out")
        paragraphs = []
        rows = LINE.findall(request.prompt)
        usable = [(sid, text) for sid, text in rows
                  if not text.startswith(("#", "##", "Day ", "Handbook", "Chapter", "Note"))]
        if self.omit_last and usable:
            usable = usable[:-1] if len(usable) > 1 else usable
        for sid, text in usable:
            quote = text[:60]
            claim = text
            if self.bad_quote:
                quote = "this quote is not in the source at all"
            if self.bad_figure:
                claim = text + " It took 99 hours."
            paragraphs.append({"text": claim, "citations": [{"segment_id": sid, "quote": quote}]})
        return SimpleNamespace(
            status="ok", text=json.dumps({"paragraphs": paragraphs}),
            provider=kw.get("provider", "mock"), model=kw.get("model") or "mock-a",
            usage={"input_tokens": 20, "output_tokens": 10},
        )


def _source(tmp_path: Path, text: str):
    library, service = _setup(tmp_path)
    item = _drop(service, {"notes/doc.md": text.encode("utf-8")})["notes/doc.md"]
    return library, service, _sid(item)


def _consent(library, router, sid: str, **extra):
    shown = refine.preview(library, router, ("mock", "mock-a"), sid)
    return {"consent": {
        "purpose": refine.PURPOSE,
        "provider": "mock",
        "model": "mock-a",
        "chain": shown["chain"] or ["mock-a"],
        "scope": shown["scope"],
        "windows": shown["windows"],
        "calls": shown["calls"],
        "sources": shown["sources"],
        **extra,
    }}


def test_short_document_rearranges_with_citations(tmp_path: Path):
    library, _service, sid = _source(tmp_path, SHORT)
    router = Router()
    result = refine.respond(library, router, ("mock", "mock-a"), sid, _consent(library, router, sid))
    assert result["ok"] and result["status"] == "SUCCEEDED"
    assert result["v"] == 1 and isinstance(result["sources"], list) and len(result["sources"]) == 1
    paras = result["body"]["paragraphs"]
    assert paras and all(re.search(r"\[\d+\]", p["text"]) for p in paras)
    assert result["references"] and all(r["n"] for r in result["references"])
    assert result["editor_notes"]["status"] == "empty"
    assert any("Gamma" in o["text"] for o in result["omitted"]) or not result["omitted"]
    saved = refine.saved(library, sid)
    assert saved and saved["id"] == result["id"] and saved["stale"] is False


def test_long_document_reads_every_window_and_stores_answers(tmp_path: Path):
    library, _service, sid = _source(tmp_path, LONG)
    router = Router()
    preview = refine.preview(library, router, ("mock", "mock-a"), sid)
    assert preview["windows"] >= 2 and preview["calls"] == preview["windows"]
    result = refine.respond(library, router, ("mock", "mock-a"), sid, _consent(library, router, sid))
    assert result["ok"]
    answers = [r for r in refine._rows(library) if r.get("type") == "answer" and not r.get("bad")]
    assert len(answers) == preview["windows"]
    assert result["counts"]["windows"] == preview["windows"]


def test_failed_citation_and_figure_keep_paragraph_as_insufficient(tmp_path: Path):
    library, _service, sid = _source(tmp_path, SHORT)
    bad_quote = refine.respond(
        library, Router(bad_quote=True, omit_last=False), ("mock", "mock-a"), sid,
        _consent(library, Router(), sid),
    )
    assert bad_quote["ok"]
    assert any(p["label"] == "INSUFFICIENT" for p in bad_quote["body"]["paragraphs"])

    library2, _s2, sid2 = _source(tmp_path / "fig", SHORT)
    bad_fig = refine.respond(
        library2, Router(bad_figure=True, omit_last=False), ("mock", "mock-a"), sid2,
        _consent(library2, Router(), sid2),
    )
    assert any(p["label"] == "INSUFFICIENT" for p in bad_fig["body"]["paragraphs"])


def test_partial_rerun_skips_answered_windows(tmp_path: Path):
    library, _service, sid = _source(tmp_path, LONG)
    flaky = Router(fail_part=0)
    first = refine.respond(library, flaky, ("mock", "mock-a"), sid, _consent(library, flaky, sid))
    assert first["partial"] and first["status"] == "PARTIAL"
    answered = {r.get("phase") for r in refine._rows(library) if r.get("type") == "answer" and not r.get("bad")}
    again = Router()
    before = len(again.calls)
    second = refine.respond(library, again, ("mock", "mock-a"), sid, _consent(library, again, sid))
    assert second["ok"] and not second.get("partial")
    # Only the failed window is resent; cached windows do not call the model.
    assert len(again.calls) == before + len(first["windows_failed"])
    assert all(phase.startswith("window:") for phase in answered)


def test_source_change_marks_stale_without_rewrite(tmp_path: Path):
    library, _service, sid = _source(tmp_path, SHORT)
    router = Router()
    first = refine.respond(library, router, ("mock", "mock-a"), sid, _consent(library, router, sid))
    path = refine.store_file(library)
    before = path.read_bytes()
    real_page = library.page

    def forged(source_id: str):
        page = real_page(source_id)
        return None if page is None else {**page, "content_hash": "deadbeef" * 8}

    library.page = forged  # type: ignore[method-assign]
    saved = refine.saved(library, sid)
    assert saved and saved["stale"] is True and saved["stale_reason"] == "source_changed"
    assert saved["id"] == first["id"]
    assert path.read_bytes() == before


def test_original_bytes_and_normalized_text_unchanged(tmp_path: Path):
    library, service, sid = _source(tmp_path, SHORT)
    page = library.page(sid)
    text_before = library._text(sid)
    run_id = sid.split("source.ingest.", 1)[-1]
    normalized = Path(service.staging_root) / run_id / "normalized.txt"
    assert normalized.is_file()
    norm_hash = hashlib.sha256(normalized.read_bytes()).hexdigest()
    blobs = sorted(Path(service.root, "blobs").rglob("*"))
    blob_files = [p for p in blobs if p.is_file()]
    assert blob_files
    blob_hashes = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in blob_files}
    router = Router()
    refine.respond(library, router, ("mock", "mock-a"), sid, _consent(library, router, sid))
    assert library._text(sid) == text_before
    assert hashlib.sha256(normalized.read_bytes()).hexdigest() == norm_hash
    assert {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in blob_files} == blob_hashes
    assert library.page(sid)["content_hash"] == page["content_hash"]


def test_consent_mismatch_on_changed_scope_or_chain(tmp_path: Path):
    library, _service, sid = _source(tmp_path, SHORT)
    router = Router()
    body = _consent(library, router, sid)
    body["consent"]["scope"] = "wrong"
    assert refine.respond(library, router, ("mock", "mock-a"), sid, body)["error"] == "consent_mismatch"
    body = _consent(library, router, sid)
    body["consent"]["chain"] = ["other-model"]
    assert refine.respond(library, router, ("mock", "mock-a"), sid, body)["error"] == "consent_mismatch"
    assert refine.respond(library, router, ("mock", "mock-a"), sid, {})["error"] == "consent_required"


def test_refined_is_not_written_as_knowledge(tmp_path: Path):
    library, _service, sid = _source(tmp_path, SHORT)
    router = Router()
    refine.respond(library, router, ("mock", "mock-a"), sid, _consent(library, router, sid))
    # The refine store is its own file; shelves and knowledge paths stay empty of refined rows.
    text = refine.store_file(library).read_text(encoding="utf-8")
    assert '"type": "result"' in text
    shelves = Path(library.file).read_text(encoding="utf-8")
    assert "ref_" not in shelves


def test_topic_counts_and_by_id(tmp_path: Path):
    library, service, sid = _source(tmp_path, SHORT)
    library.shelve(sid, domain="示範", topic="筆記", by="owner")
    router = Router()
    result = refine.respond(library, router, ("mock", "mock-a"), sid, _consent(library, router, sid))
    counts = refine.topic_counts(library)
    assert counts[("示範", "筆記")]["done"] == 1
    assert counts[("示範", "筆記")]["total"] >= 1
    found = refine.by_id(library, result["id"])
    assert found and found["id"] == result["id"]
    flags = refine.source_flags(library, [sid, "missing"])
    assert flags[sid]["id"] == result["id"] and flags["missing"] is None

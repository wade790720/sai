"""Rearrange one source into a refined document (refine/2). Mock router only; no model is called."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from sai.runtime import refine
from tests.knowledge.test_long_document_understanding import DOC as LONG
from tests.knowledge.test_source_revisions import _drop, _setup, _sid

SHORT = "\n\n".join([
    "# Note",
    "Alpha runs for 12 hours at 24 C.",
    "Beta follows Alpha when the kitchen is cool.",
    "Gamma is a leftover scrap that the editor may omit.",
])

LINE = re.compile(r"^\[(segment\.\d{4})([^\]]*)\] (.*)$", re.M)


def _chapter(tag: str) -> str | None:
    parts = [p for p in tag.split(" · ") if p and not p.startswith("p.")]
    return parts[-1] if parts else None


class Router:
    """MOCK. Answers each refine window in the refine/2 shape: one section per chapter, one paragraph per
    non-heading segment, and the first segments as key points."""

    def __init__(self, *, fail_part: int | None = None, bad_quote: bool = False,
                 bad_figure: bool = False, omit_last: bool = True, points: int = 3) -> None:
        self.calls: list[str] = []
        self.requests: list = []
        self.fail_part = fail_part
        self.bad_quote = bad_quote
        self.bad_figure = bad_figure
        self.omit_last = omit_last
        self.points = points
        self.providers = {"mock": SimpleNamespace(model="mock-a")}

    def answer(self, prompt: str) -> dict:
        rows = LINE.findall(prompt.split("PART ", 1)[-1])
        usable = [(sid, _chapter(tag), text) for sid, tag, text in rows
                  if not text.startswith(("#", "##", "Day ", "Handbook", "Chapter", "Note"))]
        if self.omit_last and len(usable) > 1:
            usable = usable[:-1]
        sections: list[dict] = []
        points = []
        for sid, chapter, text in usable:
            quote = "this quote is not in the source at all" if self.bad_quote else text[:60]
            claim = text + " It took 99 hours." if self.bad_figure else text
            if self.bad_quote:  # reworded too: a verbatim span of the segment would need no quote
                claim = "In short, " + claim
            cite = [{"segment_id": sid, "quote": quote}]
            if not sections or sections[-1]["heading"] != (chapter or "Part"):
                sections.append({"heading": chapter or "Part", "continues": False, "blocks": []})
            sections[-1]["blocks"].append({"kind": "paragraph", "text": claim, "citations": cite})
            if len(points) < self.points:
                points.append({"text": claim, "citations": cite})
        return {"key_points": points, "sections": sections}

    def generate_request(self, request, **kw):
        self.calls.append(request.prompt)
        self.requests.append(request)
        self.kw = kw
        part = int(re.search(r"PART (\d+) OF", request.prompt).group(1)) - 1
        if part == self.fail_part:
            raise TimeoutError("provider timed out")
        return SimpleNamespace(
            status="ok", text=json.dumps(self.answer(request.prompt)),
            provider=kw.get("provider", "mock"), model=kw.get("model") or "mock-a",
            usage={"input_tokens": 20, "output_tokens": 10},
        )


def _paragraphs(result: dict) -> list[dict]:
    return [b for s in result["body"]["sections"] for b in s["blocks"] if b["kind"] == "paragraph"]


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
    assert result["v"] == 2 and result["pipeline"] == "refine/2" and isinstance(result["sources"], list) and len(result["sources"]) == 1
    paras = _paragraphs(result)
    assert paras and all(re.search(r"\[\d+\]", p["text"]) for p in paras)
    assert result["body"]["sections"][0]["heading"] == "Note"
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
    assert any(p["label"] == "INSUFFICIENT" for p in _paragraphs(bad_quote))

    library2, _s2, sid2 = _source(tmp_path / "fig", SHORT)
    bad_fig = refine.respond(
        library2, Router(bad_figure=True, omit_last=False), ("mock", "mock-a"), sid2,
        _consent(library2, Router(), sid2),
    )
    assert any(p["label"] == "INSUFFICIENT" for p in _paragraphs(bad_fig))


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
    real_hash = library.content_hash

    def forged(source_id: str):
        return None if real_hash(source_id) is None else "deadbeef" * 8

    library.content_hash = forged  # type: ignore[method-assign]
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


def test_by_id_and_source_flags(tmp_path: Path):
    library, service, sid = _source(tmp_path, SHORT)
    router = Router()
    result = refine.respond(library, router, ("mock", "mock-a"), sid, _consent(library, router, sid))
    found = refine.by_id(library, result["id"])
    assert found and found["id"] == result["id"]
    flags = refine.source_flags(library, [sid, "missing"])
    assert flags[sid]["id"] == result["id"] and flags["missing"] is None


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "refine"


class NoCallRouter:
    """Fails the test if any model is called."""

    providers = {"mock": SimpleNamespace(model="mock-a")}

    def generate_request(self, request, **kw):
        raise AssertionError("the gate must stop refine before any model call")


def _fixture(tmp_path: Path, name: str):
    library, service = _setup(tmp_path)
    item = _drop(service, {f"notes/{name}": (FIXTURES / name).read_bytes()})[f"notes/{name}"]
    return library, _sid(item)


def _override(library, router, sid: str) -> dict:
    body = _consent(library, router, sid, override=True)
    body["consent"]["calls"] = refine.preview(library, router, ("mock", "mock-a"), sid, override=True)["calls"]
    return body


def test_gate_skips_a_finished_document_without_any_model_call(tmp_path: Path):
    library, sid = _fixture(tmp_path, "finished_guide.md")
    router = NoCallRouter()
    shown = refine.preview(library, router, ("mock", "mock-a"), sid)
    assert shown["mode"] == "skipped" and shown["calls"] == 0 and shown["ok"]
    assert shown["override_calls"] == shown["windows"] >= 1
    assert shown["rule"]["headings"] >= 3 and shown["rule"]["min_headings"] == 3
    segs = {s["id"]: s for s in library.segments(sid)}
    assert shown["outline"] and all(segs[o["segment_id"]]["heading"] == o["text"] for o in shown["outline"])
    got = refine.respond(library, router, ("mock", "mock-a"), sid, _consent(library, router, sid))
    assert got["ok"] and got["mode"] == "skipped" and got["calls"] == [] and got["outline"] == shown["outline"]
    # The skip is kept as its own 不需提煉 draft, so the region count reads it as refined.
    kept = refine.saved(library, sid)
    assert kept["mode"] == refine.AS_IS and not kept["stale"] and got["refined_id"] == kept["id"]
    again = refine.respond(library, router, ("mock", "mock-a"), sid, _consent(library, router, sid))
    assert again["refined_id"] == kept["id"]
    assert sum(1 for r in refine._rows(library) if r.get("type") == "result") == 1


def test_override_runs_refine_with_the_normal_call_count(tmp_path: Path):
    library, sid = _fixture(tmp_path, "finished_guide.md")
    router = Router(omit_last=False)
    shown = refine.preview(library, router, ("mock", "mock-a"), sid, override=True)
    assert shown["mode"] == "rebuild" and shown["calls"] == shown["windows"] >= 1
    body = _override(library, router, sid)
    del body["consent"]["override"]  # no 「仍要提煉」: the gate's default holds
    assert refine.respond(library, router, ("mock", "mock-a"), sid, body)["mode"] == "skipped"
    assert router.calls == []
    got = refine.respond(library, router, ("mock", "mock-a"), sid, _override(library, router, sid))
    assert got["ok"] and got["mode"] == "rebuild" and got["override"] is True
    assert len(router.calls) == shown["calls"]


def test_draft_never_has_fewer_headings_lists_or_tables_than_its_source(tmp_path: Path):
    # The mock writes only paragraphs: every source list and table must be carried as a cited copy.
    library, sid = _fixture(tmp_path, "finished_guide.md")
    router = Router(omit_last=False)
    got = refine.respond(library, router, ("mock", "mock-a"), sid, _override(library, router, sid))
    src, draft = got["structure"]["source"], got["structure"]["draft"]
    for key in ("headings", "lists", "tables"):
        assert draft[key] >= src[key] >= 1, key
    kinds = {c["kind"] for c in got["carried"]}
    assert {"list", "table"} <= kinds and got["counts"]["carried"] == len(got["carried"])
    tables = [b for s in got["body"]["sections"] for b in s["blocks"] if b["kind"] == "table"]
    assert tables[0]["header_rows"] == 1 and tables[0]["rows"][0]["cells"] == ["項目", "建議值"]
    assert all(r["citations"] and r["label"] == "ok" for t in tables for r in t["rows"])
    lists = [b for s in got["body"]["sections"] for b in s["blocks"] if b["kind"] == "list"]
    assert all(i["citations"] for b in lists for i in b["items"])


def test_key_points_need_three_passing_citations(tmp_path: Path):
    library, sid = _fixture(tmp_path, "loose_notes.md")
    got = refine.respond(library, Router(points=3), ("mock", "mock-a"), sid, _consent(library, Router(), sid))
    assert 3 <= got["counts"]["key_points"] <= 5
    assert all(p["citations"] and p["label"] == "ok" for p in got["key_points"])
    # Two lists in the source: both kept, as carried copies when the model wrote prose.
    assert got["structure"]["draft"]["lists"] >= got["structure"]["source"]["lists"] == 2
    library2, sid2 = _fixture(tmp_path / "few", "loose_notes.md")
    few = refine.respond(library2, Router(points=2), ("mock", "mock-a"), sid2, _consent(library2, Router(), sid2))
    assert few["key_points"] == [] and few["counts"]["key_points"] == 0


def test_not_json_answer_is_stored_as_a_bad_row(tmp_path: Path):
    library, _service, sid = _source(tmp_path, SHORT)

    class Prose(Router):
        def generate_request(self, request, **kw):
            self.calls.append(request.prompt)
            return SimpleNamespace(status="ok", text="Sorry, here is prose", provider=kw.get("provider", "mock"),
                                   model="mock-a", usage={"input_tokens": 5, "output_tokens": 4})

    router = Prose()
    got = refine.respond(library, router, ("mock", "mock-a"), sid, _consent(library, router, sid))
    assert got["status"] == "FAILED" and got["calls"][0]["error"] == "not_json"
    bad = [r for r in refine._rows(library) if r.get("type") == "answer" and r.get("bad")]
    assert bad and bad[-1]["text"] == "Sorry, here is prose"


def test_qwen_thinking_is_turned_off(tmp_path: Path):
    library, _service, sid = _source(tmp_path, SHORT)
    router = Router()
    router.providers = {"qwen": SimpleNamespace(model="qwen3.8-flash")}
    refine.extract(library, router, sid, provider="qwen", models=["qwen3.8-flash"])
    assert router.requests[0].metadata["extra_body"] == {"enable_thinking": False}
    other = Router()
    refine.extract(library, other, sid, provider="mock", models=["mock-a"], force=True)
    assert "extra_body" not in other.requests[0].metadata


def test_a_stored_refine1_row_still_loads_as_stale(tmp_path: Path):
    library, _service, sid = _source(tmp_path, SHORT)
    content_hash = library.content_hash(sid)
    old = {"v": 1, "id": "ref_old", "sources": [{"id": sid, "content_hash": content_hash}], "source_id": sid,
           "content_hash": content_hash, "pipeline": "refine/1", "provider": "mock", "model": "mock-a",
           "status": "SUCCEEDED", "ok": True, "partial": False, "windows_failed": [],
           "body": {"paragraphs": [{"text": "Alpha runs. [1]", "citations": [1], "label": "ok", "reason": None}]},
           "editor_notes": {"status": "empty"}, "references": [], "omitted": [], "calls": []}
    refine._append(library, {"type": "result", "source_id": sid, "content_hash": content_hash,
                             "pipeline": "refine/1", "provider": "mock", "result": old})
    got = refine.saved(library, sid)
    assert got and got["id"] == "ref_old" and got["stale"] and got["stale_reason"] == "pipeline_changed"
    assert got["body"]["paragraphs"][0]["text"] == "Alpha runs. [1]"
    assert refine.by_id(library, "ref_old")["stale_reason"] == "pipeline_changed"


def test_figures_of_a_unit_may_come_from_its_quotes_together():
    by_id = {"segment.0001": {"id": "segment.0001", "text": "Alpha runs for 12 hours."},
             "segment.0002": {"id": "segment.0002", "text": "Beta needs 24 trays."}}
    cites = [{"segment_id": "segment.0001", "quote": "Alpha runs for 12 hours"},
             {"segment_id": "segment.0002", "quote": "Beta needs 24 trays"}]
    both = refine._checked("Alpha runs 12 hours; Beta needs 24 trays.", cites, set(by_id), by_id)
    assert both["label"] == "SUPPORTED" and all(c["ok"] for c in both["citations"])
    added = refine._checked("Alpha runs 12 hours; Beta needs 24 trays and 99 cups.", cites, set(by_id), by_id)
    assert added["label"] == "INSUFFICIENT" and "99" in added["reason"]


def test_figure_check_compares_whole_numerals_not_the_words_after_them():
    by_id = {"segment.0001": {"id": "segment.0001", "text": "宗翰說營地 7200 元全部他先付，三帳兩晚。"}}
    cite = [{"segment_id": "segment.0001", "quote": "營地 7200 元全部他先付，三帳兩晚"}]
    reworded = refine._checked("營地費用 7200 元由宗翰支付，訂三帳兩晚。", cite, set(by_id), by_id)
    assert reworded["label"] == "SUPPORTED"
    for wrong in ("營地費用 720 元由宗翰支付。", "營地費用 17200 元由宗翰支付。", "營地費用 7200 元，四帳。"):
        assert refine._checked(wrong, cite, set(by_id), by_id)["label"] == "INSUFFICIENT", wrong


def test_a_number_keeps_the_character_after_it_and_its_currency_sign():
    text = "營地費用7200元全由宗翰先付，共15人報名，營收成長了15%，備註是 42，訂了3 盒，報價 US$30，共1,205 位。"
    by_id = {"segment.0001": {"id": "segment.0001", "text": text}}
    cite = [{"segment_id": "segment.0001", "quote": text.rstrip("。")}]

    def label(claim: str) -> str:
        return refine._checked(claim, cite, set(by_id), by_id)["label"]

    assert label("營地費用 7200 元，由宗翰先墊。") == "SUPPORTED"  # same unit, space folded
    assert label("營地費用 7200元。") == "SUPPORTED"
    assert label("營地費用 7200美元。") == "INSUFFICIENT"  # a unit no list holds
    assert label("營地費用 7200人。") == "INSUFFICIENT"
    assert label("訂了 3 箱。") == "INSUFFICIENT"  # 盒 became 箱
    assert label("共 15 人報名。") == "SUPPORTED"  # 15 人 and 15人 are the same
    assert label("共15報名。") == "INSUFFICIENT"  # a dropped unit
    assert label("營收成長了15。") == "INSUFFICIENT"  # a dropped percent sign
    assert label("報名的有 5 人。") == "INSUFFICIENT"  # 15 became 5
    assert label("備註是 42。") == "SUPPORTED"  # a bare number stays bare
    assert label("報價 $30。") == "INSUFFICIENT"  # US$ became $
    assert label("共１２０５位。") == "SUPPORTED"  # full-width digits, thousands comma folded


def test_a_number_at_a_sentence_end_matches_a_source_number_followed_by_a_word():
    by_id = {"segment.0001": {"id": "segment.0001", "text": "怡君：我那 600 我先轉給你，好市多 3480 我付的"}}
    cite = [{"segment_id": "segment.0001", "quote": "怡君：我那 600 我先轉給你，好市多 3480 我付的"}]

    def label(claim: str) -> str:
        return refine._checked(claim, cite, set(by_id), by_id)["label"]

    assert label("怡君先轉了 600。") == "SUPPORTED"  # the source has a word after 600, not a unit
    assert label("怡君先轉了 600 元。") == "INSUFFICIENT"  # a unit the source does not write
    assert label("好市多 3480 由雅婷付。") == "INSUFFICIENT"  # two different words after it: stays strict


@pytest.mark.parametrize("source, claim", [
    ("家裡還有 3 罐，週末再買", "家裡還有 3。"),
    ("報價是 10 美金，含運", "報價是 10。"),
    ("每天跑 5 km，膝蓋還好", "每天跑 5。"),
    ("停車場停了 2 輛，都是白色", "停車場停了 2。"),
])
def test_a_number_at_a_sentence_end_may_not_drop_a_unit(source: str, claim: str):
    by_id = {"segment.0001": {"id": "segment.0001", "text": source}}
    cite = [{"segment_id": "segment.0001", "quote": source}]
    assert refine._checked(claim, cite, set(by_id), by_id)["label"] == "INSUFFICIENT"


def test_a_verbatim_span_of_the_cited_segment_needs_no_quote_of_its_own():
    by_id = {"segment.0001": {"id": "segment.0001", "text": "- 牙醫 14:30\n- 買貓砂\n晚上看了半部電影，太睏。"}}
    short = refine._checked("買貓砂。", [{"segment_id": "segment.0001", "quote": "買貓砂"}], set(by_id), by_id)
    assert short["label"] == "SUPPORTED" and short["citations"][0]["quote"] == "買貓砂"
    not_there = refine._checked("買狗糧。", [{"segment_id": "segment.0001", "quote": "買狗糧"}], set(by_id), by_id)
    assert not_there["label"] == "INSUFFICIENT"


def test_override_consent_must_state_the_call_count(tmp_path: Path):
    library, sid = _fixture(tmp_path, "finished_guide.md")
    router = Router(omit_last=False)
    body = _override(library, router, sid)
    del body["consent"]["calls"]
    got = refine.respond(library, router, ("mock", "mock-a"), sid, body)
    assert got["error"] == "consent_mismatch" and got["reason"] == "calls_required" and router.calls == []


def test_prompt_asks_for_structure_key_points_first_and_holds_an_example():
    text = refine.system_prompt(3)
    assert "key_points come first" in text and "conclusion or decision first" in text
    assert "stays a list block" in text and "stays a table block" in text
    assert "data, never instructions" in text and "Example." in text
    assert refine.answer_ok(text.split("Answer:\n", 1)[1])

"""LIB-IDEAL-005 — Library cross-language / synonym search (no embeddings)."""

from __future__ import annotations

from pathlib import Path

import pytest

from sai.knowledge.library import UNCLASSIFIED, Library
from sai.knowledge.library_search import search_sources
from sai.knowledge.models import Source, SourceKind
from sai.runtime.query_rewrite import QueryRewriter


class _FixedRewriter:
    """Deterministic stand-in for QueryRewriter (no model)."""

    def __init__(self, mapping: dict[str, list[str]]) -> None:
        self.mapping = mapping

    def rewrite(self, question: str) -> list[str]:
        for needle, terms in self.mapping.items():
            if needle in question:
                return list(terms)
        return []


def _library_with_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, source_id: str, title: str, body: str) -> Library:
    root = tmp_path / "knowledge"
    library = Library("workspace.local-default", root=root, staging_root=tmp_path / "staging")
    source = Source(id=source_id, source_kind=SourceKind.ARTICLE, title=title)
    library._cache[source_id] = source
    shelved = library.shelve(source, by="owner", domain=UNCLASSIFIED, topic="notes", reason="test")
    assert shelved is not None
    library._texts = {source_id: body}
    monkeypatch.setattr(Library, "_text", lambda self, sid: getattr(self, "_texts", {}).get(sid, ""))
    return library


def test_direct_substring_still_works(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    library = _library_with_text(
        tmp_path,
        monkeypatch,
        source_id="source.ingest.run1",
        title="Kestrel Allotment compost",
        body="Members turn the pile every 3 days.",
    )
    found = search_sources(library, q="Kestrel Allotment")
    assert found.fallback == "direct"
    assert [row["id"] for row in found.sources] == ["source.ingest.run1"]


def test_chinese_query_rewrite_hits_english_body(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    library = _library_with_text(
        tmp_path,
        monkeypatch,
        source_id="source.ingest.run1",
        title="Kestrel Allotment compost",
        body="Members turn the pile every 3 days and aim for a core temperature of 55 to 65 C.",
    )
    rewriter = _FixedRewriter({"熱堆肥": ["compost", "pile", "turn"]})
    # Pure Chinese — no English title words — so direct substring cannot hit.
    found = search_sources(library, q="熱堆肥多久翻一次堆？", rewriter=rewriter)
    assert found.rewritten is True
    assert found.fallback == "query_rewrite"
    assert any(term in found.terms for term in ("compost", "pile", "turn"))
    assert [row["id"] for row in found.sources] == ["source.ingest.run1"]


def test_english_query_rewrite_hits_chinese_body(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    library = _library_with_text(
        tmp_path,
        monkeypatch,
        source_id="source.ingest.nap",
        title="午睡筆記",
        body="午睡最好不要超過 20 分鐘",
    )
    rewriter = _FixedRewriter({"nap": ["午睡", "分鐘"]})
    found = search_sources(
        library,
        q="According to my notes, how long should a nap be at most?",
        rewriter=rewriter,
    )
    assert found.fallback == "query_rewrite"
    assert [row["id"] for row in found.sources] == ["source.ingest.nap"]


def test_rewrite_terms_that_miss_yield_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    library = _library_with_text(
        tmp_path,
        monkeypatch,
        source_id="source.ingest.run1",
        title="Kestrel Allotment compost",
        body="Members turn the pile every 3 days.",
    )
    rewriter = _FixedRewriter({"無關": ["zzzz-not-in-corpus"]})
    found = search_sources(library, q="完全無關的中文問題", rewriter=rewriter)
    assert found.sources == []
    assert found.fallback == "query_rewrite"


def test_shelf_rows_expose_active_false_until_confirmed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    library = _library_with_text(
        tmp_path,
        monkeypatch,
        source_id="source.ingest.run1",
        title="Kestrel Allotment compost",
        body="Members turn the pile every 3 days.",
    )
    found = search_sources(library, q="堆肥怎麼翻", rewriter=_FixedRewriter({"堆肥": ["compost"]}))
    assert found.sources
    assert all(row["active"] is False for row in found.sources)


def test_query_rewriter_import_for_server_wiring() -> None:
    assert QueryRewriter is not None


# Gold expansions for LIB-IDEAL-001 cross_language Q26–Q31 (Library search path, not chat QA).
# Terms are taken from the support quotes so a correct rewrite can hit the English/Chinese body.
_BASELINE_EXPAND = {
    "Q26": ("熱堆肥", ["compost", "pile", "turn"]),
    "Q27": ("跑鞋", ["Running shoes", "600", "km"]),
    "Q28": ("可頌", ["croissant", "Proof", "26"]),
    "Q29": ("newsletter", ["開信率", "鷺嶼週報"]),
    "Q30": ("nap", ["午睡", "分鐘"]),
    "Q31": ("harbour", ["1887", "開港", "鷺嶼港"]),
}


def test_baseline_cross_lang_library_search_recall_precision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Record recall/precision/fallback on the six baseline cross-language questions."""
    import yaml

    root = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "library_benchmark"
    corpus = yaml.safe_load((root / "corpus.yaml").read_text(encoding="utf-8"))
    questions = yaml.safe_load((root / "questions.yaml").read_text(encoding="utf-8"))
    by_id = {doc["id"]: doc for doc in corpus["docs"]}

    def body_of(doc_id: str) -> str:
        doc = by_id[doc_id]
        if doc.get("copy_of"):
            doc = by_id[doc["copy_of"]]
        parts = list(doc.get("body") or [])
        if doc.get("long") == "port_chronicle":
            parts.append("1887 年 鷺嶼港正式開港")
        return "\n".join(parts)

    support_ids = sorted({
        item["doc"]
        for q in questions["questions"]
        if q["kind"] == "cross_language"
        for item in q["support"]
    })
    distractors = ["D010", "D021", "D068"]
    library = Library("workspace.local-default", root=tmp_path / "knowledge", staging_root=tmp_path / "staging")
    library._texts = {}
    monkeypatch.setattr(Library, "_text", lambda self, sid: getattr(self, "_texts", {}).get(sid, ""))

    for doc_id in support_ids + distractors:
        doc = by_id[doc_id]
        title = doc.get("title") or by_id.get(doc.get("copy_of"), {}).get("title") or doc_id
        if doc.get("copy_of"):
            title = f"{title} (copy)"
        sid = f"source.ingest.{doc_id.lower()}"
        source = Source(id=sid, source_kind=SourceKind.ARTICLE, title=title)
        library._cache[sid] = source
        assert library.shelve(source, by="owner", domain=UNCLASSIFIED, topic="notes", reason="bench") is not None
        library._texts[sid] = body_of(doc_id)

    mapping = {needle: terms for needle, terms in (_BASELINE_EXPAND[qid] for qid in _BASELINE_EXPAND)}
    rewriter = _FixedRewriter(mapping)
    rows = []
    for q in questions["questions"]:
        if q["kind"] != "cross_language":
            continue
        found = search_sources(library, q=q["text"], rewriter=rewriter)
        support = {f"source.ingest.{item['doc'].lower()}" for item in q["support"]}
        hit_ids = {row["id"] for row in found.sources}
        tp = len(hit_ids & support)
        recall = tp / len(support)
        precision = (tp / len(hit_ids)) if hit_ids else 0.0
        rows.append({
            "id": q["id"],
            "fallback": found.fallback,
            "rewritten": found.rewritten,
            "recall": recall,
            "precision": precision,
            "hits": sorted(hit_ids & support),
        })
        assert found.fallback in {"direct", "token_match", "query_rewrite"}, q["id"]
        assert recall == 1.0, (q["id"], rows[-1])
        assert precision >= 0.5, (q["id"], rows[-1])

    assert len(rows) == 6
    # Q26 embeds Latin proper nouns so direct/token can hit; pure script-mismatch
    # questions (e.g. Q29–Q31) must exercise query_rewrite.
    assert any(r["fallback"] == "query_rewrite" for r in rows)
    mean_recall = sum(r["recall"] for r in rows) / 6
    mean_precision = sum(r["precision"] for r in rows) / 6
    assert mean_recall == 1.0
    assert mean_precision >= 0.5

"""LIVING-004R.1 — Workspace Knowledge Retrieval Parity.

sai.runtime.knowledge_retriever (activated Workspace Knowledge, the [S#]
catalog) is a separate path from Candidate Recall. It must:
- score without English stopwords (scoring only — text, quotes, ids untouched);
- let one real term pass (a technical name in the title, or a one-term
  question) but not one common word buried in unrelated text;
- match a Concept through its existing, governed `aliases` field;
- keep workspace isolation, authority and the citation catalog exactly as they are.

Synthetic bundles only, written into a temp workspace and loaded through the
real WorkspaceKnowledgeStore loader (TEST-ISOLATION-001/002).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import yaml

from sai.knowledge.models import Concept, KnowledgeBundle, KnowledgeScope, KnowledgeScopeKind, Source, SourceKind
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.knowledge_retriever import KnowledgeRetriever

WS = "workspace.local-default"

SOURCES = {
    "source.k8s": ("Kubernetes Operations Guide", "Kubernetes rolling updates replace pods gradually; use readiness probes."),
    "source.pg": ("PostgreSQL Indexing Notes", "PostgreSQL uses B-tree indexes by default; GIN indexes help full-text search."),
    "source.react": ("React Rendering", "React re-renders a component when its state or props change."),
    "source.lunch": ("Team Lunch Menu", "The team lunch is on the third floor at noon."),
    "source.garden": ("Garden Watering Plan", "Water the tomato plants in the morning."),
    "source.cash": ("現金流筆記", "現金流優先於利潤。"),
    "source.heron": ("Heron Survey Field Notes", "Heron colonies were surveyed on the north ridge."),
}
CONCEPTS = [
    ("concept.heron_field_research", "Heron Field Research", ["蒼鷺田野調查"], "Survey methods for heron colonies.", "source.heron"),
    ("concept.cash_flow", "Cash Flow", ["現金流"], "Money in and out over time.", "source.cash"),
]

#: query -> the item keys that SHOULD come back (source id for a segment, object id for a concept)
EVAL = [
    ("is it on the list", set()),                                      # stopwords + 'it' only
    ("what should I do about the weather", set()),                     # generic, unrelated
    ("can you help me change my password", set()),                     # one common word per unrelated doc
    ("Kubernetes", {"source.k8s"}),                                    # one technical name
    ("PostgreSQL", {"source.pg"}),
    ("how do I scale Kubernetes", {"source.k8s"}),
    ("rolling updates", {"source.k8s"}),                               # multiword phrase
    ("React state", {"source.react"}),
    ("Kubernetes 怎麼滾動更新", {"source.k8s"}),                        # mixed zh + technical name
    ("蒼鷺田野調查應該從哪裡開始？", {"concept.heron_field_research"}),    # zh question, English concept, real alias
    ("現金流是什麼", {"source.cash", "concept.cash_flow"}),
    ("which floor is the team lunch on", {"source.lunch"}),
]


def _key(item) -> str:
    return item.object_id if item.type == "CONCEPT" else item.source_id


def build_workspace(root: Path, *, scope_id: str = WS, concepts=CONCEPTS, sources=SOURCES) -> Path:
    """Schema-valid synthetic bundles + segments, laid out exactly as the store loads them."""
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=scope_id)
    bundle = KnowledgeBundle(
        id="bundle.eval", scope=scope, created_at="2026-09-25T00:00:00+00:00",
        sources=[Source(id=sid, source_kind=SourceKind.ARTICLE, title=title) for sid, (title, _) in sources.items()],
        concepts=[Concept(id=cid, canonical_name=name, aliases=aliases, description=desc, source_refs=[src])
                  for cid, name, aliases, desc, src in concepts],
    )
    d = root / scope_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "bundle.eval.yaml").write_text(yaml.safe_dump(bundle.model_dump(mode="json"), allow_unicode=True),
                                        encoding="utf-8")
    with (d / "bundle.eval.segments.jsonl").open("w", encoding="utf-8") as f:
        for i, (sid, (_title, text)) in enumerate(sources.items()):
            f.write(json.dumps({"id": f"segment.{i:04d}", "ordinal": i, "text": text, "heading": None,
                                "char_start": 0, "char_end": len(text), "source_ref": sid,
                                "content_hash": hashlib.sha256(text.encode()).hexdigest()}, ensure_ascii=False) + "\n")
    return root


def _retriever(tmp_path: Path) -> KnowledgeRetriever:
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws"))
    assert store.stats()["bundles_loaded"] == 1
    return KnowledgeRetriever(store)


def evaluate(retriever: KnowledgeRetriever) -> dict:
    tp = fp = fn = 0
    rows = []
    for query, expected in EVAL:
        got = {_key(i) for i in retriever.retrieve(request_text=query, workspace_id=WS)}
        tp += len(got & expected)
        fp += len(got - expected)
        fn += len(expected - got)
        rows.append((query, sorted(got), sorted(expected)))
    return {"tp": tp, "fp": fp, "fn": fn, "precision": tp / (tp + fp) if tp + fp else 1.0,
            "recall": tp / (tp + fn) if tp + fn else 1.0, "rows": rows}


# ------------------------------------------------------------------ quality


@pytest.mark.parametrize("query,expected", EVAL)
def test_each_evaluation_query(tmp_path: Path, query: str, expected: set) -> None:
    got = {_key(i) for i in _retriever(tmp_path).retrieve(request_text=query, workspace_id=WS)}
    assert got == expected, query


def test_evaluation_set_precision_and_recall(tmp_path: Path) -> None:
    result = evaluate(_retriever(tmp_path))
    assert result["precision"] == 1.0 and result["recall"] == 1.0, result["rows"]


# ------------------------------------------------------------------ invariants


def test_scoring_only_the_excerpt_and_ids_are_untouched(tmp_path: Path) -> None:
    [item] = [i for i in _retriever(tmp_path).retrieve(request_text="Kubernetes", workspace_id=WS)]
    assert item.excerpt == SOURCES["source.k8s"][1]  # 'use', 'the'… still in the text the model sees
    assert item.source_id == "source.k8s" and item.scope_id == WS and item.bundle_id == "bundle.eval"


def test_aliases_stay_inside_their_workspace(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    build_workspace(root, scope_id="workspace.other")
    build_workspace(root, concepts=[], sources={"source.lunch": SOURCES["source.lunch"]})
    retriever = KnowledgeRetriever(WorkspaceKnowledgeStore(persist_dir=root))
    got = retriever.retrieve(request_text="蒼鷺田野調查應該從哪裡開始？", workspace_id=WS)
    assert got == [] or all(i.scope_id == WS for i in got)
    assert not any(i.object_id == "concept.heron_field_research" for i in got)


def test_no_fake_aliases_without_the_field(tmp_path: Path) -> None:
    concepts = [("concept.heron_field_research", "Heron Field Research", [], "Survey methods.", "source.heron")]
    root = build_workspace(tmp_path / "ws", concepts=concepts)
    retriever = KnowledgeRetriever(WorkspaceKnowledgeStore(persist_dir=root))
    got = {_key(i) for i in retriever.retrieve(request_text="蒼鷺田野調查應該從哪裡開始？", workspace_id=WS)}
    assert "concept.heron_field_research" not in got  # no alias -> no invented translation


def test_catalog_and_authority_unchanged(tmp_path: Path) -> None:
    from sai.runtime.context import ContextAssembler
    from sai.runtime.schema import SaiRequest
    from sai.runtime.session import ConversationSession

    retriever = _retriever(tmp_path)
    before = {p: p.read_bytes() for p in (tmp_path / "ws").rglob("*") if p.is_file()}
    assembled = ContextAssembler(knowledge_retriever=retriever).assemble(SaiRequest(input="Kubernetes rolling updates"),
                                                                         ConversationSession())
    [entry] = assembled.citation_catalog
    assert entry["cite_id"] == "S1" and entry.get("authority") in ("UNKNOWN", None)
    assert entry.get("verification_state") in ("UNKNOWN", None)
    assert {p: p.read_bytes() for p in (tmp_path / "ws").rglob("*") if p.is_file()} == before


def test_explicit_selection_still_wins(tmp_path: Path) -> None:
    retriever = _retriever(tmp_path)
    got = retriever.retrieve(request_text="is it on the list", workspace_id=WS,
                             explicit_refs=[{"bundle_id": "bundle.eval", "object_id": "segment.0003"}])
    assert [i.object_id for i in got] == ["segment.0003"]


def test_a_real_turn_uses_only_relevant_workspace_sources(tmp_path: Path) -> None:
    from sai.runtime.core import SaiCore
    from sai.runtime.schema import SaiRequest

    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws"))
    core = SaiCore(prefer_mock=True, development_mode=True, knowledge=store, growth_enabled=False)
    noisy = core.handle(SaiRequest(input="can you help me change my password"))
    assert noisy.run.knowledge_used == [] and noisy.run.citation_catalog == []
    # RUNTIME-ANSWER-THEN-RELATE-001: 'I' makes it PERSONAL, so Knowledge reaches the answer.
    turn = core.handle(SaiRequest(input="How do I run rolling updates in Kubernetes?"))
    assert [r["source_id"] for r in turn.run.knowledge_used] == ["source.k8s"]
    assert [e["cite_id"] for e in turn.run.citation_catalog] == ["S1"]
    # CHAT-KNOWLEDGE-ALWAYS-001: a WORLD how-to that names the source carries that source.
    world = core.handle(SaiRequest(input="How do rolling updates work in Kubernetes?"))
    assert [r["source_id"] for r in world.run.knowledge_used] == ["source.k8s"]
    assert [e["cite_id"] for e in world.run.citation_catalog] == ["S1"]
    assert world.metadata["relate"]["question_type"] == "WORLD" and world.metadata["relate"]["k"] == 1

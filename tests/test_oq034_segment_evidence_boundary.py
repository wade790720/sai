"""OQ-034.3 — Segment Evidence Boundary.

An alias hit may discover a Source; it does not make every segment of that
Source support the question, the answer, or new Knowledge. A segment that is
retrieved only because its Source's alias matched (no lexical signal of its
own) stays in the answer's context and citation catalog, but is not material
that post-turn growth may ground a SOURCE_GROUNDED item in. A segment with its
own lexical match keeps being material. Synthetic Workspace, no network."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml

from sai.cognition.growth_engine import GrowthInput, GrowthOrigin
from sai.knowledge.models import KnowledgeBundle, KnowledgeScope, KnowledgeScopeKind, Source, SourceKind
from sai.knowledge.source_alias import HUMAN_SUPPLIED, SourceAliasStore
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.context import ContextAssembler
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from tests.test_living_003 import concept, engine_for, proposal, service

WS = "workspace.local-default"
SEGMENTS = [
    "Heron colonies were surveyed on the north ridge.",  # the one the survey is about
    "The office printer toner is replaced every month.",  # unrelated
    "Parking permits renew each spring.",  # unrelated
    "The guest Wi-Fi password rotates weekly.",  # unrelated
]
ALIAS_ONLY = "蒼鷺調查的重點是什麼"  # zh: shares no word with the English text
# Own words of segment 0 only — none of the Source title's words, so the
# Source-title hit (a separate, older path, see OQ-034) stays out of the probe.
WITH_OWN_MATCH = "蒼鷺調查 colonies north ridge"
LEXICAL = "colonies north ridge"


def _workspace(root: Path) -> Path:
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)
    bundle = KnowledgeBundle(id="bundle.seg", scope=scope, created_at="2026-10-01T00:00:00+00:00",
                             sources=[Source(id="source.heron", source_kind=SourceKind.ARTICLE,
                                             title="Heron Survey Field Notes")])
    d = root / WS
    d.mkdir(parents=True, exist_ok=True)
    (d / "bundle.seg.yaml").write_text(yaml.safe_dump(bundle.model_dump(mode="json"), allow_unicode=True), "utf-8")
    with (d / "bundle.seg.segments.jsonl").open("w", encoding="utf-8") as f:
        for i, text in enumerate(SEGMENTS):
            f.write(json.dumps({"id": f"segment.{i:04d}", "ordinal": i, "text": text, "heading": None,
                                "char_start": 0, "char_end": len(text), "source_ref": "source.heron",
                                "content_hash": hashlib.sha256(text.encode()).hexdigest()}) + "\n")
    return root


def _retriever(tmp_path: Path, *, alias: bool = True) -> KnowledgeRetriever:
    aliases = SourceAliasStore(persist=False)
    if alias:
        aliases.add(workspace_id=WS, source_id="source.heron", alias="蒼鷺調查", actor="owner",
                    supplied_by=HUMAN_SUPPLIED)
    return KnowledgeRetriever(WorkspaceKnowledgeStore(persist_dir=_workspace(tmp_path / "ws")), aliases=aliases)


def _basis(retriever: KnowledgeRetriever, text: str) -> list[dict]:
    return ContextAssembler(knowledge_retriever=retriever, workspace_id=WS).assemble(
        SaiRequest(input=text), ConversationSession()).knowledge_basis


def _grow(tmp_path: Path, basis: list[dict], support: str, name: str) -> dict:
    mats = service(tmp_path / "svc", proposal()).source_material(basis)
    engine, _ = engine_for(tmp_path / "eng", proposal(concepts=[concept(
        name, origin="SOURCE_GROUNDED", material="source.heron", description=support, support=support)]))
    out = engine.grow(GrowthInput(origin=GrowthOrigin.CONVERSATION, reference="thr", run_id="run_1",
                                  text="USER: q\n\nSAI: a [1]",
                                  metadata={"source_material": [m.to_dict() for m in mats]}))
    return out.created[0].provenance


def test_alias_only_segment_cannot_ground_growth(tmp_path: Path) -> None:
    """Negative: the question is about the heron survey; a real quote from an
    unrelated segment of the same Source must not become source evidence."""
    basis = _basis(_retriever(tmp_path), ALIAS_ONLY)
    assert len(basis) == 4  # the alias discovered the Source: every segment reached the answer
    prov = _grow(tmp_path, basis, "printer toner is replaced every month", "Printer Toner Policy")
    assert prov["origin"] == "ASSISTANT_INFERENCE"
    # nor the relevant-looking one: with no lexical signal, alias-only cannot tell them apart
    prov = _grow(tmp_path / "b", basis, "Heron colonies were surveyed on the north ridge", "Heron Survey")
    assert prov["origin"] == "ASSISTANT_INFERENCE"


def test_alias_hit_still_discovers_every_segment_for_the_answer(tmp_path: Path) -> None:
    retriever = _retriever(tmp_path)
    items = retriever.retrieve(request_text=ALIAS_ONLY, workspace_id=WS)
    assert sorted(i.object_id for i in items) == [f"segment.{i:04d}" for i in range(4)]
    assert all(i.alias_only for i in items)
    assembled = ContextAssembler(knowledge_retriever=retriever, workspace_id=WS).assemble(
        SaiRequest(input=ALIAS_ONLY), ConversationSession())
    assert len(assembled.citation_catalog) == 4  # discovery and citation membership unchanged
    assert "printer toner" in assembled.prompt
    assert _retriever(tmp_path / "b", alias=False).retrieve(request_text=ALIAS_ONLY, workspace_id=WS) == []


def test_segment_with_its_own_match_still_grounds(tmp_path: Path) -> None:
    retriever = _retriever(tmp_path)
    items = {i.object_id: i for i in retriever.retrieve(request_text=WITH_OWN_MATCH, workspace_id=WS)}
    assert not items["segment.0000"].alias_only and items["segment.0001"].alias_only
    basis = _basis(retriever, WITH_OWN_MATCH)
    prov = _grow(tmp_path, basis, "Heron colonies were surveyed on the north ridge", "Heron Survey")
    assert prov["origin"] == "SOURCE_GROUNDED" and prov["source_refs"] == ["source.heron"]
    prov = _grow(tmp_path / "b", basis, "printer toner is replaced every month", "Printer Toner Policy")
    assert prov["origin"] == "ASSISTANT_INFERENCE"


def test_without_alias_lexical_retrieval_is_unchanged(tmp_path: Path) -> None:
    retriever = _retriever(tmp_path, alias=False)
    items = retriever.retrieve(request_text=LEXICAL, workspace_id=WS)
    assert [i.object_id for i in items] == ["segment.0000"] and not items[0].alias_only
    prov = _grow(tmp_path, _basis(retriever, LEXICAL),
                 "Heron colonies were surveyed on the north ridge", "Heron Survey")
    assert prov["origin"] == "SOURCE_GROUNDED"

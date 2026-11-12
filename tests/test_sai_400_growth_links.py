"""Growth writes links to concepts the extractor was shown.

The extractor is told the allowed relation types, and a relation endpoint that
names an existing concept (by name, alias or the listed label) resolves to that
concept's id. The name table is the same `existing` list the prompt shows.

Synthetic data only, in the per-test SAI_ROOT sandbox (tests/conftest.py).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sai.cognition.candidates import KnowledgeCandidateStore
from sai.cognition.growth_engine import (
    GrowthInput,
    GrowthOrigin,
    build_extraction_prompt,
    extraction_system_prompt,
)
from sai.knowledge.models import RelationType
from tests.test_k003b_use_existing import _engine, _seed, _store
from tests.test_living_003 import concept, conversation, proposal, service

NEW = "Time-Pressure Narrowing"


def _row(cand) -> dict:
    """An existing-context row as GrowthService.existing_context builds it."""
    return {"id": cand.id, "label": f"{cand.title} ({cand.status})", "name": cand.title,
            "aliases": list(cand.payload.get("aliases") or [])}


def _seed_with_alias(tmp_path: Path, store: KnowledgeCandidateStore):
    payload = proposal(concepts=[concept("Attention Narrowing", aliases=["Tunnel Vision"])])
    [cand] = _engine(tmp_path, payload, store).grow(conversation()).created
    return cand


def _link(source: str, *, rtype: str = "SPECIALIZES", **over) -> dict:
    row = {"source": source, "target": NEW, "relation_type": rtype,
           "origin": "USER_STATEMENT", "rationale": "x"}
    row.update(over)
    return row


def _grow(tmp_path: Path, store: KnowledgeCandidateStore, relation: dict, existing: list[dict],
          growth_input: GrowthInput | None = None):
    payload = proposal(concepts=[concept(NEW)], relations=[relation])
    return _engine(tmp_path, payload, store).grow(growth_input or conversation(), existing=existing)


def test_the_prompt_lists_every_relation_type() -> None:
    prompt = extraction_system_prompt()
    for rtype in RelationType:
        assert rtype.value in prompt, rtype


@pytest.mark.parametrize("ref", ["Attention Narrowing", "tunnel vision", "Attention Narrowing (CANDIDATE)"])
def test_an_existing_concept_named_by_name_alias_or_label_resolves(tmp_path: Path, ref: str) -> None:
    store = _store(tmp_path)
    seed = _seed(tmp_path, store, "Attention Narrowing")
    store = _store(tmp_path)
    seed = store.get(seed.id)
    seed.payload["aliases"] = ["Tunnel Vision"]
    outcome = _grow(tmp_path, store, _link(ref), [_row(seed)])
    assert outcome.rejected == []
    assert outcome.delta.relations_added == 1
    [relation] = [c for c in outcome.created if c.kind.value == "RELATION"]
    assert seed.id in {relation.payload.get("source_ref"), relation.payload.get("source")} or \
        seed.payload["id"] in str(relation.payload)


def test_a_name_that_matches_two_existing_concepts_is_rejected(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a = _seed(tmp_path, store, "Attention Narrowing")
    b = _seed(tmp_path, store, "Focus")
    rows = [_row(a), {**_row(b), "aliases": ["Attention Narrowing"]}]
    outcome = _grow(tmp_path, store, _link("Attention Narrowing"), rows)
    assert outcome.delta.relations_added == 0
    [reason] = [r["reason"] for r in outcome.rejected if r["kind"] == "relation"]
    assert "ambiguous" in reason and a.id in reason and b.id in reason


def test_a_name_the_extractor_was_not_shown_still_fails(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _seed(tmp_path, store, "Attention Narrowing")
    outcome = _grow(tmp_path, store, _link("Attention Narrowing"), [])
    assert outcome.delta.relations_added == 0
    assert "does not exist" in outcome.rejected[0]["reason"]


def test_an_unknown_relation_type_is_still_rejected(tmp_path: Path) -> None:
    store = _store(tmp_path)
    seed = _seed(tmp_path, store, "Attention Narrowing")
    outcome = _grow(tmp_path, store, _link(seed.id, rtype="CAUSES"), [_row(seed)])
    assert outcome.delta.relations_added == 0
    assert "unknown relation_type" in outcome.rejected[0]["reason"]


def test_a_relation_without_its_quote_in_the_source_is_still_rejected(tmp_path: Path) -> None:
    store = _store(tmp_path)
    seed = _seed(tmp_path, store, "Attention Narrowing")
    source = GrowthInput(origin=GrowthOrigin.ACTIVATED_SOURCE, text="Stress narrows attention.",
                         reference="src_1", run_id="run_1", source_ref="corpus:s1")
    relation = _link("Attention Narrowing", origin="SOURCE_GROUNDED", support="a sentence nobody wrote")
    outcome = _grow(tmp_path, store, relation, [_row(seed)], growth_input=source)
    assert outcome.delta.relations_added == 0
    assert {"kind": "relation", "reason": "quote is not in the segment"} in outcome.rejected


def test_existing_context_carries_name_and_aliases_and_the_prompt_shows_aliases(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal())
    _seed_with_alias(tmp_path, svc.candidates)
    [row] = [r for r in svc.existing_context("attention narrowing") if r["name"] == "Attention Narrowing"]
    assert row["aliases"] == ["Tunnel Vision"]
    assert "Tunnel Vision" in build_extraction_prompt(conversation(), [row])

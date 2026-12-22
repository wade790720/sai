from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from sai.knowledge import (
    KnowledgeLoadError,
    load_knowledge_bundle,
    loader,
)
from sai.knowledge.loader import dump_knowledge_bundle, parse_knowledge_dict
from sai.knowledge.models import (
    HypothesisStatus,
    KnowledgeObjectType,
    RelationStatus,
    RelationType,
    SourceKind,
)
from sai.paths import get_sai_root

EXAMPLE = (
    get_sai_root() / "data" / "knowledge" / "examples" / "psych_marketing_v01.yaml"
)


def _raw_example() -> dict:
    return yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))


def test_valid_bundle_parses():
    bundle = load_knowledge_bundle(EXAMPLE)
    assert bundle.id == "bundle.psych_marketing_v01"
    assert len(bundle.sources) >= 5
    assert len(bundle.concepts) == 4
    assert any(s.source_kind == SourceKind.PERSONAL_OBSERVATION for s in bundle.sources)
    assert any(c.id == "concept.loss_aversion" for c in bundle.concepts)


def test_duplicate_id_rejected():
    data = _raw_example()
    data["concepts"].append(deepcopy(data["concepts"][0]))
    with pytest.raises(KnowledgeLoadError, match="duplicate id"):
        parse_knowledge_dict(data)


def test_broken_reference_rejected():
    data = _raw_example()
    data["concepts"][0]["source_refs"].append("source.does_not_exist")
    with pytest.raises(KnowledgeLoadError, match="unresolved"):
        parse_knowledge_dict(data)


def test_temporal_range_error_rejected():
    data = _raw_example()
    for ctx in data["contexts"]:
        if ctx["id"] == "context.credible_existing_demand":
            ctx["valid_from"] = "2030-01-01"
            ctx["valid_until"] = "2010-01-01"
            break
    with pytest.raises(KnowledgeLoadError, match="valid_until"):
        parse_knowledge_dict(data)


def test_personal_observation_accepted():
    bundle = load_knowledge_bundle(EXAMPLE)
    personal = next(s for s in bundle.sources if s.id == "source.personal_flash_sale_obs")
    assert personal.source_kind == SourceKind.PERSONAL_OBSERVATION


def test_two_sources_map_to_one_concept():
    bundle = load_knowledge_bundle(EXAMPLE)
    concept = next(c for c in bundle.concepts if c.id == "concept.loss_aversion")
    assert "source.kahneman_tversky_1979" in concept.source_refs
    assert "source.blog_loss_fear_copy" in concept.source_refs
    assert "people fear losing things" in concept.aliases


def test_weak_analogous_to_parses():
    bundle = load_knowledge_bundle(EXAMPLE)
    rel = next(r for r in bundle.relations if r.id == "relation.weak_analog_positioning_niche")
    assert rel.relation_type == RelationType.ANALOGOUS_TO
    assert rel.status == RelationStatus.WEAK
    assert rel.strength is not None and rel.strength <= 0.3


def test_hypothesis_not_principle():
    bundle = load_knowledge_bundle(EXAMPLE)
    hyp = next(h for h in bundle.hypotheses if h.id == "hypothesis.differentiation_under_constraint")
    assert hyp.type == KnowledgeObjectType.HYPOTHESIS
    assert hyp.status == HypothesisStatus.PROVISIONAL
    assert hyp.needs_verification is True
    principle_ids = {p.id for p in bundle.principles}
    assert hyp.id not in principle_ids


def test_yaml_roundtrip_deterministic():
    bundle = load_knowledge_bundle(EXAMPLE)
    dumped = dump_knowledge_bundle(bundle)
    again = parse_knowledge_dict(dumped)
    assert dump_knowledge_bundle(again) == dumped
    assert again.id == bundle.id
    assert len(again.all_objects()) == len(bundle.all_objects())


def test_mentions_is_not_auto_supports():
    bundle = load_knowledge_bundle(EXAMPLE)
    mentions = [
        r
        for r in bundle.relations
        if r.relation_type == RelationType.MENTIONS
    ]
    assert mentions
    assert any(r.target_ref == "concept.loss_aversion" for r in mentions)
    assert all(r.relation_type != RelationType.SUPPORTS for r in mentions)


def test_analogous_to_same_as_notes_rejected():
    data = _raw_example()
    for rel in data["relations"]:
        if rel["id"] == "relation.weak_analog_positioning_niche":
            rel["notes"] = "This is SAME_AS the other concept"
            break
    with pytest.raises(KnowledgeLoadError, match="SAME_AS"):
        parse_knowledge_dict(data)


@pytest.mark.parametrize(
    "text",
    [
        EXAMPLE.read_text(encoding="utf-8"),
        (get_sai_root() / "ui" / "fixtures" / "knowledge_universe_v01.yaml").read_text(encoding="utf-8"),
        "\ufeffa: 2026-12-01\nb: |\n  第一行 😀\n  第二行\nc: [1, 1.5, yes, null, '01', 0o7]\nd: \"tab\\tand \\u4e2d\"\n",
    ],
)
def test_the_bundle_loader_reads_the_same_values_as_safe_load(text: str):
    assert loader._SafeLoader(text).get_single_data() == yaml.safe_load(text)


@pytest.mark.parametrize("text", ["a: [1, 2", "a: !!python/object/apply:os.getcwd []", "a: \x01"])
def test_a_file_the_loader_cannot_parse_is_a_load_error(tmp_path: Path, text: str):
    path = tmp_path / "bundle.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(KnowledgeLoadError, match="invalid YAML"):
        load_knowledge_bundle(path)

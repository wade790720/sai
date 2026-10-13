"""Tests for Knowledge Universe layout + scene adapter export (K-002)."""

from __future__ import annotations

import json
from pathlib import Path

from sai.knowledge.loader import load_knowledge_bundle
from sai.paths import get_sai_root

ROOT = get_sai_root()
BUNDLE = ROOT / "data" / "knowledge" / "examples" / "knowledge_universe_v01.yaml"
LAYOUT = ROOT / "ui" / "config" / "knowledge-layout-v01.json"


def test_universe_bundle_loads():
    bundle = load_knowledge_bundle(BUNDLE)
    assert bundle.id == "bundle.knowledge_universe_v01"
    assert len(bundle.concepts) >= 10


def test_layout_refs_resolve():
    bundle = load_knowledge_bundle(BUNDLE)
    layout = json.loads(LAYOUT.read_text(encoding="utf-8"))
    concept_ids = {c.id for c in bundle.concepts}
    relation_ids = {r.id for r in bundle.relations}
    visual_ids: set[str] = set()

    for d in layout["domains"]:
        assert d["id"] not in visual_ids
        visual_ids.add(d["id"])

    for c in layout["concepts"]:
        assert c["id"] not in visual_ids
        visual_ids.add(c["id"])
        assert c["knowledge_ref"] in concept_ids

    for rid in layout["visible_relations"]:
        assert rid in relation_ids


def test_layout_has_three_galaxies():
    layout = json.loads(LAYOUT.read_text(encoding="utf-8"))
    assert len(layout["domains"]) == 3
    labels = {d["label"] for d in layout["domains"]}
    assert labels == {"Marketing", "Psychology", "Anthropology"}


def test_cross_domain_relations_present():
    bundle = load_knowledge_bundle(BUNDLE)
    layout = json.loads(LAYOUT.read_text(encoding="utf-8"))
    by_id = {r.id: r for r in bundle.relations}
    concept_cluster = {c["knowledge_ref"]: c["cluster"] for c in layout["concepts"]}
    cross = 0
    for rid in layout["visible_relations"]:
        rel = by_id[rid]
        a = concept_cluster.get(rel.source_ref)
        b = concept_cluster.get(rel.target_ref)
        if a and b and a != b:
            cross += 1
    assert cross >= 2


def test_weak_analogy_marked():
    bundle = load_knowledge_bundle(BUNDLE)
    rel = next(r for r in bundle.relations if r.id == "relation.positioning_analogous_signaling")
    assert rel.relation_type.value == "ANALOGOUS_TO"
    assert rel.status and rel.status.value == "WEAK"


def test_export_knowledge_ui_script(tmp_path, monkeypatch):
    import importlib.util

    # The exporter defaults to the working UI bundle. A regression check must
    # not overwrite an owner's uncommitted generated file, even its timestamp.
    working = ROOT / "ui" / "src" / "generated" / "knowledge.bundle.json"
    before = working.read_bytes()
    spec = importlib.util.spec_from_file_location("knowledge_ui_export_test", ROOT / "scripts" / "export_knowledge_ui.py")
    assert spec and spec.loader
    exporter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(exporter)
    out = tmp_path / "knowledge.bundle.json"
    monkeypatch.setattr(exporter, "OUT", out)
    assert exporter.main() == 0
    assert working.read_bytes() == before
    assert out.exists()
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["bundle"]["id"] == "bundle.knowledge_universe_v01"
    assert data["layout"]["placement_method"] == "CURATED_SEMANTIC_PLACEMENT"
    assert len(data["synthetic_domains"]) == 3

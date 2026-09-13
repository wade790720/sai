"""K-002.1A — Knowledge Lens semantic UX contracts (nav, epistemics, aggregation)."""

from __future__ import annotations

import json
from collections import defaultdict

from sai.knowledge.loader import load_knowledge_bundle
from sai.paths import get_sai_root

ROOT = get_sai_root()
BUNDLE = ROOT / "data" / "knowledge" / "examples" / "knowledge_universe_v01.yaml"
LAYOUT = ROOT / "ui" / "config" / "knowledge-layout-v01.json"
EXPORT = ROOT / "ui" / "src" / "generated" / "knowledge.bundle.json"


# --- Nav helpers (mirror ui adapter/epistemics.ts) ---


def enter_galaxy(domain_id: str) -> dict:
    return {"level": "galaxy", "domainId": domain_id, "conceptId": None, "selectedId": None}


def enter_concept(domain_id: str, concept_id: str) -> dict:
    return {
        "level": "concept",
        "domainId": domain_id,
        "conceptId": concept_id,
        "selectedId": concept_id,
    }


def assert_clean_entry(nav: dict) -> bool:
    if nav["level"] == "galaxy":
        return nav["selectedId"] is None and nav["conceptId"] is None
    if nav["level"] == "concept":
        return nav["selectedId"] == nav["conceptId"] and nav["domainId"] is not None
    return True


def test_entering_galaxy_clears_parent_selection():
    selected_marketing = {
        "level": "universe",
        "domainId": None,
        "conceptId": None,
        "selectedId": "domain.marketing",
    }
    after = enter_galaxy(selected_marketing["selectedId"])
    assert after["level"] == "galaxy"
    assert after["domainId"] == "domain.marketing"
    assert after["selectedId"] is None
    assert assert_clean_entry(after)


def test_entering_concept_clears_galaxy_selection():
    galaxy = {
        "level": "galaxy",
        "domainId": "domain.marketing",
        "conceptId": None,
        "selectedId": "concept.positioning",
    }
    after = enter_concept(galaxy["domainId"], "concept.scarcity")
    assert after["selectedId"] == "concept.scarcity"
    assert after["conceptId"] == "concept.scarcity"
    assert after["domainId"] == "domain.marketing"
    assert assert_clean_entry(after)


def test_concept_detail_resolves_real_claims():
    bundle = load_knowledge_bundle(BUNDLE)
    scarcity = next(c for c in bundle.concepts if c.id == "concept.scarcity")
    claim_ids = set(scarcity.claim_refs or [])
    for cl in bundle.claims:
        if cl.subject_ref == scarcity.id or cl.object_ref == scarcity.id:
            claim_ids.add(cl.id)
    assert "claim.scarcity_purchase_intention" in claim_ids
    claim = next(c for c in bundle.claims if c.id == "claim.scarcity_purchase_intention")
    assert claim.statement
    assert "purchase" in claim.statement.lower()


def test_claim_resolves_context_refs():
    bundle = load_knowledge_bundle(BUNDLE)
    claim = next(c for c in bundle.claims if c.id == "claim.scarcity_purchase_intention")
    assert claim.context_refs
    ctx_ids = {c.id for c in bundle.contexts}
    for ref in claim.context_refs:
        assert ref in ctx_ids
    ctx = next(c for c in bundle.contexts if c.id == claim.context_refs[0])
    assert ctx.label


def test_claim_resolves_evidence_refs():
    bundle = load_knowledge_bundle(BUNDLE)
    claim = next(c for c in bundle.claims if c.id == "claim.scarcity_purchase_intention")
    assert len(claim.evidence_refs) >= 2
    ev_ids = {e.id for e in bundle.evidence}
    for ref in claim.evidence_refs:
        assert ref in ev_ids


def test_evidence_resolves_source_provenance():
    bundle = load_knowledge_bundle(BUNDLE)
    claim = next(c for c in bundle.claims if c.id == "claim.scarcity_purchase_intention")
    source_ids = {s.id for s in bundle.sources}
    for eid in claim.evidence_refs:
        ev = next(e for e in bundle.evidence if e.id == eid)
        assert ev.source_ref in source_ids


def test_evidence_stance_grouping():
    bundle = load_knowledge_bundle(BUNDLE)
    claim = next(c for c in bundle.claims if c.id == "claim.scarcity_purchase_intention")
    groups: dict[str, list] = defaultdict(list)
    for eid in claim.evidence_refs:
        ev = next(e for e in bundle.evidence if e.id == eid)
        stance = (ev.stance.value if hasattr(ev.stance, "value") else str(ev.stance)).upper()
        groups[stance].append(ev.id)
    assert "SUPPORTS" in groups
    assert "CHALLENGES" in groups
    assert sum(len(v) for v in groups.values()) == len(claim.evidence_refs)
    assert len(groups) >= 2


def aggregate_universe_domain_edges(layout: dict, bundle) -> list[dict]:
    concept_cluster = {c["knowledge_ref"]: c["cluster"] for c in layout["concepts"]}
    by_id = {r.id: r for r in bundle.relations}
    pairs: dict[tuple[str, str], list] = defaultdict(list)
    for rid in layout["visible_relations"]:
        rel = by_id[rid]
        a = concept_cluster.get(rel.source_ref)
        b = concept_cluster.get(rel.target_ref)
        if not a or not b or a == b:
            continue
        key = tuple(sorted([a, b]))
        pairs[key].append(rel)
    bridges = []
    for (d0, d1), rels in pairs.items():
        weak = all(
            (r.relation_type.value == "ANALOGOUS_TO")
            or (r.status and r.status.value in ("WEAK", "HYPOTHESIZED"))
            for r in rels
        )
        bridges.append(
            {
                "source": d0,
                "target": d1,
                "memberCount": len(rels),
                "weak": weak,
                "aggregated": True,
            }
        )
    return bridges


def test_universe_domain_relationships_are_aggregated():
    bundle = load_knowledge_bundle(BUNDLE)
    layout = json.loads(LAYOUT.read_text(encoding="utf-8"))
    bridges = aggregate_universe_domain_edges(layout, bundle)
    mp = next(
        b
        for b in bridges
        if set([b["source"], b["target"]]) == {"domain.marketing", "domain.psychology"}
    )
    assert mp["memberCount"] >= 2
    assert mp["aggregated"] is True
    mp_count = sum(
        1
        for b in bridges
        if set([b["source"], b["target"]]) == {"domain.marketing", "domain.psychology"}
    )
    assert mp_count == 1


def test_analogous_to_remains_weak_provisional():
    bundle = load_knowledge_bundle(BUNDLE)
    layout = json.loads(LAYOUT.read_text(encoding="utf-8"))
    rel = next(r for r in bundle.relations if r.id == "relation.positioning_analogous_signaling")
    assert rel.relation_type.value == "ANALOGOUS_TO"
    assert rel.status and rel.status.value == "WEAK"
    bridges = aggregate_universe_domain_edges(layout, bundle)
    ma = next(
        b
        for b in bridges
        if set([b["source"], b["target"]]) == {"domain.marketing", "domain.anthropology"}
    )
    assert ma["weak"] is True
    assert ma["memberCount"] == 1


def test_invalid_presentation_refs_fail_clearly():
    bundle = load_knowledge_bundle(BUNDLE)
    layout = json.loads(LAYOUT.read_text(encoding="utf-8"))
    concept_ids = {c.id for c in bundle.concepts}
    bad_concepts = layout["concepts"] + [
        {
            "id": "visual.concept.ghost",
            "knowledge_ref": "concept.does_not_exist",
            "kind": "concept",
            "cluster": "domain.marketing",
            "position": [0, 0, 0],
            "importance": 0.5,
        }
    ]
    errors = []
    for c in bad_concepts:
        if c["knowledge_ref"] not in concept_ids:
            errors.append(f"unresolved knowledge_ref {c['knowledge_ref']}")
    assert any("concept.does_not_exist" in e for e in errors)


def test_export_includes_contexts_and_no_claim_3d_requirement():
    assert EXPORT.exists(), "Run scripts/export_knowledge_ui.py first"
    data = json.loads(EXPORT.read_text(encoding="utf-8"))
    assert data["bundle"]["contexts"]
    assert data["bundle"]["claims"]
    assert data["bundle"]["evidence"]
    assert data["bundle"]["sources"]
    kinds = {c["kind"] for c in data["layout"]["concepts"]}
    assert kinds == {"concept"}
    for c in data["bundle"]["concepts"]:
        assert "position" not in c
        assert "x" not in c and "y" not in c and "z" not in c


def test_within_galaxy_z_is_shallow():
    layout = json.loads(LAYOUT.read_text(encoding="utf-8"))
    by_cluster: dict[str, list[float]] = defaultdict(list)
    for c in layout["concepts"]:
        by_cluster[c["cluster"]].append(c["position"][2])
    for cluster, zs in by_cluster.items():
        span = max(zs) - min(zs)
        assert span <= 1.2, f"{cluster} Z span {span} too large for curated readability"

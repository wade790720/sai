"""K-002.3 — Minimal KnowledgeBundle scope contract tests."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from sai.knowledge import KnowledgeLoadError, KnowledgeScopeKind, load_knowledge_bundle
from sai.knowledge.loader import dump_knowledge_bundle, parse_knowledge_dict
from sai.knowledge.models import SourceKind
from sai.paths import get_sai_root

ROOT = get_sai_root()
PSYCH = ROOT / "data" / "knowledge" / "examples" / "psych_marketing_v01.yaml"
UNIVERSE = ROOT / "data" / "knowledge" / "examples" / "knowledge_universe_v01.yaml"


def _raw(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _minimal_workspace_bundle(**overrides) -> dict:
    base = {
        "id": "bundle.test_scope",
        "version": "0.1",
        "scope": {"kind": "workspace", "id": "workspace.local-default"},
        "sources": [],
        "concepts": [],
        "claims": [],
        "evidence": [],
    }
    base.update(overrides)
    return base


def test_workspace_scoped_bundle_parses():
    data = _minimal_workspace_bundle()
    bundle = parse_knowledge_dict(data)
    assert bundle.scope.kind == KnowledgeScopeKind.WORKSPACE
    assert bundle.scope.id == "workspace.local-default"


def test_knowledge_pack_scoped_bundle_parses():
    data = _minimal_workspace_bundle(
        scope={"kind": "knowledge_pack", "id": "pack.marketing.core"},
    )
    bundle = parse_knowledge_dict(data)
    assert bundle.scope.kind == KnowledgeScopeKind.KNOWLEDGE_PACK
    assert bundle.scope.id == "pack.marketing.core"


def test_staging_scoped_bundle_parses():
    data = _minimal_workspace_bundle(
        scope={"kind": "staging", "id": "staging.ingestion-session-001"},
    )
    bundle = parse_knowledge_dict(data)
    assert bundle.scope.kind == KnowledgeScopeKind.STAGING
    assert bundle.scope.id == "staging.ingestion-session-001"


def test_missing_scope_rejected():
    data = _minimal_workspace_bundle()
    del data["scope"]
    with pytest.raises(KnowledgeLoadError, match="missing required field 'scope'"):
        parse_knowledge_dict(data)


def test_empty_scope_id_rejected():
    data = _minimal_workspace_bundle(scope={"kind": "workspace", "id": "  "})
    with pytest.raises(KnowledgeLoadError, match="scope.id"):
        parse_knowledge_dict(data)


def test_invalid_scope_kind_rejected():
    data = _minimal_workspace_bundle(scope={"kind": "galaxy", "id": "galaxy.x"})
    with pytest.raises(KnowledgeLoadError):
        parse_knowledge_dict(data)


def test_kernel_cannot_own_knowledge_content():
    data = _minimal_workspace_bundle(scope={"kind": "kernel", "id": "kernel.core"})
    with pytest.raises(KnowledgeLoadError, match="KERNEL and TEMPLATE"):
        parse_knowledge_dict(data)


def test_template_cannot_own_knowledge_content():
    data = _minimal_workspace_bundle(scope={"kind": "template", "id": "template.default"})
    with pytest.raises(KnowledgeLoadError, match="KERNEL and TEMPLATE"):
        parse_knowledge_dict(data)


def test_psych_marketing_example_parses_after_migration():
    bundle = load_knowledge_bundle(PSYCH)
    assert bundle.scope.kind == KnowledgeScopeKind.WORKSPACE
    assert bundle.scope.id == "workspace.local-default"
    assert any(s.source_kind == SourceKind.PERSONAL_OBSERVATION for s in bundle.sources)


def test_personal_observation_inside_workspace_remains_valid():
    bundle = load_knowledge_bundle(PSYCH)
    obs = next(s for s in bundle.sources if s.source_kind == SourceKind.PERSONAL_OBSERVATION)
    assert obs.id.startswith("source.")
    assert bundle.scope.kind == KnowledgeScopeKind.WORKSPACE


def test_duplicate_ids_inside_one_scope_rejected():
    data = _raw(PSYCH)
    data["concepts"].append(deepcopy(data["concepts"][0]))
    with pytest.raises(KnowledgeLoadError, match="duplicate id"):
        parse_knowledge_dict(data)


def test_same_object_id_in_two_scopes_is_independent():
    """No global ID registry — same object id may exist in different loaded bundles."""
    a = parse_knowledge_dict(
        _minimal_workspace_bundle(
            id="bundle.a",
            scope={"kind": "workspace", "id": "workspace.local-default"},
            concepts=[
                {
                    "id": "concept.loss_aversion",
                    "type": "CONCEPT",
                    "canonical_name": "Loss Aversion",
                }
            ],
        )
    )
    b = parse_knowledge_dict(
        _minimal_workspace_bundle(
            id="bundle.b",
            scope={"kind": "knowledge_pack", "id": "pack.marketing.core"},
            concepts=[
                {
                    "id": "concept.loss_aversion",
                    "type": "CONCEPT",
                    "canonical_name": "Loss Aversion",
                }
            ],
        )
    )
    assert a.concepts[0].id == b.concepts[0].id
    assert a.scope.id != b.scope.id


def test_export_knowledge_ui_preserves_scope(tmp_path, monkeypatch):
    import importlib.util
    import json

    # TEST-ISOLATION-003: export into tmp, never over the working generated
    # bundle (a subprocess run rewrote its generated_at on every suite run).
    working = ROOT / "ui" / "src" / "generated" / "knowledge.bundle.json"
    before = working.read_bytes()
    spec = importlib.util.spec_from_file_location("knowledge_ui_export_scope", ROOT / "scripts" / "export_knowledge_ui.py")
    assert spec and spec.loader
    exporter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(exporter)
    out = tmp_path / "knowledge.bundle.json"
    monkeypatch.setattr(exporter, "OUT", out)
    assert exporter.main() == 0
    assert working.read_bytes() == before
    data = json.loads(out.read_text(encoding="utf-8"))
    scope = data["bundle"]["scope"]
    assert scope["kind"] == "workspace"
    assert scope["id"] == "workspace.local-default"
    # Presentation layout must not gain ownership fields
    assert "scope" not in data["layout"]


def test_dump_roundtrip_includes_scope():
    bundle = load_knowledge_bundle(UNIVERSE)
    dumped = dump_knowledge_bundle(bundle)
    assert dumped["scope"]["kind"] == "workspace"
    assert dumped["scope"]["id"] == "workspace.local-default"
    again = parse_knowledge_dict(dumped)
    assert again.scope.id == bundle.scope.id

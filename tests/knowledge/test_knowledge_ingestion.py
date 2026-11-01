"""K-003A — Knowledge source intake & staging pipeline tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from sai.knowledge.ingestion import (
    IngestionError,
    IngestionRequest,
    IngestionRunStatus,
    run_ingestion,
)
from sai.knowledge.ingestion.normalize import content_sha256, normalize_text
from sai.knowledge.ingestion.segment import segment_text
from sai.knowledge.loader import load_knowledge_bundle, parse_knowledge_dict
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.paths import get_sai_root

ROOT = get_sai_root()
FIXTURE_MD = ROOT / "data" / "knowledge" / "fixtures" / "k003a_flash_sale_notes.md"
FIXTURE_TXT = ROOT / "data" / "knowledge" / "fixtures" / "k003a_plain.txt"
DEST = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id="workspace.local-default")


def _req(source: Path, **kwargs) -> IngestionRequest:
    return IngestionRequest(
        source_path=str(source),
        requested_destination_scope=DEST,
        **kwargs,
    )


def test_markdown_source_ingests_successfully(tmp_path: Path):
    run = run_ingestion(_req(FIXTURE_MD, run_id="test-md-001"), staging_root=tmp_path)
    assert run.status == IngestionRunStatus.STAGED
    assert run.segment_count >= 3
    assert (tmp_path / "test-md-001" / "manifest.json").is_file()
    assert (tmp_path / "test-md-001" / "staged_bundle.yaml").is_file()
    assert (tmp_path / "test-md-001" / "segments.jsonl").is_file()
    assert (tmp_path / "test-md-001" / "normalized.txt").is_file()


def test_txt_source_ingests_successfully(tmp_path: Path):
    run = run_ingestion(_req(FIXTURE_TXT, run_id="test-txt-001"), staging_root=tmp_path)
    assert run.status == IngestionRunStatus.STAGED
    assert run.segment_count >= 2
    assert run.source is not None
    assert run.source.source_type.value == "TEXT"


def test_missing_source_rejected(tmp_path: Path):
    missing = tmp_path / "nope.md"
    with pytest.raises(IngestionError, match="source not found"):
        run_ingestion(_req(missing, run_id="missing-001"), staging_root=tmp_path)


def test_empty_source_rejected(tmp_path: Path):
    empty = tmp_path / "empty.md"
    empty.write_text("   \n\n", encoding="utf-8")
    with pytest.raises(IngestionError, match="empty"):
        run_ingestion(_req(empty, run_id="empty-001"), staging_root=tmp_path)


def test_unsupported_file_rejected(tmp_path: Path):
    doc = tmp_path / "doc.docx"
    doc.write_text("not a supported type", encoding="utf-8")
    with pytest.raises(IngestionError, match="unsupported"):
        run_ingestion(_req(doc, run_id="docx-001"), staging_root=tmp_path)


def test_content_hash_deterministic():
    a = content_sha256(normalize_text("Hello\r\nWorld\n\n\n"))
    b = content_sha256(normalize_text("Hello\nWorld\n\n"))
    assert a == b
    assert len(a) == 64


def test_normalization_deterministic():
    raw = "A\r\n\r\n\r\nB  \n"
    assert normalize_text(raw) == normalize_text(raw)
    assert normalize_text(raw) == "A\n\nB\n"


def test_segmentation_deterministic():
    text = normalize_text(FIXTURE_MD.read_text(encoding="utf-8"))
    s1 = segment_text(text, source_ref="source.test")
    s2 = segment_text(text, source_ref="source.test")
    assert [x.model_dump() for x in s1] == [x.model_dump() for x in s2]


def test_segments_preserve_source_order():
    text = normalize_text(FIXTURE_MD.read_text(encoding="utf-8"))
    segs = segment_text(text, source_ref="source.test")
    assert segs
    for i, seg in enumerate(segs, start=1):
        assert seg.ordinal == i
        assert seg.id == f"segment.{i:04d}"
    starts = [s.char_start for s in segs]
    assert starts == sorted(starts)


def test_segment_ids_stable_for_same_input():
    text = normalize_text("# H\n\nPara one.\n\nPara two.\n")
    a = segment_text(text, source_ref="src.a")
    b = segment_text(text, source_ref="src.a")
    assert [s.id for s in a] == [s.id for s in b]
    assert a[0].id == "segment.0001"


def test_staging_scope_created(tmp_path: Path):
    run = run_ingestion(_req(FIXTURE_TXT, run_id="scope-001"), staging_root=tmp_path)
    assert run.staging_scope.kind == KnowledgeScopeKind.STAGING
    assert run.staging_scope.id == "staging.scope-001"


def test_requested_destination_preserved_separately(tmp_path: Path):
    run = run_ingestion(_req(FIXTURE_TXT, run_id="dest-001"), staging_root=tmp_path)
    assert run.requested_destination_scope.id == "workspace.local-default"
    assert run.requested_destination_scope.kind == KnowledgeScopeKind.WORKSPACE
    assert run.staging_scope.id != run.requested_destination_scope.id
    assert run.staging_scope.kind == KnowledgeScopeKind.STAGING


def test_staged_bundle_has_staging_scope(tmp_path: Path):
    run = run_ingestion(_req(FIXTURE_MD, run_id="bundle-scope-001"), staging_root=tmp_path)
    bundle = load_knowledge_bundle(Path(run.staged_bundle_path))
    assert bundle.scope.kind == KnowledgeScopeKind.STAGING
    assert bundle.scope.id == "staging.bundle-scope-001"


def test_staged_bundle_includes_source(tmp_path: Path):
    run = run_ingestion(_req(FIXTURE_MD, run_id="bundle-src-001"), staging_root=tmp_path)
    bundle = load_knowledge_bundle(Path(run.staged_bundle_path))
    assert len(bundle.sources) == 1
    assert bundle.sources[0].id.startswith("source.ingest.")


def test_staged_bundle_contains_no_semantic_objects(tmp_path: Path):
    run = run_ingestion(_req(FIXTURE_MD, run_id="no-sem-001"), staging_root=tmp_path)
    bundle = load_knowledge_bundle(Path(run.staged_bundle_path))
    assert bundle.concepts == []
    assert bundle.claims == []
    assert bundle.evidence == []
    assert bundle.cases == []
    assert bundle.contexts == []
    assert bundle.beliefs == []
    assert bundle.patterns == []
    assert bundle.hypotheses == []
    assert bundle.principles == []
    assert bundle.relations == []
    raw = yaml.safe_load(Path(run.staged_bundle_path).read_text(encoding="utf-8"))
    for key in (
        "concepts",
        "claims",
        "evidence",
        "cases",
        "contexts",
        "beliefs",
        "patterns",
        "hypotheses",
        "principles",
        "relations",
    ):
        assert not raw.get(key)


def test_run_id_collision_rejected(tmp_path: Path):
    run_ingestion(_req(FIXTURE_TXT, run_id="collide-001"), staging_root=tmp_path)
    with pytest.raises(IngestionError, match="already exists"):
        run_ingestion(_req(FIXTURE_TXT, run_id="collide-001"), staging_root=tmp_path)


def test_manifest_written_correctly(tmp_path: Path):
    run = run_ingestion(
        _req(FIXTURE_MD, run_id="manifest-001", title="Fixture Title", authors=["Test Author"]),
        staging_root=tmp_path,
    )
    manifest = json.loads(Path(run.manifest_path).read_text(encoding="utf-8"))
    assert manifest["run_id"] == "manifest-001"
    assert manifest["status"] == "STAGED"
    assert manifest["content_hash"] == run.content_hash
    assert manifest["segment_count"] == run.segment_count
    assert manifest["staging_scope"]["kind"] == "staging"
    assert manifest["requested_destination_scope"]["id"] == "workspace.local-default"
    assert manifest["normalization_version"] == "normalize.v2"  # INGEST-CLEAN-001
    assert manifest["segmentation_version"] == "segment.v1"
    assert manifest["extractor"]["status"] == "not_run"
    assert manifest["semantic_extraction"] == "not_run"
    assert manifest["source"]["title"] == "Fixture Title"
    assert manifest["source"]["authors"] == ["Test Author"]


def test_invalid_destination_rejected():
    with pytest.raises(ValueError, match="staging"):
        IngestionRequest(
            source_path=str(FIXTURE_TXT),
            requested_destination_scope=KnowledgeScope(
                kind=KnowledgeScopeKind.STAGING,
                id="staging.should-fail",
            ),
        )


def test_pack_destination_allowed(tmp_path: Path):
    req = IngestionRequest(
        source_path=str(FIXTURE_TXT),
        requested_destination_scope=KnowledgeScope(
            kind=KnowledgeScopeKind.KNOWLEDGE_PACK,
            id="pack.marketing.core",
        ),
        run_id="pack-dest-001",
    )
    run = run_ingestion(req, staging_root=tmp_path)
    assert run.status == IngestionRunStatus.STAGED
    assert run.requested_destination_scope.kind == KnowledgeScopeKind.KNOWLEDGE_PACK
    assert run.staging_scope.kind == KnowledgeScopeKind.STAGING


def test_segments_jsonl_traceability(tmp_path: Path):
    run = run_ingestion(_req(FIXTURE_MD, run_id="trace-001"), staging_root=tmp_path)
    lines = (tmp_path / "trace-001" / "segments.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == run.segment_count
    first = json.loads(lines[0])
    assert first["id"] == "segment.0001"
    assert first["source_ref"] == f"source.ingest.{run.run_id}"
    assert "char_start" in first and "char_end" in first
    assert first["text"]


def test_failed_run_not_staged_status(tmp_path: Path):
    with pytest.raises(IngestionError):
        run_ingestion(_req(tmp_path / "missing.md", run_id="fail-status"), staging_root=tmp_path)
    # No artifact dir for pre-create failures
    assert not (tmp_path / "fail-status").exists()

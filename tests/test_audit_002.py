"""AUDIT-002: a failed bundle write or a reload must not drop live knowledge.

Three regressions from the 2026-10-30 audit (findings 3, 12 and 6).
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
import yaml

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.knowledge.models import Concept, KnowledgeBundle, KnowledgeScope, KnowledgeScopeKind, Source, SourceKind
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.vocabulary import CONFIRMED_STATUS
from tests.merged_concepts import live_concept


def _write_bundle(root: Path, scope_id: str) -> None:
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=scope_id)
    bundle = KnowledgeBundle(
        id="bundle.keep",
        scope=scope,
        created_at="2026-10-26T00:00:00+00:00",
        sources=[
            Source(id="s1", source_kind=SourceKind.ARTICLE, title="ALPHA"),
            Source(id="s2", source_kind=SourceKind.ARTICLE, title="BETA"),
        ],
        concepts=[
            Concept(id="concept.keep", canonical_name="定價", aliases=["甲"], source_refs=["s1"]),
            Concept(id="concept.drop", canonical_name="其他", aliases=[], source_refs=["s2"]),
        ],
    )
    folder = root / scope_id
    folder.mkdir(parents=True)
    (folder / "bundle.keep.yaml").write_text(
        yaml.safe_dump(bundle.model_dump(mode="json"), allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def test_failed_bundle_write_leaves_the_live_yaml_intact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Finding 3: a crash during the bundle write must not leave a half file."""
    scope = "workspace.local-default"
    _write_bundle(tmp_path, scope)
    store = WorkspaceKnowledgeStore(persist_dir=tmp_path)
    real_write = Path.write_text

    def crash_mid_write(
        self: Path, data: str, encoding: str | None = None, errors: str | None = None, newline: str | None = None
    ) -> int:
        if self.name.endswith(".yaml") or self.name.endswith(".yaml.tmp"):
            real_write(self, "not: [valid", encoding, errors, newline)
            raise OSError("disk full")
        return real_write(self, data, encoding, errors, newline)

    monkeypatch.setattr(Path, "write_text", crash_mid_write)
    with pytest.raises(OSError):
        store._write_bundle(scope, store.list_bundles(scope_id=scope)[0])

    reloaded = WorkspaceKnowledgeStore(persist_dir=tmp_path)
    assert reloaded.stats()["bundles"] == 1
    titles = sorted(source.title for source in reloaded.list_sources(scope_id=scope))
    assert titles == ["ALPHA", "BETA"]
    assert live_concept(reloaded, "concept.keep", scope_id=scope) is not None


def test_reload_reader_never_sees_a_cleared_dict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Finding 12: a reader during reload sees the old generation or the new one."""
    scope = "workspace.local-default"
    _write_bundle(tmp_path, scope)
    store = WorkspaceKnowledgeStore(persist_dir=tmp_path)
    entered = threading.Event()
    release = threading.Event()
    real_load = store._load_existing

    def slow_load() -> None:
        entered.set()
        assert release.wait(2)
        real_load()

    monkeypatch.setattr(store, "_load_existing", slow_load)
    worker = threading.Thread(target=store.reload)
    worker.start()
    assert entered.wait(2)
    seen: list[tuple[str, ...]] = []
    errors: list[BaseException] = []
    try:
        for _ in range(30):
            try:
                seen.append(tuple(sorted(source.title for source in store.list_sources(scope_id=scope))))
            except Exception as exc:
                errors.append(exc)
                break
    finally:
        release.set()
        worker.join(2)
    assert not errors
    assert seen
    assert all(titles == ("ALPHA", "BETA") for titles in seen)


def test_confirmed_concept_is_not_rewritten_by_a_synonym(tmp_path: Path) -> None:
    """Finding 6: a page that shares a confirmed concept's key does not edit its names or status.
    SAI-555: the page is still recorded as one more source."""
    owner = UniverseRef.for_workspace("workspace.local-default")
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path)
    keep = store.append(KnowledgeCandidate(
        kind=CandidateKind.CONCEPT, owner=owner, title="定價",
        payload={"aliases": ["甲"]},
        provenance={"origin": "USER_STATEMENT", "run_id": "run-a"},
        source_refs=["s1"], run_id="run-a",
    ))
    store.set_status(keep.id, CONFIRMED_STATUS, extra_metadata={"approved_by": "owner"})
    before = store.get(keep.id)
    assert before is not None and before.status == CONFIRMED_STATUS

    store.append(KnowledgeCandidate(
        kind=CandidateKind.CONCEPT, owner=owner, title="定價",
        payload={"aliases": ["免費試用必勝"]},
        provenance={"origin": "MODEL_EXTRACTION", "run_id": "run-b"},
        source_refs=["page-1"], run_id="run-b",
    ))
    after = store.get(keep.id)
    assert after is not None
    assert after.status == CONFIRMED_STATUS
    assert after.source_refs == ["s1", "page-1"]
    assert (after.payload or {}).get("aliases") == ["甲"]

"""Change log (sai/changes.py): each knowledge change writes one row; /v1/changes reads them back."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from sai import changes
from sai.changes import KINDS, ChangeLogStore
from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.knowledge.workspace_store import promote_bundle
from sai.runtime import essence
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.personal_context import PersonalContextStore
from tests.knowledge.test_library_reorg import FILES, WS, _setup
from tests.test_excerpts_m2 import _call
from tests.test_reset_context_workspace import _serve


def _rows(**query):
    return ChangeLogStore().query(**query)["changes"]


def _concept(title: str) -> KnowledgeCandidate:
    return KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace(WS), title=title)


def test_each_of_the_eight_change_points_writes_one_row(tmp_path):
    library, _service, ids, view = _setup(tmp_path, FILES)
    run_id = next(i["run_id"] for i in view["items"] if i["status"] == "STAGED")
    source_id = f"source.ingest.{run_id}"
    assert len(_rows(kind=changes.SOURCE_IMPORTED)) == len(ids)

    promote_bundle(run_id, destination_scope=KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS),
                   staging_root=tmp_path / "staging", workspace_root=tmp_path / "knowledge")
    library.reshelve(source_id, domain="護理", topic="評估")
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand")
    keep, drop = store.append(_concept("Alpha")), store.append(_concept("Zebra"))
    store.merge(keep.id, [drop.id], workspace_id=WS)
    core = SimpleNamespace(library=library, workspace_id=WS)
    essence._save(core, "topic:評估", "zh-TW", {"summary": "s"}, deps={"members": [source_id]})
    DomainCandidateStore(persist=True, persist_dir=tmp_path / "dom").form_or_reinforce(
        workspace_id=WS, label="烘焙",
        observation=DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="r1"))
    context = PersonalContextStore(persist=True, persist_dir=tmp_path / "ctx")
    first = context.create(category="PROJECT", title="Site", content="ship it", workspace_id=WS)
    context.update_supersede(first.id, content="ship it in May")

    result = ChangeLogStore().query()
    assert set(result["counts"]) == set(KINDS)
    assert result["counts"][changes.CONCEPT_CREATED] == 2
    assert result["counts"][changes.PERSONAL_CONTEXT_CHANGED] == 2
    row = _rows(kind=changes.CONCEPTS_MERGED)[0]
    assert (row["tenant_id"], row["version"], row["subject_id"], row["refs"]) == (WS, 1, keep.id, [drop.id])
    assert result["skipped_lines"] == 0


def test_query_filters_by_time_and_kind_and_counts(tmp_path):
    store = ChangeLogStore(tmp_path / "c.jsonl")
    for at, kind in [("2026-11-03T10:00:00+00:00", "source_imported"), ("2026-11-01T10:00:00+00:00", "concept_created"),
                     ("2026-11-05T23:00:00+00:00", "source_imported")]:
        store.append({"id": at, "at": at, "kind": kind, "tenant_id": "t", "version": 1})
    out = store.query(since="2026-11-02", until="2026-11-05")
    assert [r["at"][:10] for r in out["changes"]] == ["2026-11-03", "2026-11-05"]  # a bare until date covers that day
    assert out["counts"] == {"source_imported": 2}
    assert [r["kind"] for r in store.query(kind="concept_created,nothing")["changes"]] == ["concept_created"]
    assert store.query()["changes"][0]["at"].startswith("2026-11-01")  # oldest first
    with pytest.raises(ValueError):
        store.query(since="yesterday")


def test_a_broken_line_does_not_hide_the_rest(tmp_path):
    store = ChangeLogStore(tmp_path / "c.jsonl")
    store.append({"id": "a", "at": "2026-11-01T00:00:00+00:00", "kind": "source_imported"})
    with store.path.open("ab") as f:
        f.write(b'{"torn": \n{"id": "no-time", "kind": "x"}\n')
    store.append({"id": "b", "at": "2026-11-02T00:00:00+00:00", "kind": "source_imported"})
    out = store.query()
    assert [r["id"] for r in out["changes"]] == ["a", "b"] and out["skipped_lines"] == 2


def test_a_failed_log_write_does_not_block_the_original_write(tmp_path, monkeypatch):
    def boom(self, row):
        raise OSError("disk full")

    monkeypatch.setattr(ChangeLogStore, "append", boom)
    context = PersonalContextStore(persist=True, persist_dir=tmp_path / "ctx")
    item = context.create(category="PROJECT", title="Site", content="ship it", workspace_id=WS)
    assert context.get(item.id) is not None
    assert PersonalContextStore(persist=True, persist_dir=tmp_path / "ctx").get(item.id) is not None
    assert changes.record_change("source_imported", subject_kind="source", subject_id="s", summary="x") is None


def test_changes_route_returns_rows_and_counts(monkeypatch):
    from sai.runtime.core import SaiCore

    changes.record_change(changes.DOMAIN_CREATED, subject_kind="domain", subject_id="d1", summary="New domain: 烘焙")
    changes.record_change(changes.SOURCE_IMPORTED, subject_kind="source", subject_id="s1", summary="Imported: note")
    httpd, base = _serve(monkeypatch, SaiCore(prefer_mock=True, development_mode=True))
    try:
        status, body = _call("GET", f"{base}/v1/changes?kind=domain_created")
        assert status == 200 and body["counts"] == {"domain_created": 1}
        assert body["changes"][0]["subject_id"] == "d1"
        assert _call("GET", f"{base}/v1/changes?since=nope")[0] == 400
        assert _call("GET", f"{base}/v1/changes")[1]["counts"] == {"domain_created": 1, "source_imported": 1}
    finally:
        httpd.shutdown()

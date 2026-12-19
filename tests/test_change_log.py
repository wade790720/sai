from __future__ import annotations

from types import SimpleNamespace

import pytest

from sai import changes
from sai.changes import KINDS, ChangeLogStore
from sai.cognition.candidates import CandidateError, CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.knowledge.claims import ClaimStore, EvidenceRef
from sai.knowledge.library_reorg import LibraryReorg
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.knowledge.workspace_store import promote_bundle
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.domain_placement import DomainPlacementStore
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.versions import add_version
from tests.knowledge.test_library_reorg import FILES, WS, _setup
from tests.test_excerpts_m2 import _call
from tests.test_reset_context_workspace import _serve


def _rows(**query):
    return ChangeLogStore().query(tenant_id=WS, **query)["changes"]


def _region(library, label: str) -> str:
    if library.domains is None:
        library.domains, library.placements = DomainCandidateStore(persist=False), DomainPlacementStore(persist=False)
    return library.domains.form_or_reinforce(workspace_id=WS, label=label, observation=DomainObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref=f"form:{label}", explicit_user_named=True)).id


def _concept(title: str) -> KnowledgeCandidate:
    return KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace(WS), title=title)


def test_each_change_point_writes_one_row(tmp_path):
    library, _service, ids, view = _setup(tmp_path, FILES)
    run_id = next(i["run_id"] for i in view["items"] if i["status"] == "STAGED")
    source_id = f"source.ingest.{run_id}"
    assert len(_rows(kind=changes.SOURCE_IMPORTED)) == len(ids)

    promote_bundle(run_id, destination_scope=KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS),
                   staging_root=tmp_path / "staging", workspace_root=tmp_path / "knowledge")
    nursing = _region(library, "護理")
    library.move_to_region(source_id, nursing)
    other = next(sid for sid in ids.values() if sid != source_id)
    reorg = LibraryReorg(library)
    reorg._write([{"source_id": other, "region_id": nursing}], reorg.catalogue([other]), model="m")
    assert [p["source_id"] for p in reorg.place_unplaced()] == [other]
    row = _rows(kind=changes.SOURCE_PLACED)[0]
    assert row["subject_id"] == other and row["refs"][1] == nursing
    claims = ClaimStore.for_library(library)
    claim = claims.propose("評估很重要", [EvidenceRef(source_id=source_id, quote="評估", independence_key=source_id,
                                                    origin="essence")], [{"label": "SUPPORTED"}])
    assert _rows(kind=changes.CLAIM_CHANGED) == []
    claims.act(claim.id, "confirm", 1)
    row = _rows(kind=changes.CLAIM_CHANGED)[0]
    assert row["summary"] == f"Claim confirmed: {claim.id}" and "評估" not in row["summary"]
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand")
    keep, drop = store.append(_concept("Alpha")), store.append(_concept("Zebra"))
    store.merge(keep.id, [drop.id], workspace_id=WS)
    core = SimpleNamespace(library=library, workspace_id=WS)
    add_version(core, "topic:評估", "s", "first", [source_id], "zh-TW")
    domains = DomainCandidateStore(persist=True, persist_dir=tmp_path / "dom")
    baking = domains.form_or_reinforce(
        workspace_id=WS, label="烘焙",
        observation=DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="r1"))
    domains.confirm(baking.id, workspace_id=WS)
    store.set_status(keep.id, "CONFIRMED")
    store.set_status(drop.id, "REJECTED")
    domains.reject(
        domains.form_or_reinforce(
            workspace_id=WS,
            label="園藝",
            observation=DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="r2"),
        ).id,
        workspace_id=WS,
    )
    context = PersonalContextStore(persist=True, persist_dir=tmp_path / "ctx")
    first = context.create(category="PROJECT", title="Site", content="ship it", workspace_id=WS)
    context.update_supersede(first.id, content="ship it in May")

    result = ChangeLogStore().query(tenant_id=WS)
    assert set(result["counts"]) == set(KINDS)
    assert result["counts"][changes.CONCEPT_CREATED] == 2
    assert result["counts"][changes.PERSONAL_CONTEXT_CHANGED] == 2
    context.deactivate(first.id)
    assert ChangeLogStore().query(tenant_id=WS)["counts"][changes.PERSONAL_CONTEXT_CHANGED] == 3
    row = _rows(kind=changes.CONCEPTS_MERGED)[0]
    assert (row["tenant_id"], row["version"], row["subject_id"], row["refs"]) == (WS, 1, keep.id, [drop.id])
    assert result["skipped_lines"] == 0


def test_query_filters_by_time_and_kind_and_counts(tmp_path):
    store = ChangeLogStore(tmp_path / "c.jsonl")
    for at, kind in [("2026-11-03T10:00:00+00:00", "source_imported"), ("2026-11-01T10:00:00+00:00", "concept_created"),
                     ("2026-11-05T23:00:00+00:00", "source_imported")]:
        store.append({"id": at, "at": at, "kind": kind, "tenant_id": "t", "version": 1})
    out = store.query(tenant_id="t", since="2026-11-02", until="2026-11-05")
    assert [r["at"][:10] for r in out["changes"]] == ["2026-11-03", "2026-11-05"]
    assert out["counts"] == {"source_imported": 2}
    assert [r["kind"] for r in store.query(tenant_id="t", kind="concept_created,nothing")["changes"]] == ["concept_created"]
    assert store.query(tenant_id="t")["changes"][0]["at"].startswith("2026-11-01")
    with pytest.raises(ValueError):
        store.query(tenant_id="t", since="yesterday")


def test_a_query_returns_only_the_named_workspace(tmp_path):
    store = ChangeLogStore(tmp_path / "c.jsonl")
    for i, tenant in enumerate(["ws.a", "ws.b", "ws.a", "ws.b"]):
        store.append({"id": f"{tenant}-{i}", "at": f"2026-11-0{i + 1}T10:00:00+00:00", "kind": "source_imported",
                      "tenant_id": tenant, "version": 1})
    store.append({"id": "unstamped", "at": "2026-11-05T10:00:00+00:00", "kind": "source_imported"})
    a = store.query(tenant_id="ws.a")
    assert [r["id"] for r in a["changes"]] == ["ws.a-0", "ws.a-2"] and a["counts"] == {"source_imported": 2}
    assert [r["id"] for r in store.query(tenant_id="ws.b")["changes"]] == ["ws.b-1", "ws.b-3"]
    assert [r["id"] for r in store.query(tenant_id=WS)["changes"]] == ["unstamped"]
    assert store.query(tenant_id="ws.missing")["changes"] == []


@pytest.mark.parametrize("tenant", ["", "   "])
def test_a_query_without_a_workspace_is_refused(tmp_path, tenant):
    store = ChangeLogStore(tmp_path / "c.jsonl")
    store.append({"id": "a", "at": "2026-11-01T00:00:00+00:00", "kind": "source_imported", "tenant_id": "ws.a"})
    with pytest.raises(ValueError, match="tenant_id"):
        store.query(tenant_id=tenant)
    with pytest.raises(TypeError):
        store.query()


def test_a_broken_line_does_not_hide_the_rest(tmp_path):
    store = ChangeLogStore(tmp_path / "c.jsonl")
    store.append({"id": "a", "at": "2026-11-01T00:00:00+00:00", "kind": "source_imported"})
    with store.path.open("ab") as f:
        f.write(b'{"torn": \n{"id": "no-time", "kind": "x"}\n')
    store.append({"id": "b", "at": "2026-11-02T00:00:00+00:00", "kind": "source_imported"})
    out = store.query(tenant_id=WS)
    assert [r["id"] for r in out["changes"]] == ["a", "b"] and out["skipped_lines"] == 2


def test_a_time_past_the_last_utc_moment_is_skipped_and_counted(tmp_path):
    store = ChangeLogStore(tmp_path / "c.jsonl")
    store.append({"id": "a", "at": "2026-11-01T00:00:00+00:00", "kind": "source_imported"})
    store.append({"id": "far", "at": "9999-12-31T23:00:00-05:00", "kind": "source_imported"})
    store.append({"id": "b", "at": "2026-11-02T00:00:00+00:00", "kind": "source_imported"})
    out = store.query(tenant_id=WS, since="2026-10-01")
    assert [r["id"] for r in out["changes"]] == ["a", "b"] and out["skipped_lines"] == 1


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


def test_summary_revised_fires_only_for_a_real_new_version(tmp_path):
    core = SimpleNamespace(library=SimpleNamespace(file=tmp_path / "library.jsonl"), workspace_id=WS)
    assert add_version(core, "topic:a", "one", "regenerated", ["s1"], "en")["why"] == "first"
    assert add_version(core, "topic:a", "one", "regenerated", ["s1"], "en") is None
    row = add_version(core, "topic:a", "two", "source_changed", ["s1"], "en")
    assert row["why"] == "source_changed"
    logged = _rows(kind=changes.SUMMARY_REVISED)
    assert [r["refs"][1] for r in logged] == ["1", "2"] and logged[1]["refs"][0] == row["id"]
    assert logged[0]["subject_id"] == "topic:a"


def test_a_secret_in_a_title_never_reaches_the_log(tmp_path):
    key = "sk-proj-" + "A1b2C3d4E5f6G7h8I9j0"
    PersonalContextStore(persist=True, persist_dir=tmp_path / "ctx").create(
        category="PROJECT", title=f"Use {key}", content="x", workspace_id=WS)
    assert key not in ChangeLogStore().path.read_text(encoding="utf-8")
    assert key not in str(_rows())


def test_moving_to_the_same_region_logs_nothing(tmp_path):
    library, _service, _ids, view = _setup(tmp_path, FILES)
    source_id = f"source.ingest.{next(i['run_id'] for i in view['items'] if i['status'] == 'STAGED')}"
    nursing = _region(library, "護理")
    library.move_to_region(source_id, nursing)
    library.move_to_region(source_id, nursing)
    assert len(_rows(kind=changes.LIBRARY_RESTRUCTURED)) == 1
    library.move_to_region(source_id, _region(library, "其他"))
    assert len(_rows(kind=changes.LIBRARY_RESTRUCTURED)) == 2


def test_a_bare_date_follows_the_local_day_offset(tmp_path):
    store = ChangeLogStore(tmp_path / "c.jsonl")
    for at in ("2026-11-02T17:00:00+00:00", "2026-11-02T15:59:00+00:00"):
        store.append({"id": at, "at": at, "kind": "source_imported"})
    assert [r["id"][11:16] for r in store.query(tenant_id=WS, since="2026-11-03", offset_minutes=480)["changes"]] == ["17:00"]
    assert [r["id"][11:16] for r in store.query(tenant_id=WS, until="2026-11-02", offset_minutes=480)["changes"]] == ["15:59"]
    assert len(store.query(tenant_id=WS, since="2026-11-03")["changes"]) == 0


def test_changes_route_scopes_to_the_workspace_and_rejects_bad_times(monkeypatch):
    from sai.runtime.core import SaiCore

    core = SaiCore(prefer_mock=True, development_mode=True)
    changes.record_change(changes.DOMAIN_CREATED, subject_kind="domain", subject_id="mine", summary="a", tenant_id=core.workspace_id)
    changes.record_change(changes.DOMAIN_CREATED, subject_kind="domain", subject_id="theirs", summary="b", tenant_id="other-ws")
    httpd, base = _serve(monkeypatch, core)
    try:
        assert [r["subject_id"] for r in _call("GET", f"{base}/v1/changes")[1]["changes"]] == ["mine"]
        assert _call("GET", f"{base}/v1/changes?until=9999-12-31")[0] == 400
        assert _call("GET", f"{base}/v1/changes?since=2026-11-01&tz_offset_minutes=480")[0] == 200
        assert _call("GET", f"{base}/v1/changes?tz_offset_minutes=9999")[0] == 400
    finally:
        httpd.shutdown()


def test_decisions_are_logged_apart_from_proposals_and_never_twice(tmp_path):
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand")
    accepted, refused = store.append(_concept("Alpha")), store.append(_concept("Zebra"))
    store.set_status(accepted.id, "CONFIRMED")
    store.set_status(refused.id, "REJECTED")
    with pytest.raises(CandidateError):
        store.set_status(accepted.id, "CONFIRMED")
    domains = DomainCandidateStore(persist=True, persist_dir=tmp_path / "dom")
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="r1")
    domain = domains.form_or_reinforce(workspace_id=WS, label="烘焙", observation=obs)
    for _ in range(2):
        domains.confirm(domain.id, workspace_id=WS)
    other = domains.form_or_reinforce(workspace_id=WS, label="園藝", observation=obs)
    for _ in range(2):
        domains.reject(other.id, workspace_id=WS)

    def line(kind):
        return [(r["subject_id"], r["summary"]) for r in _rows(kind=kind)]

    assert line(changes.CONCEPT_CREATED)[0] == (accepted.id, "New concept: Alpha")
    assert line(changes.CONCEPT_ACCEPTED) == [(accepted.id, "Accepted concept: Alpha")]
    assert line(changes.CONCEPT_REJECTED) == [(refused.id, "Rejected concept: Zebra")]
    assert line(changes.DOMAIN_ACCEPTED) == [(domain.id, "Accepted domain: 烘焙")]
    assert line(changes.DOMAIN_REJECTED) == [(other.id, "Rejected domain: 園藝")]
    assert len(_rows(kind="concept_created,domain_created")) == 4
    both = ChangeLogStore().query(tenant_id=WS, kind="concept_accepted,concept_rejected")
    assert both["counts"] == {"concept_accepted": 1, "concept_rejected": 1}


def test_an_unpersisted_store_logs_no_decision():
    store = KnowledgeCandidateStore(persist=False)
    store.set_status(store.append(_concept("Quiet")).id, "CONFIRMED")
    domains = DomainCandidateStore(persist=False)
    domains.confirm(
        domains.form_or_reinforce(
            workspace_id=WS,
            label="靜",
            observation=DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="r"),
        ).id,
        workspace_id=WS,
    )
    assert _rows() == []

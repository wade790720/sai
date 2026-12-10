"""The primary region of a source is derived from the one classification (regions and placements).

The five cases of the single-classification report, section 1.2: automatic placement, a renamed region,
an Owner move, a source in two regions, and a source with no placement.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate
from sai.cognition.universe import UniverseRef
from sai.jsonl_store import append_jsonl_line
from sai.knowledge.models import Source, SourceKind
from sai.runtime.core import SaiCore
from sai.runtime.domain_candidate import DomainObservation, SupportKind
from sai.runtime.domain_placement import PlacementObservation
from sai.vocabulary import REJECTED_STATUS

WS = "workspace.local-default"


@pytest.fixture()
def core() -> SaiCore:
    return SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS)


def _region(core: SaiCore, label: str):
    return core.domain_candidates.form_or_reinforce(workspace_id=WS, label=label, observation=DomainObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref=f"form:{label}", explicit_user_named=True))


def _source(core: SaiCore, sid: str, title: str) -> str:
    core.library.add(Source(id=sid, source_kind=SourceKind.ARTICLE, title=title))
    return sid


def _place(core: SaiCore, ref: str, region_id: str, *observations: str) -> None:
    """Region formation's automatic write: one observation per independent source."""
    for obs in observations:
        core.domain_placements.record_or_reinforce(workspace_id=WS, knowledge_ref=ref, domain_ref=region_id,
                                                   observation=PlacementObservation(
                                                       support_kind=SupportKind.SOURCE_GROUNDED_SIGNAL,
                                                       observation_ref=obs, reason="formation"))


def _concept(core: SaiCore, title: str, sid: str) -> str:
    return core.growth.candidates.append(KnowledgeCandidate(
        kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace(WS), title=title, source_refs=[sid])).id


def _groups(core: SaiCore) -> dict:
    return {g["name"]: [s["id"] for s in g["sources"]] for g in core.library.tree()["groups"]}


def _graph_regions(core: SaiCore) -> dict:
    return core.world_graph.build()["source_regions"]


def test_automatic_placement_through_a_concept(core):
    pricing = _region(core, "定價")
    sid = _source(core, "source.ingest.a", "A")
    _place(core, _concept(core, "定價概念", sid), pricing.id, "source:a")
    assert core.library.page(sid)["primary_region"] == {"id": pricing.id, "name": "定價"}
    assert _groups(core) == {"定價": [sid], "未歸屬": []}
    assert _graph_regions(core)[sid] == {"primary_region_id": pricing.id, "other_region_ids": []}
    assert [row["id"] for row in core.library.list_sources(region_id=pricing.id)] == [sid]


def test_region_rename_shows_one_name_in_the_library_and_the_star_map(core):
    growth = _region(core, "成長")
    sid = _source(core, "source.ingest.b", "B")
    _place(core, sid, growth.id, "source:b")
    core.domain_candidates.set_display_name(growth.id, workspace_id=WS, name="成長策略")

    graph = core.world_graph.build()
    star_map_name = next(d["display_name"] for d in graph["domains"] if d["id"] == growth.id)
    assert star_map_name == "成長策略"
    assert graph["source_regions"][sid]["primary_region_id"] == growth.id
    assert core.library.tree()["groups"][0]["name"] == star_map_name
    assert core.library.page(sid)["primary_region"]["name"] == star_map_name
    assert core.library.list_sources()[0]["primary_region"]["name"] == star_map_name


def test_owner_move_is_one_placement_and_detaches_the_previous_owner_one(core):
    pricing, project, other = _region(core, "定價"), _region(core, "我的專案"), _region(core, "行銷")
    sid = _source(core, "source.ingest.c", "C")
    _place(core, sid, pricing.id, "source:c1", "source:c2", "source:c3")

    first = core.library.move_to_region(sid, project.id)
    assert first["detached"] is None
    assert core.library.page(sid)["primary_region"]["id"] == project.id
    assert [r["id"] for r in core.library.page(sid)["also_in"]] == [pricing.id]

    second = core.library.move_to_region(sid, other.id)
    assert second["detached"] == first["placement"]["id"]
    assert core.domain_placements.get(first["placement"]["id"]).lifecycle == REJECTED_STATUS
    assert core.library.page(sid)["primary_region"]["id"] == other.id
    assert _groups(core)["行銷"] == [sid]
    owner_rows = [p for p in core.domain_placements.for_knowledge(workspace_id=WS, knowledge_ref=sid)
                  if p.lifecycle != REJECTED_STATUS and any(r.startswith("manual:") for r in p.observation_refs)]
    assert [p.domain_ref for p in owner_rows] == [other.id]
    assert _graph_regions(core)[sid]["primary_region_id"] == other.id

    again = core.library.move_to_region(sid, other.id)
    assert again["detached"] is None and again["placement"]["id"] == second["placement"]["id"]
    with pytest.raises(ValueError, match="region_not_found"):
        core.library.move_to_region(sid, "dom_missing")
    assert core.library.move_to_region("source.ingest.nobody", other.id) is None


def test_a_source_in_two_regions_takes_the_most_support_and_a_tie_takes_the_oldest(core):
    pricing, growth = _region(core, "定價"), _region(core, "成長")
    sid = _source(core, "source.ingest.e", "E")
    concept = _concept(core, "兩邊都談", sid)
    _place(core, concept, growth.id, "source:e1", "source:e2")
    _place(core, sid, pricing.id, "source:e3")
    page = core.library.page(sid)
    assert page["primary_region"]["id"] == growth.id
    assert [r["id"] for r in page["also_in"]] == [pricing.id]

    tie = _source(core, "source.ingest.f", "F")
    _place(core, tie, growth.id, "source:f1")
    _place(core, tie, pricing.id, "source:f2")
    assert core.library.page(tie)["primary_region"]["id"] == pricing.id
    assert _graph_regions(core)[tie] == {"primary_region_id": pricing.id, "other_region_ids": [growth.id]}


def test_no_placement_is_unplaced_and_unplaced_is_never_stored(core):
    _region(core, "定價")
    sid = _source(core, "source.ingest.g", "G")
    assert core.library.page(sid)["primary_region"] is None
    assert core.library.tree()["groups"][-1] == {"region_id": None, "name": "未歸屬", "count": 1,
                                                 "sources": [{"id": sid, "title": "G"}]}
    assert _graph_regions(core)[sid] == {"primary_region_id": None, "other_region_ids": []}
    assert "未歸屬" not in core.library.file.read_text(encoding="utf-8")
    assert [d.label for d in core.domain_candidates.list_all(workspace_id=WS)] == ["定價"]


def test_a_rejected_region_and_a_detached_placement_place_nothing(core):
    gone, kept = _region(core, "舊"), _region(core, "新")
    sid = _source(core, "source.ingest.h", "H")
    _place(core, sid, gone.id, "source:h1", "source:h2")
    _place(core, sid, kept.id, "source:h3")
    core.domain_candidates.reject(gone.id, workspace_id=WS, reason="不用")
    assert core.library.page(sid)["primary_region"]["id"] == kept.id
    placement = core.domain_placements.for_knowledge(workspace_id=WS, knowledge_ref=sid)
    core.domain_placements.detach(next(p.id for p in placement if p.domain_ref == kept.id))
    assert core.library.page(sid)["primary_region"] is None


def test_old_shelf_rows_still_load(core, tmp_path: Path):
    """Version-1 rows carry domain and topic; they load, keep the Owner's name, and classify nothing."""
    pricing = _region(core, "定價")
    library = core.library
    library._cache["source.ingest.old"] = Source(id="source.ingest.old", source_kind=SourceKind.ARTICLE, title="原名")
    library.file.parent.mkdir(parents=True, exist_ok=True)
    for row in ({"source_id": "source.ingest.old", "domain": "未分類", "topic": "檔案", "by": "sai",
                 "at": "2026-10-01T00:00:00+00:00", "reason": "intake"},
                {"source_id": "source.ingest.old", "domain": "我的", "topic": "", "by": "owner",
                 "at": "2026-10-02T00:00:00+00:00", "reason": "rename", "title": "主人取的名"}):
        append_jsonl_line(library.file, json.dumps(row, ensure_ascii=False))
    _place(core, "source.ingest.old", pricing.id, "source:old")

    assert library.page("source.ingest.old")["title"] == "主人取的名"
    assert library.page("source.ingest.old")["primary_region"]["name"] == "定價"
    assert _groups(core) == {"定價": ["source.ingest.old"], "未歸屬": []}
    assert library.add("source.ingest.old") is not None
    assert len(library.file.read_text(encoding="utf-8").splitlines()) == 2


def test_a_same_bytes_copy_does_not_take_the_first_copys_owner_placement(core):
    first_region, second_region = _region(core, "First"), _region(core, "Second")
    v1 = _source(core, "source.ingest.v1", "V1")
    core.library.add(Source(id="source.ingest.c2", source_kind=SourceKind.ARTICLE, title="C2",
                            metadata={"same_bytes_as": v1}))
    core.library.move_to_region(v1, first_region.id)
    moved = core.library.move_to_region("source.ingest.c2", second_region.id)
    assert moved["detached"] is None
    assert core.library.page(v1)["primary_region"]["id"] == first_region.id
    assert core.library.page("source.ingest.c2")["primary_region"]["id"] == second_region.id


OTHER = "workspace.other"


def test_another_workspaces_regions_and_placements_never_enter_the_index(core):
    ours = _region(core, "定價")
    theirs = core.domain_candidates.form_or_reinforce(workspace_id=OTHER, label="外人", observation=DomainObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="form:外人", explicit_user_named=True))
    sid = _source(core, "source.ingest.w", "W")
    for region_id, obs in ((theirs.id, "source:w1"), (theirs.id, "source:w2"), (ours.id, "source:w3")):
        core.domain_placements.record_or_reinforce(workspace_id=OTHER, knowledge_ref=sid, domain_ref=region_id,
                                                   observation=PlacementObservation(
                                                       support_kind=SupportKind.SOURCE_GROUNDED_SIGNAL,
                                                       observation_ref=obs, reason="formation"))
    index = core.library.region_index()
    assert theirs.id not in index.names and sid not in index.primary
    assert core.library.page(sid)["primary_region"] is None
    assert _groups(core) == {"定價": [], "未歸屬": [sid]}
    assert _graph_regions(core)[sid] == {"primary_region_id": None, "other_region_ids": []}


def test_a_move_to_a_rejected_or_foreign_region_is_refused(core):
    rejected = _region(core, "舊")
    core.domain_candidates.reject(rejected.id, workspace_id=WS, reason="不用")
    theirs = core.domain_candidates.form_or_reinforce(workspace_id=OTHER, label="外人", observation=DomainObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="form:外人", explicit_user_named=True))
    sid = _source(core, "source.ingest.r", "R")
    for region_id in (rejected.id, theirs.id):
        with pytest.raises(ValueError, match="region_not_found"):
            core.library.move_to_region(sid, region_id)
    assert core.domain_placements.for_knowledge(workspace_id=WS, knowledge_ref=sid) == []
    assert core.domain_placements.for_knowledge(workspace_id=OTHER, knowledge_ref=sid) == []


def _node(core: SaiCore, concept_id: str) -> tuple[dict, dict]:
    graph = core.world_graph.build()
    return next(n for n in graph["knowledge_nodes"] if n["id"] == concept_id), graph


def test_a_concept_without_a_placement_shows_in_its_sources_region(core):
    """SAI-554: growth and accepting an organise proposal place the source, never the concept."""
    care = _region(core, "護理")
    sid = _source(core, "source.ingest.n", "N")
    core.library.move_to_region(sid, care.id)
    concept = _concept(core, "高血壓護理", sid)
    node, graph = _node(core, concept)
    assert node["domain_placements"] == [] and node["derived_region_ids"] == [care.id]
    assert graph["metadata"]["unassigned_knowledge_count"] == 0
    assert [p["knowledge_ref"] for p in graph["placements"]] == [], "a derived region writes no placement"

    other = _region(core, "營養")
    core.library.move_to_region(sid, other.id)
    assert _node(core, concept)[0]["derived_region_ids"] == [other.id]


def test_a_concepts_own_placement_wins_over_its_sources_region(core):
    care, food = _region(core, "護理"), _region(core, "營養")
    sid = _source(core, "source.ingest.o", "O")
    core.library.move_to_region(sid, care.id)
    concept = _concept(core, "飲食", sid)
    _place(core, concept, food.id, "source:o1")
    node, _graph = _node(core, concept)
    assert [p["domain_ref"] for p in node["domain_placements"]] == [food.id]
    assert node["derived_region_ids"] == []


def test_a_concept_citing_sources_in_two_regions_shows_in_both(core):
    care, food = _region(core, "護理"), _region(core, "營養")
    a, b = _source(core, "source.ingest.p", "P"), _source(core, "source.ingest.q", "Q")
    core.library.move_to_region(b, food.id)
    core.library.move_to_region(a, care.id)
    concept = core.growth.candidates.append(
        KnowledgeCandidate(
            kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace(WS), title="兩邊", source_refs=[b, a]
        )
    ).id
    lone = _concept(core, "無處", _source(core, "source.ingest.s", "S"))
    graph = core.world_graph.build()
    nodes = {n["id"]: n for n in graph["knowledge_nodes"]}
    assert nodes[concept]["derived_region_ids"] == [care.id, food.id], "regions in creation order"
    assert nodes[lone]["derived_region_ids"] == []
    assert graph["metadata"]["unassigned_knowledge_count"] == 1


def test_a_concept_the_owner_removed_from_its_last_region_stays_unplaced(core):
    """SAI-554 fix round 1: a detached placement is the Owner's decision; the sources' region does not come back."""
    care = _region(core, "護理")
    sid = _source(core, "source.ingest.r", "R")
    core.library.move_to_region(sid, care.id)
    concept = _concept(core, "移出後", sid)
    _place(core, concept, care.id, "source:r1")
    (row,) = core.domain_placements.for_knowledge(workspace_id=WS, knowledge_ref=concept)
    core.domain_placements.detach(row.id)
    node, graph = _node(core, concept)
    assert node["domain_placements"] == [] and node["derived_region_ids"] == []
    assert graph["metadata"]["unassigned_knowledge_count"] == 1


def test_a_concept_placed_only_in_a_deleted_region_shows_in_its_sources_region(core):
    """SAI-558 N1: deleting a region is not the Owner removing the concept, so its sources' region shows."""
    gone, kept = _region(core, "刪掉"), _region(core, "護理")
    sid = _source(core, "source.ingest.t", "T")
    core.library.move_to_region(sid, kept.id)
    concept = _concept(core, "跟著來源", sid)
    _place(core, concept, gone.id, "source:t1")
    core.domain_candidates.reject(gone.id, workspace_id=WS)
    node, graph = _node(core, concept)
    assert node["domain_placements"] == [] and node["derived_region_ids"] == [kept.id]
    assert graph["metadata"]["unassigned_knowledge_count"] == 0

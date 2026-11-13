"""LIB-IDEAL-004 step 1: one document is one independent source. tmp_path fixtures only; no model calls."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.growth import GrowthDelta
from sai.cognition.growth_engine import GrowthOutcome
from sai.cognition.universe import UniverseRef
from sai.knowledge.independence import KeyResolver, source_independence_key
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.citations import build_citation_catalog
from sai.runtime.domain_candidate import DomainCandidateStore
from sai.runtime.domain_formation import DomainFormationService
from sai.runtime.domain_signal import DomainSignalStore
from sai.runtime.discovery import _keys_by_source
from sai.runtime.epistemics import group_independence
from sai.runtime.growth_service import GrowthService
from sai.runtime.world_router import WorldRouterOutcome
from tests.knowledge.test_source_revisions import PAGES, WS, _drop, _setup, _sid
from tests.test_runtime_chat_003b import make_pdf

A = make_pdf(PAGES)
B = make_pdf(PAGES[:2] + ["The launch budget is 9100 dollars."])
C = make_pdf(["A different handout about hiring."])


def _key(library, item) -> str:
    sid = _sid(item)
    return source_independence_key(library._find_source(sid).metadata, sid)


def test_two_versions_of_one_document_are_one_source(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    v2 = _drop(service, {"d/r.pdf": B})["d/r.pdf"]
    assert v1["independence_key"] == v2["independence_key"] == _sid(v1)  # the document root
    assert _key(library, v1) == _key(library, v2) == library.document_root(_sid(v2))


def test_an_exact_copy_in_another_folder_is_one_source(tmp_path: Path):
    library, service = _setup(tmp_path)
    first = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    copy = _drop(service, {"other/x.pdf": A})["other/x.pdf"]
    assert copy["same_bytes_as"] == _sid(first)
    assert _key(library, copy) == _key(library, first) == _sid(first)


def test_two_documents_in_one_folder_are_two_sources(tmp_path: Path):
    library, service = _setup(tmp_path)
    items = _drop(service, {"course/01.pdf": A, "course/02.pdf": C})
    assert _key(library, items["course/01.pdf"]) != _key(library, items["course/02.pdf"])


def test_a_stored_folder_key_is_read_as_the_document_root():
    """Rows staged before LIB-IDEAL-004 keep collection:<id>:<folder>; reads never group by it."""
    folder = "collection:col_x:Course"
    assert source_independence_key({"independence_key": folder}, "source.ingest.a") == "source.ingest.a"
    assert source_independence_key({"independence_key": folder, "lineage": "source.ingest.v1"},
                                   "source.ingest.v2") == "source.ingest.v1"
    assert source_independence_key({"independence_key": folder, "same_bytes_as": "source.ingest.a"},
                                   "source.ingest.b") == "source.ingest.a"
    youtube = {"source_envelope": {"external_ref": "youtube:abc"}}
    assert source_independence_key(youtube, "source.ingest.y") == "youtube:abc"
    assert source_independence_key({}, None) is None


def test_a_revision_of_an_old_folder_keyed_row_takes_the_root(tmp_path: Path):
    """An old state file is not rewritten; the next version still gets the document root."""
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    for path in (tmp_path / "c" / "state").glob("*.json"):  # make the fixture look like an old import
        state = json.loads(path.read_text(encoding="utf-8"))
        for item in state["items"]:
            item["independence_key"] = "collection:old:d"
        path.write_text(json.dumps(state), encoding="utf-8")
    v2 = _drop(service, {"d/r.pdf": B})["d/r.pdf"]
    copy = _drop(service, {"e/r.pdf": A})["e/r.pdf"]
    assert v2["revision"] == 2 and v2["independence_key"] == _sid(v1)
    assert copy["independence_key"] == _sid(v1)


def test_chat_citations_group_two_versions_as_one_source(tmp_path: Path):
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    v2 = _drop(service, {"d/r.pdf": B})["d/r.pdf"]
    other = _drop(service, {"d/o.pdf": C})["d/o.pdf"]
    ids = [_sid(x) for x in (v1, v2, other)]
    meta = {sid: library._find_source(sid).metadata for sid in ids}
    catalog = build_citation_catalog([{"source_id": sid, "title": sid} for sid in ids], metadata_by_source=meta)
    assert group_independence(catalog) == {_sid(v1): ["S1", "S2"]}
    assert len({entry["independence_key"] for entry in catalog}) == 2


def _formation():
    domains = DomainCandidateStore(persist=False)
    formation = DomainFormationService(workspace_id=WS, personal_context=PersonalContextStore(persist=False),
                                       domain_signals=DomainSignalStore(persist=False), domain_candidates=domains,
                                       knowledge_candidates=KnowledgeCandidateStore(persist=False), enabled=True)
    concept = KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace(WS), title="季報",
                                 payload={"canonical_name": "季報"}, provenance={"origin": "SOURCE_GROUNDED"})
    return formation, domains, GrowthOutcome(delta=GrowthDelta(concepts_added=1), created=[concept])


def test_domain_formation_needs_two_documents_not_two_versions(tmp_path: Path):
    # Source growth only records candidates; a conversation turn naming the label counts its sources.
    library, service = _setup(tmp_path)
    v1 = _drop(service, {"d/r.pdf": A})["d/r.pdf"]
    v2 = _drop(service, {"d/r.pdf": B})["d/r.pdf"]
    copy = _drop(service, {"e/r.pdf": A})["e/r.pdf"]
    other = _drop(service, {"d/o.pdf": C})["d/o.pdf"]
    formation, domains, outcome = _formation()
    for n, item in enumerate((v1, v2, copy)):
        formation.evaluate_source_growth(outcome, source_ref=_key(library, item), run_id=f"r{n}")
    assert formation.evaluate_turn(WorldRouterOutcome(domain_signals_written=[{"label": "季報"}])).formed == []
    assert domains.list_active(workspace_id=WS) == []
    formation.evaluate_source_growth(outcome, source_ref=_key(library, other), run_id="r9")
    assert formation.evaluate_turn(WorldRouterOutcome(domain_signals_written=[{"label": "季報"}])).formed
    assert len(domains.list_active(workspace_id=WS)) == 1


# -- rows stored before LIB-IDEAL-004 (read at read time, never rewritten) ----------------------

OLD = "collection:col_old:Course"
A1, A2, B1 = "source.ingest.a1", "source.ingest.a2", "source.ingest.b1"


def _src(sid, **meta):
    return SimpleNamespace(id=sid, metadata=meta)


def test_domain_formation_old_signal_folder_key_plus_new_version_counts_once():
    """An old signal holds A's folder key; A's next version adds A's root. One document: no domain."""
    sources = [_src(A1, independence_key=OLD), _src(A2, independence_key=A1, lineage=A1)]
    formation, domains, outcome = _formation()
    formation.key_resolver = lambda: KeyResolver(sources)
    formation.evaluate_source_growth(outcome, source_ref=OLD, run_id="old")
    formation.evaluate_source_growth(outcome, source_ref=source_independence_key(sources[1].metadata, A2), run_id="new")
    assert formation.evaluate_turn(WorldRouterOutcome(domain_signals_written=[{"label": "季報"}])).formed == []
    assert domains.list_active(workspace_id=WS) == []


def test_a_folder_key_shared_by_two_documents_stays_its_own_source():
    resolver = KeyResolver([_src(A1, independence_key=OLD), _src(B1, independence_key=OLD)])
    assert resolver.keys([OLD, A1]) == [OLD, A1]  # unresolved: one source, never merged with A or B
    assert resolver.key(OLD, source_id=B1) == B1  # the row's own source resolves it


def test_candidate_evidence_count_reads_an_old_folder_ref_as_its_document():
    sources = [_src(A1, independence_key=OLD), _src(A2, independence_key=A1, lineage=A1), _src(B1, independence_key=OLD)]
    growth = GrowthService(workspace_id=WS)
    growth.key_resolver = lambda: KeyResolver(sources)
    concept = KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace(WS), title="季報",
                                 payload={"canonical_name": "季報"}, provenance={"origin": "SOURCE_GROUNDED"},
                                 source_refs=[OLD, A1], run_id="a1")
    growth.candidates.append(concept)
    nodes = {n["id"]: n for n in growth.list_knowledge_nodes()}
    assert nodes[concept.id]["independent_source_count"] == 1
    assert growth.get_candidate(concept.id)["independent_source_count"] == 1


def test_candidate_count_chat_ref_of_v2_plus_activation_root_is_one():
    """A concept from A v1's activation (ref A1), reinforced in chat citing A v2 (ref = source id A2)."""
    sources = [_src(A1), _src(A2, independence_key=A1, lineage=A1)]
    growth = GrowthService(workspace_id=WS)
    growth.key_resolver = lambda: KeyResolver(sources)
    concept = KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace(WS), title="季報",
                                 payload={"canonical_name": "季報"}, provenance={"origin": "SOURCE_GROUNDED"},
                                 source_refs=[A1, A2], run_id="a1")
    growth.candidates.append(concept)
    assert growth.get_candidate(concept.id)["independent_source_count"] == 1


def _one_document_growth():
    sources = [_src(A1), _src(A2, independence_key=A1, lineage=A1)]
    growth = GrowthService(workspace_id=WS)
    growth.key_resolver = lambda: KeyResolver(sources)
    concept = KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace(WS), title="季報",
                                 payload={"id": "concept.季報", "canonical_name": "季報"},
                                 provenance={"origin": "SOURCE_GROUNDED"}, source_refs=[A1, A2], run_id="a1")
    growth.candidates.append(concept)
    return growth, concept.id


def test_confirm_response_counts_one_document_once():
    growth, cid = _one_document_growth()
    assert growth.confirm(cid)["independent_source_count"] == 1


def test_revise_response_counts_one_document_once():
    growth, cid = _one_document_growth()
    view = growth.revise(cid, fields={"description": "每季的財務報告。"}, expected_revision=0)
    assert view["changed"] and view["independent_source_count"] == 1


def test_reject_response_counts_one_document_once():
    growth, cid = _one_document_growth()
    assert growth.reject(cid)["independent_source_count"] == 1


def test_domain_groups_are_served_resolved_and_stored_raw():
    """A domain formed before LIB-IDEAL-004 from A (folder key) and G; A's v2 then adds A's root.

    A conversation turn naming the label forms it once without the resolver (stores raw OLD+G1),
    then reinforces it after A's v2 with the resolver.
    """
    G1 = "source.ingest.g1"
    sources = [_src(A1, independence_key=OLD), _src(A2, independence_key=A1, lineage=A1), _src(G1)]
    formation, domains, outcome = _formation()
    formation.evaluate_source_growth(outcome, source_ref=OLD, run_id="old-a")  # no resolver: as before the change
    formation.evaluate_source_growth(outcome, source_ref=G1, run_id="old-g")
    assert formation.evaluate_turn(WorldRouterOutcome(domain_signals_written=[{"label": "季報"}])).formed  # stores raw OLD + G1
    formation.key_resolver = lambda: KeyResolver(sources)
    formation.evaluate_source_growth(outcome, source_ref=source_independence_key(sources[1].metadata, A2), run_id="new")
    assert formation.evaluate_turn(WorldRouterOutcome(domain_signals_written=[{"label": "季報"}])).formed  # reinforces with resolved A1
    [domain] = domains.list_active(workspace_id=WS)
    assert len(domain.independence_groups) == 3  # the stored row is not rewritten
    assert domain.to_safe_dict(KeyResolver(sources))["independence_groups"] == [A1, G1]
    assert len(domain.to_safe_dict()["independence_groups"]) == 3  # persistence writes the raw row


def test_resolver_edges():
    assert KeyResolver().keys([OLD, OLD, "", None]) == [OLD]
    assert KeyResolver([], find=lambda sid: None).key(OLD, source_id=A1) == OLD  # a deleted source
    bad = KeyResolver([_src(A1, independence_key=OLD), SimpleNamespace(id="", metadata={}),
                       SimpleNamespace(id="x", metadata=None)])
    assert bad.key(OLD) == A1
    assert KeyResolver([_src(f"source.ingest.n{i}", independence_key=OLD) for i in range(50)]).key(OLD) == OLD
    assert KeyResolver([_src(A2, lineage=A1)]).key(A2) == A1  # a known source id is its document
    assert KeyResolver().key("youtube:abc") == "youtube:abc"


def _old_folder(tmp_path: Path):
    """Two different documents staged before LIB-IDEAL-004 in one folder, and a concept grown only from A."""
    library, service = _setup(tmp_path)
    items = _drop(service, {"course/a.pdf": A, "course/b.pdf": C})
    a, b = _sid(items["course/a.pdf"]), _sid(items["course/b.pdf"])
    for sid in (a, b):
        source = library._find_source(sid)
        library._cache[sid] = source.model_copy(update={"metadata": {**source.metadata, "independence_key": OLD}})
    store = KnowledgeCandidateStore(persist=False)
    store.append(KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace(WS), title="招募",
                                    payload={"canonical_name": "招募"}, provenance={"origin": "SOURCE_GROUNDED"},
                                    source_refs=[OLD], run_id=items["course/a.pdf"]["run_id"]))
    library.candidates = store
    return library, store, a, b


def test_an_old_folder_key_does_not_show_a_on_bs_source_page(tmp_path: Path):
    library, _store, a, b = _old_folder(tmp_path)
    assert [c["title"] for c in library.page(a)["concepts"]] == ["招募"]
    assert library.page(b)["concepts"] == []


def test_an_old_folder_key_does_not_link_b_in_discovery(tmp_path: Path):
    library, store, a, b = _old_folder(tmp_path)
    bundle = SimpleNamespace(concepts=[], sources=[library._find_source(a), library._find_source(b)])
    core = SimpleNamespace(workspace_id=WS, growth=SimpleNamespace(candidates=store),
                           knowledge=SimpleNamespace(list_bundles=lambda scope_id=None: [bundle]))
    keys = _keys_by_source(core)
    assert a in keys and b not in keys

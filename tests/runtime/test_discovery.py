"""TRIGGERED-DISCOVERY-001: a shared concept across domains, and no model call."""

import pytest

from sai.cognition.candidates import CandidateKind
from sai.cognition.universe import UniverseRef
from sai.runtime.discovery import _keys_by_source, collect, hints
from sai.vocabulary import REJECTED_STATUS


class _Concept:
    def __init__(self, name, aliases, refs):
        self.canonical_name = name
        self.aliases = aliases
        self.source_refs = refs
        self.status = "ACTIVE"
        self.metadata = {}


class _Source:
    def __init__(self, sid, independence_key=None, external_ref=None):
        self.id = sid
        self.metadata = {}
        if independence_key:
            self.metadata["independence_key"] = independence_key
        if external_ref:
            self.metadata["source_envelope"] = {"external_ref": external_ref}


class _Bundle:
    def __init__(self, concepts, sources=None):
        self.concepts = concepts
        self.sources = sources or []


class _Knowledge:
    def __init__(self, concepts, sources=None):
        self.concepts = concepts
        self.sources = sources or []

    def list_bundles(self, *, scope_id=None):
        return [_Bundle(self.concepts, self.sources)]


class _Library:
    def __init__(self, rows):
        self.rows = rows

    def list_sources(self, region_id="", q=""):
        return list(self.rows)


class _Router:
    def __init__(self):
        self.calls = 0

    def generate_request(self, *args, **kwargs):
        self.calls += 1
        raise AssertionError("discovery must not call a model")


class _Candidate:
    def __init__(self, title, aliases, refs, *, status="CANDIDATE", merged_into=None, workspace="workspace.local-default"):
        self.id = f"cand_{title}"
        self.title = title
        self.payload = {"aliases": aliases}
        self.source_refs = refs
        self.status = status
        self.metadata = {"merged_into": merged_into} if merged_into else {}
        self.kind = CandidateKind.CONCEPT
        self.owner = UniverseRef.for_workspace(workspace)


class _CandidateStore:
    def __init__(self, rows):
        self.rows = rows

    def list(self, **kwargs):
        return list(self.rows)


def _core(concepts, rows, candidates=None, sources=None):
    core = type("Core", (), {})()
    core.workspace_id = "workspace.local-default"
    core.knowledge = _Knowledge(concepts, sources)
    core.library = _Library(rows)
    core.router = _Router()
    if candidates is not None:
        core.growth = type("Growth", (), {"candidates": _CandidateStore(candidates)})()
    return core


ROWS = [
    {"id": "source.price", "title": "定價筆記", "primary_region": {"id": "dom_p", "name": "定價"}},
    {"id": "source.market", "title": "行銷筆記", "primary_region": {"id": "dom_m", "name": "行銷"}},
]


def test_a_shared_concept_across_domains_yields_one_hint():
    core = _core([_Concept("定價", ["定价"], ["source.price", "source.market"])], ROWS)
    found = collect(core, "我的定價該怎麼看", [{"source_id": "source.price"}])
    assert [item["source_id"] for item in found] == ["source.market"]
    assert core.router.calls == 0


def test_no_shared_concept_yields_nothing():
    core = _core([
        _Concept("定價", [], ["source.price"]),
        _Concept("通路", [], ["source.market"]),
    ], ROWS)
    assert collect(core, "我的定價該怎麼看", [{"source_id": "source.price"}]) == []


def test_a_tie_between_two_domains_yields_nothing():
    hits = [
        {"source_id": "a", "domain": "定價", "keys": {"定价"}},
        {"source_id": "b", "domain": "行銷", "keys": {"定价"}},
    ]
    catalog = [{"source_id": "c", "domain": "成本", "title": "成本", "keys": {"定价"}, "score": 1}]
    assert hints(hits, catalog) == []


SOURCES = [
    _Source("source.price", independence_key="collection:c1:定價"),
    _Source("source.price-b", independence_key="collection:c1:定價"),
    _Source("source.market", external_ref="memo:market"),
]
PRICE_ROWS = ROWS + [{"id": "source.price-b", "title": "定價附錄", "primary_region": {"id": "dom_p", "name": "定價"}}]


def test_no_concepts_and_no_candidates_yields_nothing():
    core = _core([], ROWS, candidates=[])
    assert collect(core, "我的定價該怎麼看", [{"source_id": "source.price"}]) == []
    assert core.router.calls == 0


def test_a_candidate_shared_across_domains_yields_one_hint():
    candidate = _Candidate("定價", ["定价"], ["source.price", "collection:c1:定價", "memo:market"])
    core = _core([], PRICE_ROWS, candidates=[candidate], sources=SOURCES)
    keys = _keys_by_source(core)
    assert keys["source.price"] == keys["source.market"]
    assert "source.price-b" not in keys  # LIB-IDEAL-004: a shared folder key reaches no other document
    found = collect(core, "我的定價該怎麼看", [{"source_id": "source.price"}])
    assert [item["source_id"] for item in found] == ["source.market"]
    assert core.router.calls == 0


@pytest.mark.parametrize("kind, payload", [
    (CandidateKind.REINFORCEMENT, {"target_ref": "cand_定價"}),
    (CandidateKind.EVIDENCE, {"target_ref": "concept.定價"}),
    (CandidateKind.RELATION, {"source_ref": "cand_定價", "target_ref": "cand_gone"}),
])
def test_a_source_linked_to_another_sources_concept_yields_one_hint(kind, payload):
    concept = _Candidate("定價", [], ["source.price"])
    concept.payload["id"] = "concept.定價"
    link = _Candidate("link", [], ["source.market"])
    link.kind, link.payload = kind, payload
    core = _core([], PRICE_ROWS, candidates=[link, concept], sources=SOURCES)
    found = collect(core, "我的定價該怎麼看", [{"source_id": "source.price"}])
    assert [item["source_id"] for item in found] == ["source.market"]
    for row in (concept, link):
        row.status = REJECTED_STATUS
        assert collect(core, "我的定價該怎麼看", [{"source_id": "source.price"}]) == []
        row.status = "CANDIDATE"


def test_rejected_and_merged_candidates_do_not_count():
    rejected = _Candidate("定價", [], ["collection:c1:定價", "memo:market"], status=REJECTED_STATUS)
    merged = _Candidate("定價", [], ["collection:c1:定價", "memo:market"], merged_into="cand.keep")
    core = _core([], PRICE_ROWS, candidates=[rejected, merged], sources=SOURCES)
    assert collect(core, "我的定價該怎麼看", [{"source_id": "source.price"}]) == []


def test_another_workspaces_candidate_does_not_count():
    foreign = _Candidate(
        "定價", [], ["collection:c1:定價", "memo:market"], workspace="workspace.other"
    )
    core = _core([], PRICE_ROWS, candidates=[foreign], sources=SOURCES)
    assert collect(core, "我的定價該怎麼看", [{"source_id": "source.price"}]) == []


def test_at_most_two_hints_and_the_higher_score_wins():
    hits = [{"source_id": "a", "domain": "定價", "keys": {"定价"}}]
    catalog = [
        {"source_id": "b", "domain": "行銷", "title": "乙", "keys": {"定价"}, "score": 1},
        {"source_id": "c", "domain": "成本", "title": "丙", "keys": {"定价"}, "score": 3},
        {"source_id": "d", "domain": "渠道", "title": "丁", "keys": {"定价"}, "score": 2},
    ]
    assert [item["source_id"] for item in hints(hits, catalog)] == ["c", "d"]


def test_a_source_the_answer_used_or_without_a_region_is_no_hint():
    core = _core(
        [_Concept("定價", [], ["source.price", "source.price-b", "source.market", "source.loose", "source.cost"])],
        PRICE_ROWS
        + [
            {"id": "source.loose", "title": "未歸屬筆記", "primary_region": None},
            {"id": "source.cost", "title": "成本筆記", "primary_region": {"id": "dom_c", "name": "成本"}},
        ],
    )
    used = [{"source_id": sid} for sid in ("source.price", "source.price-b", "source.market")]
    assert [item["source_id"] for item in collect(core, "定價", used)] == ["source.cost"]


def test_an_answer_without_sources_reads_no_shelf():
    core = _core([], ROWS)
    core.library.list_sources = core.knowledge.list_bundles = None
    assert collect(core, "我的定價該怎麼看", []) == []

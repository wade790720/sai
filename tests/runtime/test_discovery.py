"""TRIGGERED-DISCOVERY-001: a shared concept across domains, and no model call."""

from sai.runtime.discovery import collect, hints
from sai.runtime.question_type import PERSONAL, WORLD


class _Concept:
    def __init__(self, name, aliases, refs):
        self.canonical_name = name
        self.aliases = aliases
        self.source_refs = refs
        self.status = "ACTIVE"
        self.metadata = {}


class _Bundle:
    def __init__(self, concepts):
        self.concepts = concepts


class _Knowledge:
    def __init__(self, concepts):
        self.concepts = concepts

    def list_bundles(self, *, scope_id=None):
        return [_Bundle(self.concepts)]


class _Library:
    def __init__(self, rows):
        self.rows = rows

    def list_sources(self, domain="", topic="", q=""):
        return list(self.rows)


class _Router:
    def __init__(self):
        self.calls = 0

    def generate_request(self, *args, **kwargs):
        self.calls += 1
        raise AssertionError("discovery must not call a model")


def _core(concepts, rows):
    core = type("Core", (), {})()
    core.workspace_id = "workspace.local-default"
    core.knowledge = _Knowledge(concepts)
    core.library = _Library(rows)
    core.router = _Router()
    return core


ROWS = [
    {"id": "source.price", "title": "定價筆記", "domain": "定價"},
    {"id": "source.market", "title": "行銷筆記", "domain": "行銷"},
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


def test_a_world_question_yields_nothing_and_a_tie_is_not_strong():
    hits = [
        {"source_id": "a", "domain": "定價", "keys": {"定价"}},
        {"source_id": "b", "domain": "行銷", "keys": {"定价"}},
    ]
    catalog = [{"source_id": "c", "domain": "成本", "title": "成本", "keys": {"定价"}, "score": 1}]
    assert hints(WORLD, hits, catalog) == []
    assert hints(PERSONAL, hits, catalog) == []


def test_at_most_two_hints_and_the_higher_score_wins():
    hits = [{"source_id": "a", "domain": "定價", "keys": {"定价"}}]
    catalog = [
        {"source_id": "b", "domain": "行銷", "title": "乙", "keys": {"定价"}, "score": 1},
        {"source_id": "c", "domain": "成本", "title": "丙", "keys": {"定价"}, "score": 3},
        {"source_id": "d", "domain": "渠道", "title": "丁", "keys": {"定价"}, "score": 2},
    ]
    assert [item["source_id"] for item in hints(PERSONAL, hits, catalog)] == ["c", "d"]

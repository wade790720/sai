"""Independent acceptance 2026-10-29, KNOWLEDGE-MERGE-001: a failed merge must not half-merge.

`KnowledgeCandidateStore.merge` writes each drop row (with `merged_into`) before it
checks the next drop id. When a later id is unknown or repeated, the route answers
404, but the earlier drop already points at keep while keep never received its
aliases, source refs or citation count. Lookups of the drop then resolve to a keep
that lacks the drop's provenance.

Fixed on fix/knowledge-merge-atomic: every id is checked before the first write.
"""

from __future__ import annotations

from tests.runtime.test_v15_http_e2e import _call, world  # noqa: F401 (fixture)


def _new(base: str, name: str) -> str:
    status, made = _call(f"{base}/v1/growth/candidates", {"canonical_name": name})
    assert status == 201, made
    return made["candidate"]["id"]


def _half_merged(core, drop: str, keep: str, title: str) -> bool:
    drop_row = core.growth.candidates.get(drop)
    keep_row = core.growth.candidates.get(keep)
    pointed = bool((drop_row.metadata or {}).get("merged_into"))
    folded = title in ((keep_row.payload or {}).get("aliases") or [])
    return pointed and not folded


def test_a_merge_with_an_unknown_drop_changes_nothing(world):
    base = world["base"]
    keep, good = _new(base, "甲概念"), _new(base, "乙概念")
    status, out = _call(f"{base}/v1/knowledge/merge", {"keep": keep, "drop": [good, "candidate.nope"]})
    assert status == 404, out
    assert not _half_merged(world["core"], good, keep, "乙概念")


def test_a_merge_with_a_repeated_drop_changes_nothing_or_completes(world):
    base = world["base"]
    keep, drop = _new(base, "丙概念"), _new(base, "丁概念")
    _call(f"{base}/v1/knowledge/merge", {"keep": keep, "drop": [drop, drop]})
    assert not _half_merged(world["core"], drop, keep, "丁概念")


def _untouched(core, ids: list[str]) -> list:
    return [core.growth.candidates.get(i).model_dump() for i in ids]


def test_a_refused_merge_writes_nothing(world):
    base, core = world["base"], world["core"]
    keep, good = _new(base, "戊概念"), _new(base, "己概念")
    before = _untouched(core, [keep, good])
    cases = [
        ([good, "candidate.nope"], 404),  # unknown id
        ([good, good], 400),  # duplicate id
        ([good, keep], 400),  # keep listed in drops
    ]
    for drop, expected in cases:
        status, out = _call(f"{base}/v1/knowledge/merge", {"keep": keep, "drop": drop})
        assert status == expected, (drop, out)
        assert _untouched(core, [keep, good]) == before, drop
    status, out = _call(f"{base}/v1/knowledge/merge", {"keep": keep, "drop": [good]})
    assert status == 200, out
    assert not _half_merged(core, good, keep, "己概念")
    assert core.growth.candidates.get(good).metadata["merged_into"] == keep

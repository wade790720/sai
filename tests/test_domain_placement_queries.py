"""Reads of DomainPlacementStore return every placement of the Workspace, however many it holds."""

from __future__ import annotations

from itertools import count

import pytest

from sai.runtime import domain_placement
from sai.runtime.domain_placement import DomainPlacementStore

WS = "workspace.local-default"


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> DomainPlacementStore:
    # One timestamp per write: rows written within one second would otherwise tie and keep insertion order.
    tick = count()
    monkeypatch.setattr(domain_placement, "_utcnow", lambda: f"2026-01-01T00:00:00.{next(tick):07d}+00:00")
    return DomainPlacementStore(persist=False)


def test_the_least_recent_of_many_placements_is_still_read(store: DomainPlacementStore) -> None:
    oldest = store.attach(workspace_id=WS, knowledge_ref="cand_oldest", domain_ref="dom_a")
    for n in range(2000):
        store.attach(workspace_id=WS, knowledge_ref=f"cand_{n}", domain_ref="dom_a")

    assert [p.id for p in store.for_knowledge(workspace_id=WS, knowledge_ref="cand_oldest")] == [oldest.id]
    listed = store.list_all(workspace_id=WS)
    assert len(listed) == 2001 and listed[-1].id == oldest.id


def test_list_all_still_cuts_to_a_limit_a_caller_gives(store: DomainPlacementStore) -> None:
    for n in range(5):
        store.attach(workspace_id=WS, knowledge_ref=f"cand_{n}", domain_ref="dom_a")

    assert [p.knowledge_ref for p in store.list_all(workspace_id=WS, limit=2)] == ["cand_4", "cand_3"]


def test_for_knowledge_lists_the_most_recent_placement_first_and_stays_in_its_workspace(
    store: DomainPlacementStore,
) -> None:
    store.attach(workspace_id=WS, knowledge_ref="cand_x", domain_ref="dom_a")
    store.attach(workspace_id=WS, knowledge_ref="cand_x", domain_ref="dom_b")
    store.attach(workspace_id="workspace.other", knowledge_ref="cand_x", domain_ref="dom_c")

    assert [p.domain_ref for p in store.for_knowledge(workspace_id=WS, knowledge_ref="cand_x")] == ["dom_b", "dom_a"]

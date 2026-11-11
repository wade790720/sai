"""SAI-379 measurement: `/v1/universe` lists at most 200 knowledge nodes.

`list` is newest first, so a confirmed concept older than that window is absent
from the universe payload. The world graph already scans 2000 rows. The star
map counts confirmed concepts from that wider read. This test is the evidence
that the 200 cap undercounts, and that a 2000 read still has the dropped row.
It does not raise the universe payload cap.
"""

from pathlib import Path

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.runtime.growth_service import GrowthService
from sai.runtime.world_graph import MAX_KNOWLEDGE_SCAN
from sai.vocabulary import CONFIRMED_STATUS


def test_universe_cap_drops_an_older_confirmed_concept(tmp_path: Path) -> None:
    del tmp_path
    assert MAX_KNOWLEDGE_SCAN == 2000
    source = (Path(__file__).resolve().parents[1] / "sai" / "runtime" / "server.py").read_text(encoding="utf-8")
    assert "list_knowledge_nodes(limit=200)" in source

    store = KnowledgeCandidateStore(persist=False)
    owner = UniverseRef.for_workspace("workspace.local-default")
    oldest = None
    for i in range(201):
        row = KnowledgeCandidate(
            kind=CandidateKind.CONCEPT,
            owner=owner,
            status=CONFIRMED_STATUS,
            title=f"概念 {i:04d}",
            payload={"id": f"concept.c{i}"},
            provenance={"origin": "USER_STATEMENT"},
        )
        stored = store.append(row)
        if oldest is None:
            oldest = stored.id
    assert oldest is not None

    svc = GrowthService(
        workspace_id="workspace.local-default",
        candidates=store,
        enabled=False,
        persist=False,
    )
    capped = {node["id"] for node in svc.list_knowledge_nodes(limit=200)}
    wider = [node for node in svc.list_knowledge_nodes(limit=MAX_KNOWLEDGE_SCAN) if node.get("kind") == "CONCEPT"]
    assert oldest not in capped
    assert len(capped) == 200
    assert oldest in {node["id"] for node in wider}
    assert len(wider) == 201
    assert all(node.get("lifecycle") == "CONFIRMED" for node in wider)

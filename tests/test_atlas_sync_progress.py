"""docs/atlas/sync_progress.py: the Atlas cards link to ROADMAP nodes and hold no items of their own."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("sync_progress", REPO / "docs" / "atlas" / "sync_progress.py")
assert _spec and _spec.loader
sync = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync)


def _page() -> dict:
    match = sync.BLOCK.search(sync.PAGE.read_text(encoding="utf-8"))
    assert match
    return json.loads(match.group(2))


def test_the_committed_atlas_cards_point_at_roadmap_yaml_nodes():
    nodes = yaml.safe_load((REPO / "docs" / "source" / "ROADMAP.yaml").read_text(encoding="utf-8"))["nodes"]
    assert sync.check_cards(_page()["cards"], {n["id"]: n for n in nodes}) == []


def test_a_card_item_put_back_fails_with_the_card_id():
    prog = _page()
    prog["cards"]["T-RETRIEVE"]["g"] = [["MMR 多樣性", "t"]]
    assert sync.check_cards(prog["cards"], prog["roadmap"]) == [
        "card T-RETRIEVE: has its own items (g); move them to a ROADMAP node's items"
    ]


def test_a_card_pointing_at_a_missing_node_fails_with_the_card_id():
    prog = _page()
    prog["cards"]["T-RETRIEVE"]["r"].append("no-such-node")
    assert sync.check_cards(prog["cards"], prog["roadmap"]) == [
        "card T-RETRIEVE: r 'no-such-node' is not a ROADMAP node"
    ]


def test_node_items_reach_the_snapshot_in_the_card_item_shape():
    node = {
        "id": "x",
        "title": "X",
        "status": "planned",
        "horizon": "v2",
        "scenarios": ["S05"],
        "items": [{"text": "a", "state": "half", "ticket": "SAI-1", "version": "v2"}, {"text": "b", "state": "todo"}],
    }
    assert sync.snapshot(node) == {
        "t": "X",
        "s": "planned",
        "h": "v2",
        "sc": ["S05"],
        "k": [],
        "i": [["a", "h", "SAI-1", "v2"], ["b", "t", "", ""]],
    }

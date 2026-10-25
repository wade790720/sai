"""DEV-DOCS-PORTAL-001 §4 tests 4 and 5: the ROADMAP v2 schema and its two
mapping rules against CURRENT_STATE, in scripts/validate_docs.py."""

from __future__ import annotations

import copy
import importlib.util
import json
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


vd = _load("validate_docs")


@pytest.fixture(scope="module")
def real() -> tuple[dict, dict]:
    roadmap = yaml.safe_load((REPO / "docs/source/ROADMAP.yaml").read_text(encoding="utf-8"))
    state = json.loads((REPO / "docs/source/CURRENT_STATE.json").read_text(encoding="utf-8"))
    return roadmap, state


@pytest.fixture
def roadmap(real) -> dict:
    return copy.deepcopy(real[0])


@pytest.fixture
def state(real) -> dict:
    return copy.deepcopy(real[1])


def node(roadmap: dict, node_id: str) -> dict:
    return next(n for n in roadmap["nodes"] if n["id"] == node_id)


def test_the_committed_roadmap_maps_current_state(roadmap, state):
    assert vd.validate_roadmap(roadmap, state) == []
    assert [layer["id"] for layer in roadmap["layers"]] == ["intake", "reasoning", "knowledge", "self", "growth", "platform"]
    assert {n["status"] for n in roadmap["nodes"]} == {"shipped", "in_progress", "planned", "future"}
    assert node(roadmap, "answer-then-relate")["state_key"] == "answer_then_relate"
    assert "legacy_batches" in roadmap and "batches" not in roadmap


# -- §4 test 4: schema ---------------------------------------------------------------------------


def test_a_node_without_a_layer_fails(roadmap, state):
    del node(roadmap, "model-router")["layer"]
    assert "ROADMAP.yaml node 'model-router': missing 'layer'" in vd.validate_roadmap(roadmap, state)


def test_a_node_in_an_undeclared_layer_fails(roadmap, state):
    node(roadmap, "model-router")["layer"] = "ui"
    assert "ROADMAP.yaml node 'model-router': unknown layer 'ui'" in vd.validate_roadmap(roadmap, state)


def test_an_unknown_status_fails(roadmap, state):
    node(roadmap, "model-router")["status"] = "done"
    assert "ROADMAP.yaml node 'model-router': unknown status 'done'" in vd.validate_roadmap(roadmap, state)


def test_depends_on_a_missing_node_fails(roadmap, state):
    node(roadmap, "answer-then-relate")["depends_on"] = ["model-router", "no-such-node"]
    assert "ROADMAP.yaml node 'answer-then-relate': depends_on 'no-such-node' is not a node" in vd.validate_roadmap(roadmap, state)


def test_a_v1_roadmap_without_nodes_fails(state):
    errors = vd.validate_roadmap({"spec_version": "0.3", "batches": []}, state)
    assert "ROADMAP.yaml: missing nodes (ROADMAP v2)" in errors


def test_a_state_key_that_does_not_resolve_fails(roadmap, state):
    node(roadmap, "model-router")["state_key"] = "systems.no-such-system"
    errors = vd.validate_roadmap(roadmap, state)
    assert "ROADMAP.yaml node 'model-router': state_key 'systems.no-such-system' is not in CURRENT_STATE.json" in errors


# -- §4 test 5: mapping rules ----------------------------------------------------------------------


def test_a_current_state_key_without_a_node_fails(roadmap, state):
    state["systems"]["brand-new-capability"] = {"status": "verified", "note": "added without a roadmap node"}
    assert vd.validate_roadmap(roadmap, state) == [
        "ROADMAP.yaml: CURRENT_STATE key 'systems.brand-new-capability' has no node (state_key)"
    ]


def test_a_new_top_level_capability_block_without_a_node_fails(roadmap, state):
    state["dev_docs_portal"] = {"task": "DEV-DOCS-PORTAL-001", "status": "IMPLEMENTED"}
    assert "ROADMAP.yaml: CURRENT_STATE key 'dev_docs_portal' has no node (state_key)" in vd.validate_roadmap(roadmap, state)


@pytest.mark.parametrize("current", ["partial", "planned", "PARTIAL; tests only"])
def test_a_shipped_node_over_a_partial_or_planned_capability_fails(roadmap, state, current):
    state["systems"]["model-router"]["status"] = current
    errors = vd.validate_roadmap(roadmap, state)
    assert any(e.startswith("ROADMAP.yaml node 'model-router': shipped, but CURRENT_STATE systems.model-router") for e in errors), errors


def test_validate_docs_runs_the_roadmap_check(monkeypatch, tmp_path):
    """The rules are part of the release gate, not only a function."""
    calls = []
    monkeypatch.setattr(vd, "validate_roadmap", lambda r, s: calls.append((r, s)) or ["ROADMAP.yaml: injected"])
    assert vd.main() == 1
    assert calls and isinstance(calls[0][0], dict) and "systems" in calls[0][1]

"""DEV-DOCS-PORTAL-001 §4 tests 4 and 5: the ROADMAP v2 schema and its two
mapping rules against CURRENT_STATE, in scripts/validate_docs.py."""

from __future__ import annotations

import copy
import importlib.util
import json
import re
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
    from sai.docs_source import load_state

    state = load_state(REPO / "docs/source/CURRENT_STATE.json")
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
    assert [layer["id"] for layer in roadmap["layers"]] == ["intake", "reasoning", "knowledge", "self", "growth", "platform", "surface"]
    assert {n["status"] for n in roadmap["nodes"]} == {"shipped", "in_progress", "planned", "future"}
    assert node(roadmap, "answer-then-relate")["state_key"] == "answer_then_relate"
    assert "legacy_batches" not in roadmap and "batches" not in roadmap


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
        "ROADMAP.yaml: CURRENT_STATE key 'systems.brand-new-capability' has no node (state_key) and is not exempt"
    ]


def test_a_new_top_level_capability_block_without_a_node_fails(roadmap, state):
    state["example_new_block"] = {"task": "EXAMPLE-001", "status": "IMPLEMENTED"}  # a key no ROADMAP node maps
    assert "ROADMAP.yaml: CURRENT_STATE key 'example_new_block' has no node (state_key) and is not exempt" in vd.validate_roadmap(roadmap, state)


# -- architect review: a node is a capability; work records are exempt by name -----------------------


def test_the_map_is_a_capability_map_not_a_work_log(roadmap):
    assert 40 <= len(roadmap["nodes"]) <= 75  # 2026-11-08 v2 replan added six capabilities (72)
    exempt = roadmap["exempt_keys"]
    # Work records still in CURRENT_STATE are exempt; retired ones are deleted and keep one line in CURRENT_STATE.json.
    for key in ("systems.pr5-chief-review", "systems.multimodal-acceptance", "systems.living-004-epic", "systems.docs-handbook", "universes.general"):
        assert exempt[key].strip(), key
    assert any("r001" in e for e in node(roadmap, "reflex")["evidence"])


def test_legacy_v01_core_is_exempt_not_a_node(roadmap):
    """Round 3: the v0.1 core modules sit on the v0.1 Universes, which the runtime does not use."""
    assert "legacy-core" not in {n["id"] for n in roadmap["nodes"]}
    for key in ("universe-router", "interrupt-manager", "world-state", "context-manager", "learning-engine", "memory-manager"):
        assert "建立在 v0.1 Universes 上，runtime 不用" in roadmap["exempt_keys"][f"systems.{key}"], key


# A ticket id as CURRENT_STATE writes it, including a trailing lowercase letter (SAI-V4-PRODUCTION-M6b).
TICKET_ID = re.compile(r"\b(?!ADR-)[A-Z][A-Z0-9]*(?:-[A-Z0-9.]+[a-z]?)+\b")


def test_ticket_ids_keep_a_trailing_lowercase_letter():
    assert TICKET_ID.findall("SAI-V4-PRODUCTION-M6b (ADR-068, decisions N1)") == ["SAI-V4-PRODUCTION-M6b"]
    assert TICKET_ID.findall("K-003B and RUNTIME-CHAT-001.2") == ["K-003B", "RUNTIME-CHAT-001.2"]


def test_every_ticket_in_a_mapped_block_is_on_its_node_in_full(roadmap, state):
    ids = lambda node: {t if isinstance(t, str) else t["id"] for t in node.get("tickets") or []}  # noqa: E731
    skills = node(roadmap, "skills")
    assert "SAI-V4-PRODUCTION-M6b" in ids(skills)
    for n in roadmap["nodes"]:
        keys = n.get("state_key") or []
        for key in [keys] if isinstance(keys, str) else keys:
            if "." in key:
                continue
            for ticket in TICKET_ID.findall(str(state[key].get("task", ""))):
                assert ticket in ids(n), (n["id"], ticket)


def test_removing_an_exempt_key_makes_it_a_missing_node(roadmap, state):
    del roadmap["exempt_keys"]["systems.pr5-chief-review"]
    assert ("ROADMAP.yaml: CURRENT_STATE key 'systems.pr5-chief-review' has no node (state_key) and is not exempt"
            in vd.validate_roadmap(roadmap, state))


def test_an_exempt_key_needs_a_reason_and_must_exist(roadmap, state):
    roadmap["exempt_keys"]["systems.pr5-chief-review"] = " "
    roadmap["exempt_keys"]["systems.gone"] = "old"
    errors = vd.validate_roadmap(roadmap, state)
    assert "ROADMAP.yaml: exempt key 'systems.pr5-chief-review' needs a reason" in errors
    assert "ROADMAP.yaml: exempt key 'systems.gone' is not in CURRENT_STATE.json" in errors


def test_one_key_belongs_to_one_node(roadmap, state):
    node(roadmap, "read-now")["state_key"] = ["systems.read-now", "systems.model-router"]
    errors = vd.validate_roadmap(roadmap, state)
    assert any(e.endswith("state_key 'systems.model-router' is already on another node") for e in errors), errors


def test_built_but_not_accepted_is_never_shipped(roadmap, state):
    """Q5 (ROADMAP v3): owner_pending and live_pending stay in_progress; fable_verified carries its date and note."""
    for n in roadmap["nodes"]:
        if n.get("acceptance") in ("owner_pending", "live_pending"):
            assert n["status"] != "shipped", n["id"]
        if n.get("acceptance") == "fable_verified":
            assert n.get("accepted_on") and n.get("acceptance_note"), n["id"]
    # No real node is live_pending since capture shipped (2026-11-01); mark one to exercise the rule.
    node(roadmap, "knowledge-intake")["acceptance"] = "live_pending"
    node(roadmap, "knowledge-intake")["status"] = "shipped"
    assert "ROADMAP.yaml node 'knowledge-intake': live_pending is never shipped" in vd.validate_roadmap(roadmap, state)
    del node(roadmap, "saas-prep")["accepted_on"]
    assert "ROADMAP.yaml node 'saas-prep': fable_verified needs accepted_on and acceptance_note" in vd.validate_roadmap(roadmap, state)


def test_every_node_serves_a_goal_and_says_why(roadmap, state):
    """ROADMAP v3: goals exist, every node serves one and has a why; unfinished nodes name their problem."""
    assert {g["id"] for g in roadmap["goals"]} == {"feed", "answer", "remember", "trust", "own", "see"}
    assert vd.validate_roadmap(roadmap, state) == []
    node(roadmap, "read-now")["serves"] = ["nope"]
    del node(roadmap, "model-router")["why"]
    del node(roadmap, "knowledge-intake")["problem"]
    errors = vd.validate_roadmap(roadmap, state)
    assert "ROADMAP.yaml node 'read-now': serves 'nope' is not a goal" in errors
    assert "ROADMAP.yaml node 'model-router': missing 'why'" in errors
    assert "ROADMAP.yaml node 'knowledge-intake': in_progress needs 'problem' (what it solves now)" in errors


def test_acceptance_maturity_and_tickets_have_fixed_shapes(roadmap, state):
    assert node(roadmap, "dev-docs-portal")["tickets"][0]["url"].startswith("https://app.notion.com/")
    # providers shipped on the Owner's acceptance (2026-10-31); a shipped node carries no maturity.
    assert node(roadmap, "providers")["status"] == "shipped" and "maturity" not in node(roadmap, "providers")
    node(roadmap, "read-now")["acceptance"] = "maybe"
    node(roadmap, "read-now")["maturity"] = "beta"
    node(roadmap, "read-now")["tickets"] = [{"url": "x"}]
    errors = vd.validate_roadmap(roadmap, state)
    assert "ROADMAP.yaml node 'read-now': unknown acceptance 'maybe'" in errors
    assert "ROADMAP.yaml node 'read-now': unknown maturity 'beta'" in errors
    assert "ROADMAP.yaml node 'read-now': a ticket is an id or {id, url}" in errors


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

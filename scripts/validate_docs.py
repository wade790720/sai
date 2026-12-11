#!/usr/bin/env python3
"""Validate Sai Living Documentation canonical sources."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sai import docs_source
_vlc_spec = importlib.util.spec_from_file_location("verify_log_corrections", ROOT / "scripts" / "verify_log_corrections.py")
log_corrections = importlib.util.module_from_spec(_vlc_spec)
_vlc_spec.loader.exec_module(log_corrections)
SOURCE = ROOT / "docs" / "source"

ALLOWED_RESULTS = {"SUCCESS", "PARTIAL", "FAILED", "ROLLED_BACK"}
STATUS_HINTS = {
    "verified",
    "exists-unverified",
    "partial",
    "mock",
    "broken",
    "planned",
    "not-implemented",
    "available",
    "prototype",
    "legacy",
}


def load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


HANDBOOK = ROOT / "docs" / "handbook"


def validate_log_corrections() -> list[str]:
    """Release gate: structured references and supersession claims in LOG/executions."""
    result = log_corrections.verify(log_corrections.load_tree(ROOT))
    errors = []
    for f in result["blocking"]:
        where = f"{f['host'][0]} row {f['host'][1]} ref {f['ref']}" if f["host"] else "logs"
        errors.append(f"log corrections: BLOCKING {where} -> {f['target']}: {f['field']} {f['problem']}")
    if not errors:
        print(f"log corrections: PASS ({len(result['findings'])} findings, all corrected by valid supersession)")
    return errors


def validate_handbook() -> list[str]:
    """Optional narrative handbook. Paths must exist when index.yaml is present."""
    errors: list[str] = []
    index_path = HANDBOOK / "index.yaml"
    if not index_path.exists():
        return errors
    try:
        index = yaml.safe_load(index_path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        return [f"handbook/index.yaml parse error: {exc}"]
    if not isinstance(index, dict):
        return ["handbook/index.yaml root must be object"]
    seen_ids: set[str] = set()
    for section in index.get("sections") or []:
        if not isinstance(section, dict):
            errors.append("handbook/index.yaml: section must be object")
            continue
        for page in section.get("pages") or []:
            if not isinstance(page, dict):
                errors.append("handbook/index.yaml: page must be object")
                continue
            page_id = str(page.get("id") or "")
            rel = str(page.get("path") or "")
            if not page_id or not rel:
                errors.append("handbook/index.yaml: page needs id + path")
                continue
            if page_id in seen_ids:
                errors.append(f"handbook/index.yaml: duplicate page id '{page_id}'")
            seen_ids.add(page_id)
            md_path = HANDBOOK / rel
            if not md_path.is_file():
                errors.append(f"handbook missing file for '{page_id}': {rel}")
    landing = index.get("landing")
    if landing and str(landing) not in seen_ids:
        errors.append(f"handbook/index.yaml landing '{landing}' not in page ids")
    return errors


ROADMAP_STATUSES = {"shipped", "in_progress", "planned", "future"}
ROADMAP_ACCEPTANCE = {"owner_pending", "fable_verified", "live_pending"}
ROADMAP_MATURITY = {"prototype"}
ROADMAP_SCENARIOS = ("S01", "S02", "S03", "S04", "S05", "S06", "S07", "S08", "base")
ROADMAP_ITEM_STATES = {"done", "half", "todo"}
OWNER_PENDING = re.compile(r"owner acceptance[^;]*pending")


def capability_keys(state: dict) -> set[str]:
    """CURRENT_STATE's capability keys, as ROADMAP state_keys write them (DEV-DOCS-PORTAL-001):
    systems.<key>, universes.<key>, and every other top-level object that carries a status."""
    keys = {f"systems.{k}" for k in (state.get("systems") or {})}
    keys |= {f"universes.{k}" for k in (state.get("universes") or {})}
    keys |= {
        k for k, v in state.items()
        if k not in ("systems", "universes") and isinstance(v, dict) and isinstance(v.get("status"), str)
    }
    return keys


def state_status(state: dict, key: str) -> str | None:
    """The CURRENT_STATE status a state_key points to, lower-cased; None when the key does not resolve."""
    head, _, rest = key.partition(".")
    entry = (state.get(head) or {}).get(rest) if head in ("systems", "universes") and rest else state.get(key)
    if isinstance(entry, str):
        return entry.lower()
    if isinstance(entry, dict) and isinstance(entry.get("status"), str):
        return entry["status"].lower()
    return None


def _roadmap_item_errors(nid: str, items: object, horizon_ids: list[str]) -> list[str]:
    """A node's items: {text, state, ticket?, version?}; the Atlas shows them on every card that points at the node."""
    if items is None:
        return []
    if not isinstance(items, list):
        return [f"ROADMAP.yaml node '{nid}': items must be a list"]
    errors = []
    texts: set[str] = set()
    for i, item in enumerate(items, 1):
        where = f"ROADMAP.yaml node '{nid}' item {i}"
        if not isinstance(item, dict) or not isinstance(item.get("text"), str) or not item["text"].strip():
            errors.append(f"{where}: needs text")
            continue
        if item["text"] in texts:
            errors.append(f"{where}: text '{item['text']}' repeats an earlier item")
        texts.add(item["text"])
        if item.get("state") not in ROADMAP_ITEM_STATES:
            errors.append(f"{where}: state '{item.get('state')}' is not done, half or todo")
        if "ticket" in item and not re.fullmatch(r"SAI-\d+", str(item["ticket"])):
            errors.append(f"{where}: ticket '{item['ticket']}' is not SAI-<n>")
        if "version" in item and str(item["version"]) not in horizon_ids:
            errors.append(f"{where}: version '{item['version']}' is not in horizons")
        if set(item) - {"text", "state", "ticket", "version"}:
            errors.append(f"{where}: unknown keys {sorted(set(item) - {'text', 'state', 'ticket', 'version'})}")
    return errors


def validate_roadmap(roadmap: object, state: object) -> list[str]:
    """ROADMAP v2: a layered capability map whose nodes point into CURRENT_STATE."""
    if not isinstance(roadmap, dict):
        return ["ROADMAP.yaml root must be object"]
    errors: list[str] = []
    layers = roadmap.get("layers")
    nodes = roadmap.get("nodes")
    if not isinstance(layers, list) or not layers:
        errors.append("ROADMAP.yaml: missing layers (ROADMAP v2)")
        layers = []
    if not isinstance(nodes, list) or not nodes:
        return errors + ["ROADMAP.yaml: missing nodes (ROADMAP v2)"]
    layer_ids = [str(layer.get("id")) for layer in layers if isinstance(layer, dict) and layer.get("id")]
    if len(layer_ids) != len(set(layer_ids)):
        errors.append("ROADMAP.yaml: duplicate layer ids")
    scenarios = roadmap.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        errors.append("ROADMAP.yaml: missing scenarios (S01-S08 and base)")
        scenarios = []
    scenario_ids: list[str] = []
    for sc in scenarios:
        if not isinstance(sc, dict) or not sc.get("id"):
            errors.append("ROADMAP.yaml: scenario missing id")
            continue
        scenario_ids.append(str(sc["id"]))
        for key in ("title", "summary"):
            if not isinstance(sc.get(key), str) or not sc[key].strip():
                errors.append(f"ROADMAP.yaml scenario '{sc['id']}': missing '{key}'")
    if sorted(scenario_ids) != sorted(ROADMAP_SCENARIOS):
        errors.append(f"ROADMAP.yaml: scenarios must be {', '.join(ROADMAP_SCENARIOS)}")
    horizons = roadmap.get("horizons")
    horizon_ids: list[str] = []
    if isinstance(horizons, list) and horizons:
        for h in horizons:
            if not isinstance(h, dict) or not h.get("id") or not isinstance(h.get("title"), str):
                errors.append("ROADMAP.yaml: horizon needs id and title")
                continue
            horizon_ids.append(str(h["id"]))
        if len(horizon_ids) != len(set(horizon_ids)):
            errors.append("ROADMAP.yaml: duplicate horizon ids")
    node_ids = [str(n.get("id")) for n in nodes if isinstance(n, dict) and n.get("id")]
    if len(node_ids) != len(set(node_ids)):
        errors.append("ROADMAP.yaml: duplicate node ids")
    state = state if isinstance(state, dict) else {}
    referenced: set[str] = set()
    for node in nodes:
        if not isinstance(node, dict) or not node.get("id"):
            errors.append("ROADMAP.yaml: node missing id")
            continue
        nid = node["id"]
        for key in ("title", "layer", "status"):
            if not node.get(key):
                errors.append(f"ROADMAP.yaml node '{nid}': missing '{key}'")
        if node.get("layer") and node["layer"] not in layer_ids:
            errors.append(f"ROADMAP.yaml node '{nid}': unknown layer '{node['layer']}'")
        status = node.get("status")
        if status and status not in ROADMAP_STATUSES:
            errors.append(f"ROADMAP.yaml node '{nid}': unknown status '{status}'")
        depends = node.get("depends_on") or []
        if not isinstance(depends, list):
            errors.append(f"ROADMAP.yaml node '{nid}': depends_on must be a list")
            depends = []
        for dep in depends:
            if dep not in node_ids:
                errors.append(f"ROADMAP.yaml node '{nid}': depends_on '{dep}' is not a node")
        acceptance = node.get("acceptance")
        if acceptance is not None and acceptance not in ROADMAP_ACCEPTANCE:
            errors.append(f"ROADMAP.yaml node '{nid}': unknown acceptance '{acceptance}'")
        if acceptance == "fable_verified" and not (node.get("accepted_on") and node.get("acceptance_note")):
            errors.append(f"ROADMAP.yaml node '{nid}': fable_verified needs accepted_on and acceptance_note")
        if acceptance == "live_pending" and status == "shipped":
            errors.append(f"ROADMAP.yaml node '{nid}': live_pending is never shipped")
        if acceptance == "owner_pending" and status == "shipped":
            errors.append(f"ROADMAP.yaml node '{nid}': owner_pending is never shipped")
        if horizon_ids:
            hz = node.get("horizon")
            if hz not in horizon_ids:
                errors.append(f"ROADMAP.yaml node '{nid}': horizon '{hz}' is not in horizons")
        node_scenarios = node.get("scenarios")
        if not isinstance(node_scenarios, list) or not node_scenarios:
            errors.append(f"ROADMAP.yaml node '{nid}': missing 'scenarios' (at least one)")
        else:
            errors.extend(
                f"ROADMAP.yaml node '{nid}': scenario '{s}' is not in scenarios"
                for s in node_scenarios
                if s not in scenario_ids
            )
            if len(set(node_scenarios)) != len(node_scenarios):
                errors.append(f"ROADMAP.yaml node '{nid}': scenarios repeat an id")
        if not isinstance(node.get("why"), str) or not node["why"].strip():
            errors.append(f"ROADMAP.yaml node '{nid}': missing 'why'")
        if status in ("in_progress", "planned") and not (
            isinstance(node.get("problem"), str) and node["problem"].strip()
        ):
            errors.append(f"ROADMAP.yaml node '{nid}': {status} needs 'problem' (what it solves now)")
        errors.extend(_roadmap_item_errors(nid, node.get("items"), horizon_ids))
        maturity = node.get("maturity")
        if maturity is not None and maturity not in ROADMAP_MATURITY:
            errors.append(f"ROADMAP.yaml node '{nid}': unknown maturity '{maturity}'")
        for ticket in node.get("tickets") or []:
            if not (isinstance(ticket, str) or (isinstance(ticket, dict) and isinstance(ticket.get("id"), str))):
                errors.append(f"ROADMAP.yaml node '{nid}': a ticket is an id or {{id, url}}")
        raw_keys = node.get("state_key")
        keys = [] if raw_keys is None else raw_keys if isinstance(raw_keys, list) else [raw_keys]
        for key in map(str, keys):
            current = state_status(state, key)
            if current is None:
                errors.append(f"ROADMAP.yaml node '{nid}': state_key '{key}' is not in CURRENT_STATE.json")
                continue
            if key in referenced:
                errors.append(f"ROADMAP.yaml node '{nid}': state_key '{key}' is already on another node")
            referenced.add(key)
            if status == "shipped" and (current.startswith(("partial", "planned")) or OWNER_PENDING.search(current)):
                errors.append(f"ROADMAP.yaml node '{nid}': shipped, but CURRENT_STATE {key} is '{current.split(';')[0]}'")
            elif status == "shipped" and current.startswith("implemented") and "owner" not in current:
                errors.append(f"ROADMAP.yaml node '{nid}': shipped, but CURRENT_STATE {key} records no Owner acceptance")
    exempt = roadmap.get("exempt_keys") or {}
    if not isinstance(exempt, dict):
        errors.append("ROADMAP.yaml: exempt_keys must map each key to a one-line reason")
        exempt = {}
    for key, reason in exempt.items():
        if not isinstance(reason, str) or not reason.strip():
            errors.append(f"ROADMAP.yaml: exempt key '{key}' needs a reason")
        if key not in capability_keys(state):
            errors.append(f"ROADMAP.yaml: exempt key '{key}' is not in CURRENT_STATE.json")
        if key in referenced:
            errors.append(f"ROADMAP.yaml: exempt key '{key}' is also on a node")
    for key in sorted(capability_keys(state) - referenced - set(exempt)):
        errors.append(f"ROADMAP.yaml: CURRENT_STATE key '{key}' has no node (state_key) and is not exempt")
    return errors


def validate_split_and_budget(root: Path = ROOT) -> list[str]:
    """Indexes match their files, retired lines are complete and name nothing live, BRIEF.md is current,
    reading budget holds."""
    source = root / "docs" / "source"
    errors, warnings = docs_source.check_layout(source)
    for w in warnings:
        print("WARN:", w)
    brief = source / docs_source.BRIEF_FILE
    if not errors:
        if not brief.is_file():
            errors.append("docs/source/BRIEF.md is missing: python scripts/ctx.py brief --write")
        elif brief.read_text(encoding="utf-8") != docs_source.build_brief(source):
            errors.append("docs/source/BRIEF.md is out of date: python scripts/ctx.py brief --write")
    errors.extend(docs_source.check_budget(root))
    return errors


#: The highest ADR that existed when the Owner set the rule (2026-11-06): read the ADRs in
#: effect before adding one. Every ADR above it records what it was read against.
ADR_SCAN_RULE_AFTER = 101


def check_adr_scan_fields(decisions: list, known_ids: set[str]) -> list[str]:
    """A new ADR names the ADRs it was read against and what it replaces, so two ADRs in effect do not contradict."""
    errors: list[str] = []
    for d in decisions:
        m = re.fullmatch(r"ADR-(\d+)", str(d.get("id", ""))) if isinstance(d, dict) else None
        if not m or int(m.group(1)) <= ADR_SCAN_RULE_AFTER:
            continue
        checked = d.get("checked_against")
        if not (isinstance(checked, list) and checked and all(c in known_ids for c in checked)):
            errors.append(
                f"{d['id']}: checked_against must list the ADR ids it was read against "
                "(ids in DECISIONS.json or decisions/RETIRED.json); see working-with-docs.md"
            )
        replaces = d.get("replaces")
        if not (replaces == "nothing" or (isinstance(replaces, list) and replaces)):
            errors.append(f"{d['id']}: replaces must list the ids or clauses it replaces, or be \"nothing\"")
    return errors


def main() -> int:
    errors: list[str] = []

    spec_path = SOURCE / "SPEC.yaml"
    state_path = SOURCE / "CURRENT_STATE.json"
    decisions_path = SOURCE / "DECISIONS.json"
    log_path = SOURCE / "LOG.jsonl"

    for p in (spec_path, state_path, decisions_path, log_path):
        if not p.exists():
            errors.append(f"Missing required file: {p}")

    if errors:
        for e in errors:
            print("FAIL:", e)
        return 1

    try:
        spec = docs_source.load_spec(spec_path)
        if not isinstance(spec, dict):
            errors.append("SPEC.yaml root must be object")
        else:
            for key in ("system", "cognitive_loop", "principles"):
                if key not in spec:
                    errors.append(f"SPEC.yaml missing key: {key}")
            ids = [p.get("id") for p in spec.get("principles", []) if isinstance(p, dict)]
            if len(ids) != len(set(ids)):
                errors.append("SPEC.yaml duplicate principle ids")
            version = str(spec.get("system", {}).get("version", ""))
            if not re.match(r"^\d+\.\d+", version):
                errors.append(f"SPEC.yaml invalid system.version: {version}")
    except Exception as exc:
        errors.append(f"SPEC.yaml parse error: {exc}")

    try:
        state = docs_source.load_state(state_path)
        if not isinstance(state, dict):
            errors.append("CURRENT_STATE.json must be object")
        else:
            for key in ("last_updated", "spec_version", "phase", "systems"):
                if key not in state:
                    errors.append(f"CURRENT_STATE.json missing: {key}")
            systems = state.get("systems", {})
            if isinstance(systems, dict):
                for name, meta in systems.items():
                    if isinstance(meta, dict):
                        st = str(meta.get("status", "")).lower()
                        if st and st not in STATUS_HINTS:
                            errors.append(f"Unknown system status '{st}' for {name}")
    except Exception as exc:
        errors.append(f"CURRENT_STATE.json parse error: {exc}")

    try:
        decisions = docs_source.load_decisions(decisions_path)
        if not isinstance(decisions, list):
            errors.append("DECISIONS.json must be array")
        else:
            ids = []
            for d in decisions:
                if not isinstance(d, dict) or "id" not in d:
                    errors.append("DECISIONS.json entry missing id")
                    continue
                ids.append(d["id"])
                if d.get("status") not in {"accepted", "proposed"}:
                    errors.append(f"Invalid decision status for {d.get('id')}: {d.get('status')!r} "
                                  f"(to retire it: python scripts/ctx.py retire adr {d.get('id')})")
            if len(ids) != len(set(ids)):
                errors.append("Duplicate decision IDs")
            known = {str(i) for i in ids} | set(docs_source.retired_index(SOURCE)["adr"])
            errors.extend(check_adr_scan_fields(decisions, known))
    except Exception as exc:
        errors.append(f"DECISIONS.json parse error: {exc}")

    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                errors.append(f"LOG.jsonl line {i}: {exc}")
                continue
            if not isinstance(obj, dict):
                errors.append(f"LOG.jsonl line {i}: not an object")
                continue
            for req in ("timestamp", "task_id", "objective", "result"):
                if req not in obj:
                    errors.append(f"LOG.jsonl line {i}: missing {req}")
            if obj.get("result") not in ALLOWED_RESULTS:
                errors.append(f"LOG.jsonl line {i}: invalid result {obj.get('result')}")
            ts = str(obj.get("timestamp", ""))
            if not re.search(r"[+-]\d{2}:\d{2}$|Z$", ts):
                errors.append(f"LOG.jsonl line {i}: timestamp missing timezone: {ts}")
    except Exception as exc:
        errors.append(f"LOG.jsonl read error: {exc}")

    for extra in ("ROADMAP.yaml", "OPEN_QUESTIONS.json"):
        path = SOURCE / extra
        if not path.exists():
            errors.append(f"Missing planning file: {path}")
        else:
            try:
                if extra.endswith(".yaml"):
                    data = yaml.safe_load(path.read_text(encoding="utf-8"))
                    if not isinstance(data, dict):
                        errors.append(f"{extra} root must be object")
                else:
                    data = load_json(path)
                    if not isinstance(data, dict):
                        errors.append(f"{extra} root must be object")
            except Exception as exc:
                errors.append(f"{extra} parse error: {exc}")

    roadmap_path = SOURCE / "ROADMAP.yaml"
    if roadmap_path.exists():
        try:
            roadmap = yaml.safe_load(roadmap_path.read_text(encoding="utf-8"))
            errors.extend(validate_roadmap(roadmap, docs_source.load_state(state_path)))
        except Exception as exc:
            errors.append(f"ROADMAP.yaml mapping check error: {exc}")

    try:
        errors.extend(validate_split_and_budget())
    except Exception as exc:
        errors.append(f"split sources / reading budget check error: {exc}")
    errors.extend(validate_handbook())
    errors.extend(validate_log_corrections())

    if errors:
        print(f"validate_docs: FAIL ({len(errors)} issues)")
        for e in errors:
            print(" -", e)
        return 1

    print("validate_docs: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

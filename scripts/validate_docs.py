#!/usr/bin/env python3
"""Validate Sai Living Documentation canonical sources."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "docs" / "source"
SCHEMAS = ROOT / "docs" / "schemas"
DIAGRAMS = ROOT / "docs" / "diagrams"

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
}


def load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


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
        spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
        if not isinstance(spec, dict):
            errors.append("SPEC.yaml root must be object")
        else:
            for key in ("system", "cognitive_loop", "principles", "core_modules"):
                if key not in spec:
                    errors.append(f"SPEC.yaml missing key: {key}")
            ids = [p.get("id") for p in spec.get("principles", []) if isinstance(p, dict)]
            if len(ids) != len(set(ids)):
                errors.append("SPEC.yaml duplicate principle ids")
            version = str(spec.get("system", {}).get("version", ""))
            if not re.match(r"^\d+\.\d+", version):
                errors.append(f"SPEC.yaml invalid system.version: {version}")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"SPEC.yaml parse error: {exc}")

    try:
        state = load_json(state_path)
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
    except Exception as exc:  # noqa: BLE001
        errors.append(f"CURRENT_STATE.json parse error: {exc}")

    try:
        decisions = load_json(decisions_path)
        if not isinstance(decisions, list):
            errors.append("DECISIONS.json must be array")
        else:
            ids = []
            for d in decisions:
                if not isinstance(d, dict) or "id" not in d:
                    errors.append("DECISIONS.json entry missing id")
                    continue
                ids.append(d["id"])
                if d.get("status") not in {"accepted", "proposed", "deprecated", "superseded"}:
                    errors.append(f"Invalid decision status for {d.get('id')}")
            if len(ids) != len(set(ids)):
                errors.append("Duplicate decision IDs")
    except Exception as exc:  # noqa: BLE001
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
    except Exception as exc:  # noqa: BLE001
        errors.append(f"LOG.jsonl read error: {exc}")

    for diagram in ("sai-core.json", "universe-map.json", "learning-loop.json"):
        path = DIAGRAMS / diagram
        if not path.exists():
            errors.append(f"Missing diagram: {path}")
        else:
            try:
                load_json(path)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Diagram parse error {diagram}: {exc}")

    if errors:
        print(f"validate_docs: FAIL ({len(errors)} issues)")
        for e in errors:
            print(" -", e)
        return 1

    print("validate_docs: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

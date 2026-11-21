#!/usr/bin/env python3
"""Verify structured references and supersession claims in the append-only logs.

  python scripts/verify_log_corrections.py              # working tree
  python scripts/verify_log_corrections.py --rev HEAD   # Git blobs

A structured reference is a `verification` item that names a log row or claims a
role (an incomplete supersession claim is still checked, never skipped). It must carry
file, row, task_id, timestamp, sha256 and hash_method, all matching the referenced
row; sha256 is taken over the row's line bytes without the line terminator (the
Git blob content; a CRLF checkout's CR is part of the terminator).

Supersession never exempts a whole entry. A claim (role `supersedes_metadata_of`)
is accepted only if the claiming entry is itself clean, the target identity is
exact, history runs forward, and no self-reference or cycle exists. Even then it
clears only the defects that a declaration names for that exact claiming row.
Every other finding stays BLOCKING. Exit 1 when anything is blocking.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Canonical append-only log. The local mirror under data/dev/ is no longer tracked
# (Workspace machine data); CI and fresh checkouts use the frozen fixture instead.
LOG = "docs/source/LOG.jsonl"
MIRROR = "data/dev/executions.jsonl"
MIRROR_FIXTURE = "tests/fixtures/log_corrections_executions.jsonl"
FILES = (LOG, MIRROR)
REQUIRED = ("file", "row", "task_id", "timestamp", "sha256", "hash_method")
METHOD = "sha256 of git blob line bytes, line feed excluded, no JSON re-serialization"
SUPERSEDES = "supersedes_metadata_of"

# Corrections declared by records written before a machine-readable declaration
# field existed. Keyed by sha256 of the claiming row's exact bytes, so a forged or
# edited record cannot use them. Source: that row's own `changes` text.
DECLARATIONS = {
    # DOCS-STATE-SYNC-001-FIX02C (LOG row 191 / executions row 154): "Adds the missing
    # timestamp ... to the references of LOG row 189 / executions row 152".
    "e5dcd5860c13db4ceb4b38bad2667ba2f81781ac58653b7746f4fc13de750947": {
        "target": ("DOCS-STATE-SYNC-001-FIX02B", "2026-10-13T23:24:33+08:00"),
        "corrects": {("docs/source/LOG.jsonl", 189, "timestamp"), ("data/dev/executions.jsonl", 152, "timestamp")},
    },
}


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _lines_from_bytes(raw: bytes) -> list[bytes]:
    lines = raw.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    return [ln[:-1] if ln.endswith(b"\r") else ln for ln in lines]


def _mirror_bytes(root: Path) -> bytes:
    """Working-tree mirror, else the frozen fixture used when the mirror is gitignored."""
    path = root / MIRROR
    if path.is_file():
        return path.read_bytes()
    fixture = root / MIRROR_FIXTURE
    if fixture.is_file():
        return fixture.read_bytes()
    raise FileNotFoundError(f"{MIRROR} missing and no fixture at {MIRROR_FIXTURE}")


def load_tree(root: Path = ROOT) -> dict[str, list[bytes]]:
    out = {}
    for p in FILES:
        raw = (root / p).read_bytes() if p != MIRROR else _mirror_bytes(root)
        out[p] = _lines_from_bytes(raw)
    return out


def load_rev(rev: str, root: Path = ROOT) -> dict[str, list[bytes]]:
    out = {}
    for p in FILES:
        proc = subprocess.run(
            ["git", "-C", str(root), "show", f"{rev}:{p}"], capture_output=True,
        )
        if proc.returncode != 0 and p == MIRROR:
            # After the mirror left git, historical correction checks use the fixture.
            out[p] = _lines_from_bytes(_mirror_bytes(root))
            continue
        proc.check_returncode()
        b = proc.stdout
        out[p] = b[:-1].split(b"\n") if b.endswith(b"\n") else b.split(b"\n")
    return out


def is_ref(item) -> bool:
    """Any verification item that names a row or claims a role is checked in full."""
    return isinstance(item, dict) and any(k in item for k in (*REQUIRED, "role"))


def _ts(value):
    try:
        # Python 3.10 fromisoformat rejects a trailing Z.
        return datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except (AttributeError, TypeError, ValueError):
        return None


def ref_findings(ref: dict, rows: dict[str, list[bytes]], host: tuple[str, int]) -> list[tuple[str, str]]:
    """(field, problem) for one reference. Every check that can run, runs; nothing is defaulted.

    A field that cannot be checked because the target row is unresolved is itself a finding."""
    present = {k for k in REQUIRED if k in ref and ref[k] not in (None, "")}
    out = [(k, "missing") for k in REQUIRED if k not in ref]
    out += [(k, "empty") for k in REQUIRED if k in ref and k not in present]
    line = None
    if "file" in present and ref["file"] not in rows:
        out.append(("file", f"unknown file {ref['file']!r}"))
    elif "row" in present and (not isinstance(ref["row"], int) or isinstance(ref["row"], bool) or ref["row"] < 1):
        out.append(("row", f"bad row {ref['row']!r}"))
    elif {"file", "row"} <= present:
        if ref["row"] > len(rows[ref["file"]]):
            out.append(("row", f"row {ref['row']} does not exist"))
        else:
            line = rows[ref["file"]][ref["row"] - 1]
            if ref["file"] == host[0] and ref["row"] >= host[1]:
                out.append(("row", "self or forward reference"))
    if "hash_method" in present and ref["hash_method"] != METHOD:
        out.append(("hash_method", "not the canonical method"))
    for k in ("sha256", "task_id", "timestamp"):
        if k not in present:
            continue
        if line is None:
            out.append((k, "not verifiable: target row unresolved"))
            continue
        target = json.loads(line)
        if k == "sha256" and (not re.fullmatch(r"[0-9a-f]{64}", str(ref[k])) or sha(line) != ref[k]):
            out.append((k, "does not match the row bytes"))
        elif k != "sha256" and target.get(k) != ref[k]:
            out.append((k, f"{ref[k]!r} != {target.get(k)!r}"))
    return out


def _cycle_nodes(edges: dict) -> set:
    """Nodes that lie on a directed cycle."""
    on_cycle, state = set(), {}

    def visit(n, stack):
        state[n] = 1
        stack.append(n)
        for m in edges.get(n, ()):
            if state.get(m) == 1:
                on_cycle.update(stack[stack.index(m):])
            elif m not in state:
                visit(m, stack)
        stack.pop()
        state[n] = 2

    for n in list(edges):
        if n not in state:
            visit(n, [])
    return on_cycle


def verify(rows: dict[str, list[bytes]], declarations: dict | None = None) -> dict:
    declarations = DECLARATIONS if declarations is None else declarations
    entries = {(p, i + 1): (line, json.loads(line)) for p in rows for i, line in enumerate(rows[p])}
    findings, claims = [], []

    # A. every reference, every field
    for host, (line, e) in entries.items():
        for idx, ref in enumerate(e.get("verification") or []):
            if not is_ref(ref):
                continue
            for field, problem in ref_findings(ref, rows, host):
                findings.append({"host": host, "host_task": e.get("task_id"), "ref": idx,
                                 "target": (ref.get("file"), ref.get("row")), "field": field, "problem": problem})
            if ref.get("role") == SUPERSEDES:
                claims.append((host, idx, ref))

    # B. supersession claims
    bad_hosts = {f["host"] for f in findings}
    edges = {}
    for host, _, ref in claims:
        edges.setdefault(host, set()).add((ref.get("file"), ref.get("row")))
    cyclic = _cycle_nodes(edges)
    valid = []  # (claiming host, target host)
    for host, idx, ref in claims:
        target = (ref.get("file"), ref.get("row"))
        line, e = entries[host]
        reasons = []
        if host in bad_hosts:
            reasons.append("claiming entry has its own findings")
        if target not in entries:
            reasons.append("target row does not exist")
        else:
            t = entries[target][1]
            if target == host or t.get("task_id") == e.get("task_id"):
                reasons.append("self-reference")
            a, b = _ts(t.get("timestamp")), _ts(e.get("timestamp"))
            if a is None or b is None or not a < b:
                reasons.append("target is not strictly earlier in history")
        if host in cyclic:
            reasons.append("supersession cycle")
        decl = declarations.get(sha(line))
        if decl is None:
            reasons.append("no declared corrections for this claiming row")
        elif target in entries and decl["target"] != (entries[target][1].get("task_id"), entries[target][1].get("timestamp")):
            reasons.append("declaration names a different target")
        if reasons:
            findings.append({"host": host, "host_task": e.get("task_id"), "ref": idx, "target": target,
                             "field": "role", "problem": "invalid supersession: " + "; ".join(reasons)})
        else:
            valid.append((host, target))

    # C. clear only declared, actually corrected defects
    for f in findings:
        f["status"] = "BLOCKING"
        for host, target in valid:
            if f["host"] != target or f["field"] == "role":
                continue
            decl = declarations[sha(entries[host][0])]
            if (f["target"][0], f["target"][1], f["field"]) not in decl["corrects"]:
                continue
            fixed = [r for r in entries[host][1].get("verification") or []
                     if is_ref(r) and (r.get("file"), r.get("row")) == f["target"]]
            if fixed and not ref_findings(fixed[0], rows, host):
                f["status"] = f"CORRECTED by {host[0]} row {host[1]}"
                break

    def chain(p):
        return [line for (q, _), (line, e) in entries.items()
                if q == p and any(is_ref(r) for r in e.get("verification") or [])]

    if chain(FILES[0]) != chain(FILES[1]):
        findings.append({"host": None, "host_task": None, "ref": None, "target": None, "field": "mirror",
                         "problem": "LOG and executions reference-bearing rows differ", "status": "BLOCKING"})
    blocking = [f for f in findings if f["status"] == "BLOCKING"]
    return {"findings": findings, "blocking": blocking, "valid_supersessions": valid}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rev", help="verify Git blobs at this revision instead of the working tree")
    args = ap.parse_args(argv)
    rows = load_rev(args.rev) if args.rev else load_tree()
    r = verify(rows)
    for f in r["findings"]:
        where = f"{f['host'][0]} row {f['host'][1]} ({f['host_task']}) ref {f['ref']} -> {f['target']}" if f["host"] else "logs"
        print(f"{f['status']}: {where}: {f['field']} {f['problem']}")
    for host, target in r["valid_supersessions"]:
        print(f"valid supersession: {host[0]} row {host[1]} -> {target[0]} row {target[1]}")
    print(f"RESULT: {'FAIL' if r['blocking'] else 'PASS'} ({len(r['blocking'])} blocking, "
          f"{len(r['findings']) - len(r['blocking'])} corrected)")
    return 1 if r["blocking"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

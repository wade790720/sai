#!/usr/bin/env python3
"""Split SPEC.yaml, CURRENT_STATE.json and DECISIONS.json into indexes + part files
(DOCS-CONTEXT-BUDGET-001), and check a split against the single files in Git.

  python scripts/split_docs_source.py                      # one-time split (refuses when already split)
  python scripts/split_docs_source.py --check-against REV  # loader output == the files at REV

The split moves text only. SPEC sections are cut at top-level keys and keep
their bytes, so concatenating them gives the old file exactly. LOG.jsonl is not
split: verify_log_corrections.py references its rows by number.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sai import docs_source as ds  # noqa: E402

SOURCE = ROOT / "docs" / "source"
NOTE = "DOCS-CONTEXT-BUDGET-001 (ADR-093)"
INLINE_MAX = 200


def _dump_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def split_spec() -> None:
    path = SOURCE / ds.SPEC_FILE
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if re.match(r"^[A-Za-z_][\w-]*:", line)]
    if not starts or starts[0] != 0:
        raise SystemExit("SPEC.yaml must start with a top-level key")
    folder = SOURCE / "spec"
    folder.mkdir()
    used: dict[str, int] = {}
    files = []
    for a, b in zip(starts, starts[1:] + [len(lines)]):
        key = re.match(r"^([A-Za-z_][\w-]*):", lines[a]).group(1)
        used[key] = used.get(key, 0) + 1
        name = key if used[key] == 1 else f"{key}-{used[key]}"
        chunk = "".join(lines[a:b])
        if not chunk.endswith("\n"):
            chunk += "\n"
        (folder / f"{name}.yaml").write_text(chunk, encoding="utf-8", newline="\n")
        files.append(f"spec/{name}.yaml")
    version = yaml.safe_load(text)["system"]["version"]
    header = (
        "# Sai SPEC — index. The SPEC is the files below, concatenated in this order.\n"
        "# Read one section: python scripts/ctx.py spec <key>\n"
        "# Code loads the whole SPEC with sai.docs_source.load_spec(); do not read every file.\n"
        "# Change a section in its file. A new section is a new file plus a line here.\n"
        "# Bumping the version: spec/system.yaml system.version and system_version below.\n"
    )
    body = yaml.safe_dump(
        {ds.INDEX_KEY: f"{NOTE}: SPEC split into one file per top-level key", "system_version": str(version), "sections": files},
        allow_unicode=True, sort_keys=False, width=200,
    )
    path.write_text(header + body, encoding="utf-8", newline="\n")
    carry_comment_headers([SOURCE / rel for rel in files])
    print(f"SPEC.yaml -> {len(files)} section files")


def carry_comment_headers(files: list[Path]) -> None:
    """A comment block right before a key introduces that key: move it into that key's file.
    Concatenation is unchanged."""
    for a, b in zip(files, files[1:]):
        lines = a.read_text(encoding="utf-8").splitlines(keepends=True)
        last = max(i for i, line in enumerate(lines) if line.strip() and not line.startswith("#"))
        tail = lines[last + 1:]
        k = next((i for i, line in enumerate(tail) if line.startswith("#")), None)
        if k is None:
            continue
        a.write_text("".join(lines[: last + 1] + tail[:k]), encoding="utf-8", newline="\n")
        b.write_text("".join(tail[k:]) + b.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")


def split_state() -> None:
    path = SOURCE / ds.STATE_FILE
    state = json.loads(path.read_text(encoding="utf-8"))
    folder = SOURCE / "state"
    folder.mkdir()
    index: dict = {ds.INDEX_KEY: (
        f"{NOTE}: CURRENT_STATE is this object with each $file / $dir loaded. "
        "Read one part: python scripts/ctx.py state <key> (systems.<name> for one system). "
        "Edit the part file; a new system is a file in state/systems/ plus its name in systems.order."
    )}
    for key, value in state.items():
        if key == "systems":
            sub = folder / "systems"
            sub.mkdir()
            for name, entry in value.items():
                (sub / f"{name}.json").write_text(_dump_json(entry), encoding="utf-8", newline="\n")
            index[key] = {"$dir": "state/systems", "order": list(value)}
        elif isinstance(value, (str, int, float, bool)) and len(json.dumps(value, ensure_ascii=False)) <= INLINE_MAX or value is None:
            index[key] = value
        else:
            (folder / f"{key}.json").write_text(_dump_json(value), encoding="utf-8", newline="\n")
            index[key] = {"$file": f"state/{key}.json"}
    path.write_text(_dump_json(index), encoding="utf-8", newline="\n")
    print(f"CURRENT_STATE.json -> {len(state)} keys, {len(state.get('systems') or {})} systems")


def split_decisions() -> None:
    path = SOURCE / ds.DECISIONS_FILE
    decisions = json.loads(path.read_text(encoding="utf-8"))
    folder = SOURCE / "decisions"
    folder.mkdir()
    rows = []
    for decision in decisions:
        rel = f"decisions/{decision['id']}.json"
        if (SOURCE / rel).exists():
            raise SystemExit(f"duplicate decision id {decision['id']}")
        (SOURCE / rel).write_text(_dump_json(decision), encoding="utf-8", newline="\n")
        rows.append(ds.decision_index_row(decision, rel))
    path.write_text(ds.dump_decision_index(rows), encoding="utf-8", newline="\n")
    print(f"DECISIONS.json -> {len(rows)} ADR files")


def _git_show(rev: str, rel: str) -> str:
    return subprocess.run(["git", "show", f"{rev}:{rel}"], cwd=ROOT, check=True,
                          capture_output=True).stdout.decode("utf-8")


def check_against(rev: str) -> int:
    problems = []
    old_spec = _git_show(rev, "docs/source/SPEC.yaml")
    new_spec = ds.spec_text(SOURCE / ds.SPEC_FILE)
    if new_spec != old_spec:
        problems.append("SPEC text differs (sections concatenated != SPEC.yaml at rev)")
    old_state = json.loads(_git_show(rev, "docs/source/CURRENT_STATE.json"))
    new_state = ds.load_state(SOURCE / ds.STATE_FILE)
    if new_state != old_state or list(new_state) != list(old_state):
        problems.append("CURRENT_STATE differs")
    if list((new_state.get("systems") or {})) != list((old_state.get("systems") or {})):
        problems.append("CURRENT_STATE systems order differs")
    old_decisions = json.loads(_git_show(rev, "docs/source/DECISIONS.json"))
    if ds.load_decisions(SOURCE / ds.DECISIONS_FILE) != old_decisions:
        problems.append("DECISIONS differ")
    for p in problems:
        print("DIFF:", p)
    print(f"check against {rev}: {'FAIL' if problems else 'PASS'} (SPEC byte-identical, STATE and DECISIONS deep-equal with key order)")
    return 1 if problems else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check-against", metavar="REV")
    args = parser.parse_args(argv)
    if args.check_against:
        return check_against(args.check_against)
    if any((SOURCE / d).exists() for d in ("spec", "state", "decisions")):
        raise SystemExit("already split (docs/source/spec, state or decisions exists)")
    split_spec()
    split_state()
    split_decisions()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""SAI-254. Which Personal Context items reach the chat prompt, and which should? No model call.

    python scripts/context_selection_eval.py

It writes the 30 made-up items of tests/fixtures/personal_context_questions.yaml into a temporary data root, asks
select_relevant_context for each of the 20 questions the way ContextAssembler does, and compares with the labels.
It prints one row a question, the hit rate, the miss rate and the extra items, and counts model calls and network
connections. The exit code is 1 when a model was called or the network was used; a low hit rate is a result, not a failure.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

QUESTIONS = ROOT / "tests" / "fixtures" / "personal_context_questions.yaml"
#: LANGUAGE and global_priority CONSTRAINT items come with nearly every question, so they lift the hit rate.
ALWAYS = frozenset({"L1", "L2", "C1"})


def rows_of(items: list[dict[str, Any]], workspace_id: str) -> list[str]:
    """The items as stored lines. The times are fixed, a minute apart, because a tie in score goes to the newer item."""
    return [
        json.dumps(
            {
                "id": item["id"],
                "workspace_id": workspace_id,
                "category": item["category"],
                "title": item["title"],
                "content": item["content"],
                "origin": "DECLARED",
                "created_at": f"2026-01-01T00:{n:02d}:00+00:00",
                "updated_at": f"2026-01-01T00:{n:02d}:00+00:00",
                "status": "active",
                "lifecycle": "CONFIRMED",
                "metadata": {"global_priority": True} if item.get("global_priority") else {},
            },
            ensure_ascii=False,
        )
        for n, item in enumerate(items)
    ]


def rates(rows: list[dict[str, Any]], without: frozenset[str] = frozenset()) -> str:
    want = sum(len(set(r["want"]) - without) for r in rows)
    missed = sum(len(set(r["missed"]) - without) for r in rows)
    extra = sum(len(set(r["extra"]) - without) for r in rows)
    if not want:
        return f"no wanted item, {extra} extra"
    hit = want - missed
    return f"hit {hit}/{want} = {hit / want:.1%}, missed {missed}/{want} = {missed / want:.1%}, {extra} extra"


def report(rows: list[dict[str, Any]]) -> list[str]:
    lines = ["| question | kind | wanted | selected | missed | extra |", "|---|---|---|---|---|---|"]
    for r in rows:
        cells = (" ".join(r[key]) or "-" for key in ("want", "got", "missed", "extra"))
        lines.append(f"| {r['id']} | {r['kind']} | {' | '.join(cells)} |")
    lines += ["", f"all labels: {rates(rows)}", f"without {', '.join(sorted(ALWAYS))}: {rates(rows, ALWAYS)}"]
    for kind in dict.fromkeys(r["kind"] for r in rows):
        lines.append(f"  {kind}: {rates([r for r in rows if r['kind'] == kind], ALWAYS)}")
    return lines


def measure(fixture: dict[str, Any], root: Path) -> list[dict[str, Any]]:
    from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID, PersonalContextStore, select_relevant_context

    folder = root / "data" / "context"
    folder.mkdir(parents=True)
    lines = rows_of(fixture["items"], DEFAULT_WORKSPACE_ID)
    (folder / "items.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    active = PersonalContextStore(persist_dir=folder).list_active(workspace_id=DEFAULT_WORKSPACE_ID)
    if len(active) != len(fixture["items"]):
        raise SystemExit(f"{len(active)} of {len(fixture['items'])} items loaded")
    rows = []
    for q in fixture["questions"]:
        got = [item.id for item in select_relevant_context(active, request_text=q["text"])]
        missed = [i for i in q["want"] if i not in got]
        rows.append({**q, "got": got, "missed": missed, "extra": [i for i in got if i not in q["want"]]})
    return rows


def main() -> int:
    fixture = yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as scratch:
        with (
            patch.dict(os.environ, {"SAI_ROOT": scratch}),
            patch.object(socket.socket, "connect", side_effect=OSError("no network here")) as connect,
        ):
            rows = measure(fixture, Path(scratch))
        log = Path(scratch) / "data" / "usage" / "calls.jsonl"
        calls = len(log.read_text(encoding="utf-8").splitlines()) if log.exists() else 0
    print("\n".join(report(rows)))
    print(f"\nmodel calls: {calls}, network connections: {connect.call_count}")
    return int(bool(calls or connect.call_count))


if __name__ == "__main__":
    raise SystemExit(main())

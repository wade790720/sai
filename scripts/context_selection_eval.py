"""SAI-254. Which Personal Context items reach the chat prompt, and which should?

    python scripts/context_selection_eval.py
    python scripts/context_selection_eval.py --set new
    python scripts/context_selection_eval.py --set tuning --service

It writes the made-up items of the set into a temporary data root, asks select_relevant_context for each question the
way ContextAssembler does, and compares with the labels. It prints one row a question, the hit rate, the miss rate and
the extra items, and counts model calls and network connections. Without --service the choice is made by words, and the
exit code is 1 when a model was called or the network was used. A low hit rate is a result, not a failure.

--service asks Sai's own retrieval service, which must already run on this computer (scripts/run_local_retrieval.py;
SAI_RETRIEVAL_BASE_URL says where). It waits for a slow answer, prints the time of each question, and counts the
answers that a chat turn would not have waited for.

--set questions is the 20 questions of SAI-254, new and sealed the 10 and 20 of SAI-735, and tuning the set the numbers
of HybridRetriever.bearing were chosen on.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FIXTURES = ROOT / "tests" / "fixtures"
QUESTIONS = FIXTURES / "personal_context_questions.yaml"
SETS = {
    "questions": QUESTIONS,
    "new": FIXTURES / "personal_context_new_questions.yaml",
    "sealed": FIXTURES / "personal_context_sealed_questions.yaml",
    "tuning": FIXTURES / "personal_context_tuning.yaml",
}
#: How long --service waits for one answer.
PATIENCE_SECONDS = 60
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


def load(name: str) -> dict[str, Any]:
    fixture = yaml.safe_load(SETS[name].read_text(encoding="utf-8"))
    return {"items": yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))["items"], **fixture}


def service(root: Path) -> Any:
    from sai.models import embedding
    from sai.models.routing import ModelRouter
    from sai.runtime import hybrid_retriever
    from sai.runtime.knowledge_retriever import KnowledgeRetriever
    from sai.runtime.retrieval_service import LOOPBACK

    config = yaml.safe_load((ROOT / "config" / "models.yaml").read_text(encoding="utf-8"))
    engine = embedding.from_router(ModelRouter(config=config))
    if engine is None or engine.host not in LOOPBACK:
        raise SystemExit("Personal Context goes only to a retrieval service on this computer")
    return hybrid_retriever.HybridRetriever(
        KnowledgeRetriever(), embedder=engine, index_root=root / "index", permit=lambda _tokens: None
    )


def measure(fixture: dict[str, Any], root: Path, retriever: Any = None) -> list[dict[str, Any]]:
    from sai.runtime import hybrid_retriever
    from sai.runtime.personal_context import (
        DEFAULT_WORKSPACE_ID,
        PersonalContextStore,
        items_to_rank,
        select_relevant_context,
    )

    folder = root / "data" / "context"
    folder.mkdir(parents=True)
    lines = rows_of(fixture["items"], DEFAULT_WORKSPACE_ID)
    (folder / "items.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    active = PersonalContextStore(persist_dir=folder).list_active(workspace_id=DEFAULT_WORKSPACE_ID)
    if len(active) != len(fixture["items"]):
        raise SystemExit(f"{len(active)} of {len(fixture['items'])} items loaded")
    rows = []
    for q in fixture["questions"]:
        started = time.perf_counter()
        bearing = None
        if retriever is not None:
            with patch.object(hybrid_retriever, "BEARING_SECONDS", PATIENCE_SECONDS):
                bearing = retriever.bearing(q["text"], items_to_rank(active))
            if bearing is None:
                raise SystemExit(f"{q['id']}: the retrieval service gave no answer")
        got = [item.id for item in select_relevant_context(active, request_text=q["text"], bearing=bearing)]
        seconds = time.perf_counter() - started
        missed = [i for i in q["want"] if i not in got]
        extra = [i for i in got if i not in q["want"]]
        rows.append({**q, "got": got, "missed": missed, "extra": extra, "seconds": seconds, "bearing": bearing})
    return rows


def timing(rows: list[dict[str, Any]]) -> str:
    from sai.runtime.hybrid_retriever import BEARING_SECONDS

    first, *rest = [r["seconds"] for r in rows]
    late = sum(r["seconds"] > BEARING_SECONDS for r in rows)
    return (
        f"added time: first question {first * 1000:.0f} ms (every item is embedded), then median "
        f"{statistics.median(rest) * 1000:.0f} ms, worst {max(rest) * 1000:.0f} ms of {len(rest)}; "
        f"{late} over the {BEARING_SECONDS} s that a chat turn waits"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--set", choices=SETS, default="questions")
    parser.add_argument("--service", action="store_true", help="rank by meaning with the service on this computer")
    args = parser.parse_args(argv)
    fixture = load(args.set)
    if args.service:
        with tempfile.TemporaryDirectory() as scratch, patch.dict(os.environ, {"SAI_ROOT": scratch}):
            rows = measure(fixture, Path(scratch), service(Path(scratch)))
        print("\n".join(report(rows)))
        print(f"\n{timing(rows)}")
        return 0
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

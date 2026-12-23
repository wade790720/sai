"""SAI-701. Do the right hints appear under an answer? No chat model.

    python scripts/run_local_retrieval.py                          # Sai's own server, in another terminal
    python scripts/recall_eval.py --out made-up.json               # the made-up library and its situations
    python scripts/recall_eval.py --root <copy of a Sai root> --questions <file> --out real.json

A question names no source. `want` lists the sources that can help, by document id for the made-up library and by
source id for --root; an empty list means that no hint may appear. It prints, for the tuning part, the acceptance
part and all: the share where a wanted source was hinted, the share where a hint appeared and none may, and how long
after the answer the hints arrive. --root must be a copy: the index is written into it.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

QUESTIONS = ROOT / "tests" / "fixtures" / "recall_questions.yaml"


def report(rows: list[dict[str, Any]]) -> list[str]:
    lines = []
    for part in ("tune", "accept", "all"):
        mine = [r for r in rows if part in (r["part"], "all")]
        should, never = [r for r in mine if r["want"]], [r for r in mine if not r["want"]]
        hit = sum(any(h["source_id"] in r["want"] for h in r["hints"]) for r in should)
        wrong = sum(bool(r["hints"]) for r in never)
        lines.append(
            f"{part}: a wanted source was hinted {hit}/{len(should)}, a hint where none may be {wrong}/{len(never)}"
        )
    waits = sorted(r["ms"] for r in rows)
    return [*lines, f"hints arrive after {waits[len(waits) // 2]} ms (median), {waits[-1]} ms (longest)"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, help="a copy of a Sai root, instead of the made-up library")
    parser.add_argument("--questions", type=Path, default=QUESTIONS)
    parser.add_argument("--out", type=Path, required=True, help="JSON file with what appeared for each question")
    args = parser.parse_args(argv)
    if args.root and args.root.resolve() == ROOT:
        parser.error("--root must be a copy")
    questions = yaml.safe_load(args.questions.read_text(encoding="utf-8"))
    questions = questions["questions"] if isinstance(questions, dict) else questions

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        os.environ["SAI_ROOT"] = str((args.root or Path(scratch)).resolve())
        from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
        from sai.runtime import hints
        from sai.runtime.core import SaiCore
        from scripts.library_benchmark import load
        from scripts.library_retrieval_eval import build_library, make_hybrid

        ids: dict[str, str] = {}
        where = None
        if not args.root:
            ids = build_library(Path(scratch), load()[0])
            where = WorkspaceKnowledgeStore(persist_dir=Path(scratch) / "workspace")
        core = SaiCore(prefer_mock=True, knowledge=where, persist_knowledge=True, persist_outcomes=bool(args.root))
        for bundle in core.knowledge.list_bundles(scope_id=core.workspace_id) if ids else ():
            core.library.on_promoted(bundle)
        retriever = make_hybrid(core.assembler.knowledge_retriever, Path(scratch))
        core.assembler.hybrid_retriever = retriever
        print("index:", retriever.build(core.workspace_id), flush=True)
        rows = []
        for q in questions:
            start = time.perf_counter()
            found = hints.find(core, q["text"], set())
            ms = round((time.perf_counter() - start) * 1000)
            rows.append({**q, "want": [ids.get(w, w) for w in q["want"]], "hints": found, "ms": ms})
    args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n".join(report(rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

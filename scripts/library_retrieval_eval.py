"""Retrieval-only measurement for hybrid retrieval: no chat model, real embedding and rerank calls.

    python scripts/library_benchmark.py --spawn --answer-providers mock --prepare
    python scripts/run_local_retrieval.py          # Sai's own server, in another terminal
    python scripts/library_retrieval_eval.py --root <prepared SAI_ROOT>
    python scripts/library_retrieval_eval.py --root <prepared SAI_ROOT> --env-file <dotenv with DASHSCOPE_API_KEY>

For each benchmark question it runs the lexical retriever and the hybrid
retriever on the prepared library and compares what would enter the prompt
with the gold support documents. The table over relevance floors is how
`RELEVANCE_MIN` in sai/runtime/hybrid_retriever.py was chosen.

It sends the benchmark's synthetic documents and questions to the engine that
config/models.yaml `retrieval` picks (with --env-file, the cloud engine). It never reads the Owner's data: --root must
hold a library that library_benchmark.py --prepare made.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.library_benchmark import STATE_FILE, equivalents, load  # noqa: E402

FLOORS = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", required=True, help="a SAI_ROOT made by library_benchmark.py --prepare")
    parser.add_argument("--env-file", default="",
                        help="dotenv file with DASHSCOPE_API_KEY: measure the cloud engine (qwen) instead of Sai's own server")
    parser.add_argument("--out", default="", help="write the per-question rows to this JSON file")
    parser.add_argument("--char-budget", type=int, default=0,
                        help="characters retrieval may put in the prompt (default: DEFAULT_CHAR_BUDGET)")
    args = parser.parse_args()
    root = Path(args.root)
    state = json.loads((root / STATE_FILE).read_text(encoding="utf-8"))
    doc_of = {source: doc for doc, source in state["source_of"].items()}

    from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
    from sai.models import embedding
    from sai.models.routing import ModelRouter
    from sai.runtime.hybrid_retriever import RELEVANCE_MIN, HybridRetriever
    from sai.runtime.knowledge_retriever import DEFAULT_CHAR_BUDGET, KnowledgeRetriever
    from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID as WS

    if args.env_file:
        from dotenv import dotenv_values

        os.environ["DASHSCOPE_API_KEY"] = dotenv_values(args.env_file).get("DASHSCOPE_API_KEY") or ""
        os.environ["SAI_RETRIEVAL_PROVIDER"] = "qwen"
    config = yaml.safe_load((ROOT / "config" / "models.yaml").read_text(encoding="utf-8"))
    os.environ["SAI_ROOT"] = tempfile.mkdtemp(prefix="retrieval-eval-root-")  # the router's call log, never data/
    embedder = embedding.from_router(ModelRouter(config=config))
    print("engine:", embedder and (embedder.name, embedder.host, embedder.embedding_model, embedder.rerank_model, embedder.dim))
    if embedder is None:
        raise SystemExit("no embedding provider: check config/models.yaml retrieval and the key")
    lexical = KnowledgeRetriever(WorkspaceKnowledgeStore(persist_dir=root / "data" / "knowledge" / "workspace"))
    hybrid = HybridRetriever(lexical, embedder=embedder, index_root=Path(tempfile.mkdtemp(prefix="retrieval-eval-")),
                             permit=lambda tokens: None)  # synthetic data in a scratch root
    print("index:", hybrid.build(WS))

    budget = args.char_budget or DEFAULT_CHAR_BUDGET
    print("char budget:", budget)

    def select(ranked):
        return lexical.select(ranked, char_budget=budget)

    corpus, questions = load()
    eq = equivalents(corpus)
    rows = []
    for q in questions:
        support = {s["doc"] for s in q.get("support") or []}
        ranked = lexical.rank(request_text=q["text"], workspace_id=WS)
        start = time.perf_counter()
        scored = hybrid.reranked(q["text"], WS, ranked)
        seconds = round(time.perf_counter() - start, 2)
        if isinstance(scored, str):
            raise SystemExit(f"{q['id']}: hybrid retrieval did not run: {scored}")
        scored, _pending = scored
        row = {"id": q["id"], "kind": q["kind"], "support": sorted(support), "seconds": seconds,
               "lexical": [doc_of.get(i.source_id) for i in select(ranked)],
               "scores": [(round(r.score, 3), doc_of.get(r.candidate.source_id), r.semantic_only) for r in scored],
               "chars": sum(len(i.title) + len(i.excerpt) for i in select([r for r in scored if r.score >= RELEVANCE_MIN])),
               "hybrid": {str(f): [doc_of.get(i.source_id) for i in select([r for r in scored if r.score >= f])]
                          for f in FLOORS}}
        rows.append(row)

    def measure(pick) -> str:
        asked = [r for r in rows if r["kind"] != "abstain"]
        hit = sum(1 for r in asked if any(d in eq[s] for s in r["support"] for d in pick(r)))
        whole = sum(1 for r in asked if all(any(d in eq[s] for d in pick(r)) for s in r["support"]))
        items = [d for r in asked for d in pick(r)]
        good = sum(1 for r in asked for d in pick(r) if any(d in eq[s] for s in r["support"]))
        empty = sum(1 for r in rows if r["kind"] == "abstain" and not pick(r))
        return (f"{hit}/{len(asked)} | {whole}/{len(asked)} | {good / max(len(items), 1):.0%} of {len(items)} | "
                f"{empty}/{sum(1 for r in rows if r['kind'] == 'abstain')}")

    print("\n| retrieval | a support document is in the prompt | every support document is | passages from a support document | "
          "no-answer questions with an empty prompt |\n|---|---|---|---|---|")
    print(f"| lexical | {measure(lambda r: r['lexical'])} |")
    for f in FLOORS:
        mark = " (RELEVANCE_MIN)" if f == RELEVANCE_MIN else ""
        print(f"| hybrid, floor {f}{mark} | {measure(lambda r, f=f: r['hybrid'][str(f)])} |")
    for kind in ("cross_language", "conflict"):
        some = [r for r in rows if r["kind"] == kind]
        got = sum(1 for r in some if all(any(d in eq[s] for d in r["hybrid"][str(RELEVANCE_MIN)]) for s in r["support"]))
        was = sum(1 for r in some if all(any(d in eq[s] for d in r["lexical"]) for s in r["support"]))
        print(f"{kind}: every support document in the prompt, lexical {was}/{len(some)}, hybrid {got}/{len(some)}")
    chars = sorted(r["chars"] for r in rows)
    print(f"characters in the prompt at RELEVANCE_MIN: mean {sum(chars) / len(chars):.0f}, max {chars[-1]}")
    times = sorted(r["seconds"] for r in rows)
    print(f"retrieval seconds per question: median {times[len(times) // 2]}, max {times[-1]}")
    if args.out:
        Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

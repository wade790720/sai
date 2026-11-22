"""SAI-500: Qwen3-Embedding prompt arms on the library_retrieval_eval benchmark.

    SAI_RETRIEVAL_BASE_URL=http://127.0.0.1:18871/v1 python docs/reports/sai-500/prompt_arms.py . <out-dir> [arm ...]

Arms are "<query prompt>/<passage prompt>": none/none is what sai/retrieval_server.py does today
(SentenceTransformer.encode with the model's default_prompt_name null), query/none is the model
card's advice, query/query is what SAI-500's ticket assumed. A prompt is the model's own "query"
string put before the text, which is what prompt_name="query" does (checked: same vector).
Each arm builds its own index in a scratch root; the library is built once from the synthetic set.
"""

import json
import os
import sys
import tempfile
from pathlib import Path

worktree, out = Path(sys.argv[1]), Path(sys.argv[2])
arms = sys.argv[3:] or ["none/none", "query/none", "query/query"]
sys.path.insert(0, str(worktree))
scratch = Path(tempfile.mkdtemp(prefix="sai500-"))
os.environ["SAI_ROOT"] = str(scratch)

import scripts.library_retrieval_eval as E  # noqa: E402
from scripts.library_benchmark import equivalents, load  # noqa: E402
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore  # noqa: E402
from sai.runtime.context import ContextAssembler  # noqa: E402
from sai.runtime.hybrid_retriever import RELEVANCE_MIN, VECTOR_TOP_N  # noqa: E402
from sai.runtime.knowledge_retriever import DEFAULT_CHAR_BUDGET, KnowledgeRetriever  # noqa: E402
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID as WS  # noqa: E402

QUERY = "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:"
PROMPTS = {"none": "", "query": QUERY}


class Prompted:
    """The engine, with a prompt before every query it embeds. Everything else is the engine's."""

    def __init__(self, inner, prefix):
        self._inner, self._prefix = inner, prefix

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def embed(self, texts):
        return self._inner.embed([self._prefix + t for t in texts])


corpus, questions = load()
source_of = E.build_library(scratch / "library", corpus)
doc_of = {s: d for d, s in source_of.items()}
eq, groups = equivalents(corpus), E.groups_for(corpus, questions)
lexical = KnowledgeRetriever(WorkspaceKnowledgeStore(persist_dir=scratch / "library" / "workspace"))
results, vector = {}, {}
for arm in arms:
    qp, pp = (PROMPTS[x] for x in arm.split("/"))
    hybrid = E.make_hybrid(lexical, scratch / arm.replace("/", "-"))
    engine = hybrid.embedder
    hybrid.embedder = Prompted(engine, qp)
    hybrid._embed_paid = lambda texts, pp=pp, engine=engine: engine.embed([pp + t for t in texts]).vectors
    print(arm, "index:", hybrid.build(WS), flush=True)
    assembler = ContextAssembler(knowledge_retriever=lexical, workspace_id=WS)
    assembler.retrieval_budget = lambda _req: {"char_budget": DEFAULT_CHAR_BUDGET}
    assembler.hybrid_retriever = hybrid
    results[arm] = E.measure(assembler, lexical, questions, eq=eq, doc_of=doc_of,
                             char_budget=DEFAULT_CHAR_BUDGET, setting="hybrid")
    # Embedding alone: where the first support document sits in the top VECTOR_TOP_N by cosine.
    cands = {(c.bundle_id, c.object_id): c.source_id for c in lexical.candidates(WS)}
    index, ranks = hybrid.index(WS), {}
    for q in questions:
        if q["kind"] == "abstain":
            continue
        gold = set().union(*(eq[s["doc"]] for s in q["support"]))
        hits = index.search(hybrid.embedder.embed([q["text"]]).vectors[0], VECTOR_TOP_N)
        ranks[q["id"]] = next((n for n, (k, _c) in enumerate(hits, 1) if doc_of.get(cands.get(k)) in gold), None)
    vector[arm] = ranks

lines = [f"# SAI-500 prompt arms ({engine.embedding_model} + {engine.rerank_model} at {engine.base_url})", "",
         f"RELEVANCE_MIN = {RELEVANCE_MIN}. Arm = query prompt / passage prompt.", ""]
lines += ["## Embedding alone (top %d by cosine, before fusion and rerank)" % VECTOR_TOP_N, "",
          "| arm | group | n | recall@1 | recall@8 | recall@20 | MRR |", "|---|---|---|---|---|---|---|"]
for arm, ranks in vector.items():
    for g in ("all", "cross_language", "zh_zh", "synonym", "multi_step"):
        rs = [r for qid, r in ranks.items() if g in groups[qid]]
        lines.append(f"| {arm} | {g} | {len(rs)} | {sum(1 for r in rs if r and r <= 1)} | "
                     f"{sum(1 for r in rs if r and r <= 8)} | {sum(1 for r in rs if r)} | "
                     f"{sum(1 / r for r in rs if r) / max(len(rs), 1):.3f} |")
lines += ["", "## Reranker scores in the pool (gold = from a support document)", "",
          "| arm | gold scores | gold >= floor | other scores | other >= floor | abstain top score (median) |",
          "|---|---|---|---|---|---|"]
for arm, rows in results.items():
    gold, other, top = [], [], []
    for r in rows:
        sc = r.get("scored") or []
        if r["kind"] == "abstain":
            top.append(sc[0][0] if sc else 0.0)
            continue
        support = set().union(*(eq[d] for d in r["support"]))
        for s, d in sc:
            (gold if d in support else other).append(s)
    top.sort()
    lines.append(f"| {arm} | {len(gold)} | {sum(s >= RELEVANCE_MIN for s in gold)} | {len(other)} | "
                 f"{sum(s >= RELEVANCE_MIN for s in other)} | {top[len(top) // 2] if top else '-'} |")
text = "\n".join(lines) + "\n\n" + E.report({"date": "", "version": E.git_version(), "library": "synthetic",
                                              "sources": len(source_of), "engine": engine.embedding_model,
                                              "limits": "", "command": " ".join(sys.argv)}, results, groups)
out.mkdir(parents=True, exist_ok=True)
stem = "arms-" + "_".join(a.replace("/", "-") for a in arms)
(out / f"{stem}.md").write_text(text, encoding="utf-8")
(out / f"{stem}.json").write_text(json.dumps({"results": results, "vector": vector, "groups": groups},
                                             ensure_ascii=False, indent=1), encoding="utf-8")
print(text)

"""SAI-500: SAI-384 seed floors again, on Sai's own engine, with and without the query prompt.

    SAI_RETRIEVAL_BASE_URL=http://127.0.0.1:18871/v1 python docs/reports/sai-500/sai384_sweep.py . <out.md>

Same harness pieces as scripts/eval_claims_links_retrieval.py run/score (semantic_walk, score_arm),
on the three primary SAI-403 graphs; only the floor and the query prompt change. Embedding only. The pass column skips the harness's integrity and recall-above-baseline checks.
"""

import statistics
import sys
from pathlib import Path

worktree, out = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(worktree))
from scripts import eval_claims_links_retrieval as C  # noqa: E402

QUERY = "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:"
FLOORS = [round(0.30 + 0.05 * i, 2) for i in range(11)]
KEYS = ("recall", "relevance", "mean_regions", "multi_region", "unrelated_with_notes", "violations")

corpus, fixture, engine = C.ref.load_corpus(), C.load_fixture(), C.configured_embedder()
world = C.build_world(corpus, fixture)
questions = [{"id": q["id"], "text": q["text"]} for q in corpus["questions"]]
questions += [{"id": f"U{i}", "text": t} for i, t in enumerate(fixture["unrelated"], start=1)]
lines = [f"# SAI-384 seed floors on {engine.embedding_model} ({engine.dim})", "",
         "Median over candidate-r1..r3. Pass needs recall >= 0.50, relevance >= 0.50, mean_regions >= 2.0, "
         "multi_region >= 4, unrelated_with_notes <= 1, violations 0.", ""]
for label, prefix in (("no prompt (today)", ""), ("query prompt", QUERY)):
    per_floor = {f: [] for f in FLOORS}
    gaps = []
    for g in C.PRIMARY:
        graph = C.load_graph(g)
        concepts = C.unique_concepts(graph)
        keys = list(concepts) + list(world["claims"])
        texts = [C.ref.concept_text(c) for c in concepts.values()] + [C.claim_text(c) for c in world["claims"].values()]
        iv = engine.embed(texts).vectors
        qv = engine.embed([prefix + q["text"] for q in questions]).vectors
        cos = {q["id"]: {k: C.ref.cosine(v, w) for k, w in zip(keys, iv)} for q, v in zip(questions, qv)}
        rel = [max(cos[q["id"]].values()) for q in questions if not q["id"].startswith("U")]
        unrel = sorted((max(cos[q["id"]].values()) for q in questions if q["id"].startswith("U")), reverse=True)
        gaps.append((g, min(rel), max(rel), unrel[0], unrel[1]))
        for f in FLOORS:
            rows = {"questions": [], "unrelated": []}
            for q in questions:
                rows["unrelated" if q["id"].startswith("U") else "questions"].append(
                    {**q, **C.semantic_walk({k: round(s, 4) for k, s in cos[q["id"]].items()}, graph, world, f)})
            per_floor[f].append(C.score_arm(rows, fixture, corpus, world))
    lines += [f"## {label}", "", "| graph | related top cosine (min..max) | unrelated top cosine (1st, 2nd) |",
              "|---|---|---|"]
    lines += [f"| {g} | {lo:.3f}..{hi:.3f} | {u1:.3f}, {u2:.3f} |" for g, lo, hi, u1, u2 in gaps]
    lines += ["", "| floor | " + " | ".join(KEYS) + " | pass |", "|---" * (len(KEYS) + 2) + "|"]
    for f, runs in per_floor.items():
        med = {k: statistics.median(r[k] or 0 for r in runs) for k in KEYS}
        ok = (med["recall"] >= 0.5 and med["relevance"] >= 0.5 and med["mean_regions"] >= 2.0
              and med["multi_region"] >= 4 and med["unrelated_with_notes"] <= 1 and med["violations"] == 0)
        lines.append(f"| {f} | " + " | ".join(f"{med[k]:.3f}" if isinstance(med[k], float) else str(med[k])
                                             for k in KEYS) + f" | {'yes' if ok else 'no'} |")
    lines.append("")
out.write_text("\n".join(lines), encoding="utf-8")
print("\n".join(lines))

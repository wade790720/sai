"""SAI-500: the SAI-392/403 link-pass numbers that depend on the embedding and rerank engine, again on Sai's own.

    SAI_RETRIEVAL_BASE_URL=http://127.0.0.1:18871/v1 python docs/reports/sai-500/sai392_links.py . <out.md>

No generation model. Uses the graphs SAI-403 stored (docs/reports/2026-11-12-sai-403):
1. LINK_NEIGHBOURS (5): per source in corpus order, each new concept's top-k existing concepts by
   cosine; an expected link is reachable when a concept on one end has one on the other end in its
   top k. SAI-403 section 7.5, approach B, saw 19 of the 25 both-grown cells shown on text-embedding-v4.
2. RERANK_MIN (0.5): the exact (new, existing) pairs qwen3-rerank scored in the rerank and
   mechanism_rerank runs, scored again by the local reranker. SAI-403 section 7.6 has the cloud numbers.
"""

import json
import statistics
import sys
from pathlib import Path

worktree, out = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(worktree))
from scripts import eval_claims_links_retrieval as C  # noqa: E402

ref = C.ref
corpus, engine = ref.load_corpus(), C.configured_embedder()
order = corpus["order"]
DIR = worktree / "docs" / "reports" / "2026-11-12-sai-403"
lines = [f"# SAI-392/403 link-pass numbers on {engine.embedding_model} + {engine.rerank_model}", ""]


def ends(graph, e):
    by = {}
    for c in C.unique_concepts(graph).values():
        if c.get("passage"):
            by.setdefault(c["passage"], []).append(c)
    return by.get(e["a"], []), by.get(e["b"], [])


lines += ["## 1. Embedding pool per new concept (candidate-r1..r3)", "",
          "| k | reachable / both grown (r1, r2, r3) | total |", "|---|---|---|"]
reach = {k: [] for k in (3, 5, 10)}
for g in ("candidate-r1", "candidate-r2", "candidate-r3"):
    graph = C.load_graph(g)
    concepts = [c for c in C.unique_concepts(graph).values() if c.get("source") in order]
    vec = dict(zip([c["id"] for c in concepts], engine.embed([ref.concept_text(c) for c in concepts]).vectors))
    pos = {s: i for i, s in enumerate(order)}
    top = {}  # new concept id -> existing ids by cosine, best first
    for c in concepts:
        old = [o for o in concepts if pos[o["source"]] < pos[c["source"]]]
        top[c["id"]] = [o["id"] for o in sorted(old, key=lambda o: -ref.cosine(vec[c["id"]], vec[o["id"]]))]
    for k in reach:
        both = hit = 0
        for e in corpus["expected_links"]:
            ca, cb = ends(graph, e)
            if not (ca and cb):
                continue
            both += 1
            hit += any(y["id"] in top[x["id"]][:k] or x["id"] in top[y["id"]][:k] for x in ca for y in cb)
        reach[k].append((hit, both))
for k, rows in reach.items():
    lines.append(f"| {k} | {', '.join(f'{h}/{b}' for h, b in rows)} | {sum(h for h, _ in rows)}/{sum(b for _, b in rows)} |")

lines += ["", "## 2. Rerank scores on the pairs qwen3-rerank scored", ""]
old_scores, new_scores, best = [], [], {}
for run in ("rerank-r1", "rerank-r2", "rerank-r3", "mechanism_rerank-r1", "mechanism_rerank-r2", "mechanism_rerank-r3"):
    result = json.loads((DIR / f"{run}.json").read_text(encoding="utf-8"))
    graph = result["graph"]
    uniq = C.unique_concepts(graph)
    pairs = [p for ps in result["passes"] for p in ((ps.get("link") or {}).get("reranked") or [])]
    by_new = {}
    for p in pairs:
        if p["new"] in uniq and p["old"] in uniq:
            by_new.setdefault(p["new"], []).append(p)
    for nid, ps in by_new.items():
        scores = dict(engine.rerank(ref.concept_text(uniq[nid]), [ref.concept_text(uniq[p["old"]]) for p in ps]).scores)
        for i, p in enumerate(ps):
            old_scores.append(p["score"])
            new_scores.append(scores[i])
            for e in corpus["expected_links"]:
                sides = {uniq[nid].get("passage"), uniq[p["old"]].get("passage")}
                if sides == {e["a"], e["b"]}:
                    cur = best.setdefault(e["id"], {"cloud": [], "local": []})
                    cur["cloud"].append(p["score"])
                    cur["local"].append(round(scores[i], 3))


def dist(xs):
    q = statistics.quantiles(xs, n=10)
    return (f"n {len(xs)}, quartiles {statistics.quantiles(xs, n=4)[0]:.3f} / {statistics.median(xs):.3f} / "
            f"{statistics.quantiles(xs, n=4)[2]:.3f}, p90 {q[8]:.3f}, >= 0.5: {sum(x >= 0.5 for x in xs)} "
            f"({sum(x >= 0.5 for x in xs) / len(xs):.1%})")


floors = (0.1, 0.3, 0.5, 0.7, 0.9)
lines += [f"- qwen3-rerank (stored): {dist(old_scores)}", f"- {engine.rerank_model} (now): {dist(new_scores)}",
          "- pairs kept per floor, cloud / local: " + ", ".join(
              f"{f}: {sum(x >= f for x in old_scores)} / {sum(x >= f for x in new_scores)}" for f in floors),
          "- expected-link pairs kept per floor, cloud / local: " + ", ".join(
              f"{f}: {sum(x >= f for b in best.values() for x in b['cloud'])} / "
              f"{sum(x >= f for b in best.values() for x in b['local'])}" for f in floors)
          + f" (of {sum(len(b['cloud']) for b in best.values())})", "",
          "| expected link | cloud scores | local scores | local >= 0.5 |", "|---|---|---|---|"]
for eid in sorted(best, key=lambda x: int(x[1:])):
    b = best[eid]
    lines.append(f"| {eid} | {min(b['cloud']):.2f}..{max(b['cloud']):.2f} (n {len(b['cloud'])}) | "
                 f"{min(b['local']):.2f}..{max(b['local']):.2f} | {sum(x >= 0.5 for x in b['local'])}/{len(b['local'])} |")
out.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("\n".join(lines))

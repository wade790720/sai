"""Cross-region link experiment: can Sai grow source-backed links between concepts
of different regions, and does an answer use them?

    python scripts/eval_cross_region_links.py run --approach baseline  --env-file <dotenv> --out <dir>
    python scripts/eval_cross_region_links.py run --approach candidate --env-file <dotenv> --out <dir>
    python scripts/eval_cross_region_links.py score --out <dir> [--judgments <yaml>]

`run` reads tests/fixtures/cross_region/corpus.yaml in its fixed order into an
in-memory candidate store, then answers the corpus questions. It calls the
`qwen` provider only (chat model --model, plus the `retrieval:` embedding model
for the candidate). It works in a scratch SAI_ROOT and never touches data/.

- baseline: the production path, unchanged. Growth is
  GrowthService.from_activated_source (existing_context: 24 lexical rows);
  the answer notes are GrowthService.recall (lexical, at most 4, no walk).
- candidate: the same growth pass, then a link pass that lives only here: each
  new concept is compared by embedding with every concept already grown, the
  closest ones go to the model, and the model names the relation type. The
  answer notes start from the concepts closest to the question by embedding and
  walk grounded relations one and two steps outward.

`score` needs no model. It reads the run files and the hand judgments.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from sai.cognition.grounding import segment_id_for_quote  # noqa: E402

CORPUS = ROOT / "tests" / "fixtures" / "cross_region" / "corpus.yaml"
PROVIDER = "qwen"
DEFAULT_MODEL = "qwen3.8-max"

#: Existing concepts each new concept brings to the link pass, and the cap per pass.
LINK_NEIGHBOURS = 5
LINK_SHOWN_MAX = 16
#: Answer notes: start points (the production recall budget), then the walk.
SEEDS = 4
WALK_STEPS = 2
NOTES_MAX = 12

#: Waits before retrying a failed call (rate limits, a resting route). A used-up quota never retries.
RETRY_WAITS = (20, 60, 120)
STOP_CODES = frozenset({"QUOTA_EXHAUSTED", "BILLING", "AUTH", "AUTHENTICATION", "INVALID_MODEL"})

THRESHOLDS = {"precision": 0.70, "max_violations": 1, "recall": 0.50, "mean_regions": 2.0, "answers_multi_region": 4}

LINK_SYSTEM = """You connect NEW concepts, just grown from one source, to EXISTING concepts grown from other sources.

Return ONLY a JSON object: {"relations": [{"source": "N1", "target": "X3", "relation_type": "", "notes": "", "rationale": ""}]}

RULES
- "source" is a NEW id, "target" an EXISTING id. Never invent an id.
- Propose a relation only when the two passages, read together, support it. A shared word is not a reason.
- A link between different fields is valuable when the mechanism is the same (an analogy, an application, a general principle and its case).
- relation_type is one of: SUPPORTS, CONTRADICTS, QUALIFIES, USES, PART_OF, GENERALIZES, SPECIALIZES, APPLIES_TO, ANALOGOUS_TO, RELATED_TO.
- "notes" says in one sentence how the two connect, in the language of the passages. "rationale" says why the link will matter later.
- Returning {"relations": []} is a normal result. At most 8 relations."""

ANSWER_SYSTEM = """你是 Sai。用繁體中文回答使用者的問題。
下面的筆記是 Sai 從使用者讀過的來源長出的知識。
用到某條筆記時，在那句話後面標上它的編號，例如 [K2]。沒用到的筆記不要標。
筆記不夠時，可以用你自己的知識，但不要為它標編號。回答控制在 400 字以內。"""


# -- corpus -----------------------------------------------------------------

def load_corpus(path: Path = CORPUS) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["by_source"] = {s["id"]: s for s in data["sources"]}
    data["passages"] = [
        {"id": f"{s['id']}#P{i}", "text": text, "region": s["region"]}
        for s in data["sources"] for i, text in enumerate(s["paragraphs"], start=1)
    ]
    data["passage_region"] = {p["id"]: p["region"] for p in data["passages"]}
    return data


def locate(quote: str, corpus: dict[str, Any]) -> Optional[str]:
    """The passage a quote comes from, with the same folding as the growth quote check."""
    return segment_id_for_quote(corpus["passages"], quote) if quote else None


def quote_of(provenance: Optional[dict[str, Any]]) -> str:
    """The verbatim part of a provenance support line ("<label>: <quote>")."""
    support = str((provenance or {}).get("support") or "")
    return support.split(": ", 1)[1] if ": " in support else support


def source_of(refs: list[str]) -> Optional[str]:
    for ref in refs or []:
        if str(ref).startswith("corpus:"):
            return str(ref)[len("corpus:"):]
    return None


# -- the graph as plain rows (what score reads) ------------------------------

def snapshot(store: Any, owner: Any, corpus: dict[str, Any]) -> dict[str, Any]:
    from sai.cognition.candidates import CandidateKind

    concepts: dict[str, dict[str, Any]] = {}
    for c in store.list(owner=owner, kind=CandidateKind.CONCEPT, limit=100_000):
        quote = quote_of(c.provenance)
        passage = locate(quote, corpus)
        src = source_of(c.source_refs)
        row = {
            "id": c.id, "name": c.title, "description": (c.payload or {}).get("description") or "",
            "quote": quote, "passage": passage, "source": src, "status": c.status,
            "region": corpus["passage_region"].get(passage) if passage else
            (corpus["by_source"][src]["region"] if src in corpus["by_source"] else None),
        }
        concepts[c.id] = row
        if (c.payload or {}).get("id"):
            concepts[str(c.payload["id"])] = row
    relations = []
    for r in store.list(owner=owner, kind=CandidateKind.RELATION, limit=100_000):
        pay = r.payload or {}
        relations.append({
            "id": r.id, "source": pay.get("source_ref"), "target": pay.get("target_ref"),
            "type": pay.get("relation_type"), "status": pay.get("status"), "notes": pay.get("notes") or "",
            "quote": quote_of(r.provenance), "origin": (r.provenance or {}).get("origin"),
            "by": "link" if str((r.provenance or {}).get("run_id") or "").startswith("link-") else "growth",
        })
    return {"concepts": concepts, "relations": relations}


# -- scoring (pure) ----------------------------------------------------------

def link_key(a: Optional[str], b: Optional[str]) -> str:
    return "|".join(sorted([str(a), str(b)]))


def score_links(graph: dict[str, Any], corpus: dict[str, Any],
                judgments: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Every relation as a row, plus the three link numbers of section 3."""
    expected = {link_key(e["a"], e["b"]): e["id"] for e in corpus["expected_links"]}
    banned = {link_key(a, b) for a, b in corpus["must_not_link"]}
    judgments = judgments or {}
    rows, hits = [], set()
    for rel in graph["relations"]:
        a, b = graph["concepts"].get(str(rel["source"])), graph["concepts"].get(str(rel["target"]))
        ra, rb = (a or {}).get("region"), (b or {}).get("region")
        pa, pb = (a or {}).get("passage"), (b or {}).get("passage")
        row = {**rel, "a": (a or {}).get("name"), "b": (b or {}).get("name"), "a_region": ra, "b_region": rb,
               "a_passage": pa, "b_passage": pb, "a_quote": (a or {}).get("quote"), "b_quote": (b or {}).get("quote"),
               "cross": bool(ra and rb and ra != rb), "grounded": bool(pa and pb)}
        key = link_key(pa, pb)
        if not row["grounded"]:
            row["verdict"], row["correct"] = "hypothesis", False
        elif key in expected:
            row["verdict"], row["correct"] = f"expected:{expected[key]}", True
            if row["cross"]:
                hits.add(expected[key])
        elif key in banned:
            row["verdict"], row["correct"] = "violation", False
        else:
            judged = judgments.get(f"{key}|{rel['type']}")
            row["verdict"] = "judged" if judged is not None else "unjudged"
            row["correct"] = bool(judged["correct"]) if judged is not None else None
            row["judgment"] = (judged or {}).get("why")
        rows.append(row)
    cross = [r for r in rows if r["cross"]]
    correct = sum(1 for r in cross if r["correct"])
    return {
        "rows": rows,
        "relations_total": len(rows),
        "cross_total": len(cross),
        "cross_grounded": sum(1 for r in cross if r["grounded"]),
        "cross_hypotheses": sum(1 for r in cross if not r["grounded"]),
        "cross_correct": correct,
        "cross_unjudged": sum(1 for r in cross if r["verdict"] == "unjudged"),
        "violations": sum(1 for r in cross if r["verdict"] == "violation"),
        "precision": round(correct / len(cross), 3) if cross else None,
        "expected_found": sorted(hits, key=lambda e: int(e[1:])),
        "recall": round(len(hits) / len(corpus["expected_links"]), 3),
    }


CITE = re.compile(r"\[K(\d+)\]")


def cited_regions(answer: str, notes: list[dict[str, Any]]) -> list[str]:
    """Regions of the notes an answer cites; a number that is not a note does not count."""
    regions: set[str] = set()
    for n in {int(m) for m in CITE.findall(answer or "")}:
        if 1 <= n <= len(notes):
            regions.update(r for r in notes[n - 1]["regions"] if r)
    return sorted(regions)


def verdict(links: dict[str, Any], answers: list[dict[str, Any]]) -> dict[str, Any]:
    counts = [len(a["cited_regions"]) for a in answers]
    mean = round(sum(counts) / len(counts), 2) if counts else 0.0
    multi = sum(1 for c in counts if c >= 2)
    t = THRESHOLDS
    checks = {
        "precision": links["precision"] is not None and links["precision"] >= t["precision"]
        and links["violations"] <= t["max_violations"] and links["cross_unjudged"] == 0,
        "recall": links["recall"] >= t["recall"],
        "regions": mean >= t["mean_regions"] and multi >= t["answers_multi_region"],
    }
    return {"mean_regions": mean, "answers_multi_region": multi, "region_counts": counts,
            "checks": checks, "pass": all(checks.values())}


# -- notes for an answer -----------------------------------------------------

def concept_note(c: dict[str, Any]) -> dict[str, Any]:
    text = f"概念：{c['name']}。{c['description']}"
    if c.get("quote"):
        text += f" 原文：「{c['quote']}」"
    return {"kind": "concept", "ref": c["id"], "text": text, "regions": [c.get("region")]}


def relation_note(rel: dict[str, Any], graph: dict[str, Any]) -> dict[str, Any]:
    a, b = graph["concepts"].get(str(rel["source"])) or {}, graph["concepts"].get(str(rel["target"])) or {}
    text = f"連結：{a.get('name', rel['source'])} —{rel['type']}→ {b.get('name', rel['target'])}。{rel['notes']}"
    return {"kind": "relation", "ref": rel["id"], "text": text, "regions": [a.get("region"), b.get("region")]}


def walk_notes(seeds: list[str], graph: dict[str, Any], steps: int = WALK_STEPS,
               cap: int = NOTES_MAX) -> list[dict[str, Any]]:
    """Seed concepts, then the grounded relations around them, one and two steps out.
    A hypothesis (an end without a passage) is never walked."""
    concepts = graph["concepts"]
    grounded = [r for r in graph["relations"]
                if (concepts.get(str(r["source"])) or {}).get("passage")
                and (concepts.get(str(r["target"])) or {}).get("passage")]
    notes: list[dict[str, Any]] = []
    seen_concepts: set[str] = set()
    seen_relations: set[str] = set()

    def add_concept(ref: str) -> None:
        c = concepts.get(ref)
        if c and c["id"] not in seen_concepts and len(notes) < cap:
            seen_concepts.add(c["id"])
            notes.append(concept_note(c))

    frontier = []
    for ref in seeds:
        add_concept(ref)
        frontier.append(concepts[ref]["id"] if ref in concepts else ref)
    for _ in range(steps):
        nxt = []
        for here in frontier:
            for r in grounded:
                ends = {concepts[str(r["source"])]["id"], concepts[str(r["target"])]["id"]}
                if here not in ends or r["id"] in seen_relations or len(notes) >= cap:
                    continue
                seen_relations.add(r["id"])
                notes.append(relation_note(r, graph))
                other = (ends - {here}) or {here}
                for o in other:
                    if o not in seen_concepts:
                        add_concept(o)
                        nxt.append(o)
        frontier = nxt
    return notes


def answer_prompt(question: str, notes: list[dict[str, Any]]) -> str:
    lines = ["筆記："] + [f"[K{i}] {n['text']}" for i, n in enumerate(notes, start=1)]
    if not notes:
        lines.append("（沒有筆記）")
    return "\n".join(lines + ["", f"問題：{question}"])


# -- model calls -------------------------------------------------------------

class Meter:
    """Counts every chat and embedding call, by phase."""

    def __init__(self) -> None:
        self.phase = "setup"
        self.rows: dict[str, dict[str, int]] = {}

    def add(self, *, calls: int = 0, prompt: int = 0, completion: int = 0, embed_tokens: int = 0,
            embed_calls: int = 0, retries: int = 0) -> None:
        row = self.rows.setdefault(self.phase, {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0,
                                                "embed_calls": 0, "embed_tokens": 0, "retries": 0})
        row["calls"] += calls
        row["prompt_tokens"] += prompt
        row["completion_tokens"] += completion
        row["embed_calls"] += embed_calls
        row["embed_tokens"] += embed_tokens
        row["retries"] += retries


def counted_router(meter: Meter) -> Any:
    from sai.models.routing import ModelRouter

    router = ModelRouter()
    original = router.generate_request

    def generate_request(*args: Any, **kwargs: Any) -> Any:
        for wait in (*RETRY_WAITS, None):
            response = original(*args, **kwargs)
            usage = getattr(response, "usage", None) or {}
            meter.add(calls=1, prompt=int(usage.get("prompt_tokens") or 0),
                      completion=int(usage.get("completion_tokens") or 0))
            if getattr(response, "status", "ok") == "ok" and not getattr(response, "error", None):
                return response
            code = str(getattr(response, "error_code", "") or "")
            # A used-up quota stops the run: the Owner allows Qwen's free quota only.
            if code in STOP_CODES or wait is None:
                raise SystemExit(f"provider failed ({meter.phase}): {code} {getattr(response, 'error', '')}")
            meter.add(retries=1)
            print(f"  retry in {wait}s after {code}: {str(getattr(response, 'error', ''))[:160]} "
                  f"{json.dumps(getattr(response, 'metadata', None) or {}, ensure_ascii=False, default=str)[:300]}",
                  flush=True)
            time.sleep(wait)
            # The router rests a route after an error; the retry is the recheck (as check_route does).
            state = router.health.get(PROVIDER, kwargs.get("model"))
            if state is not None:
                state.cooldown_until = None
        return response

    router.generate_request = generate_request
    return router


def chat(router: Any, model: str, system: str, prompt: str, *, task_type: str, max_tokens: int = 4096) -> str:
    from sai.models.provider_chain import walk
    from sai.models.schema import ModelRequest

    request = ModelRequest(prompt=prompt, system=system, temperature=0.0, max_tokens=max_tokens)
    response, _attempts, _stop = walk(router, request, provider=PROVIDER, models=[model], task_type=task_type)
    return str(getattr(response, "text", "") or "")


class Embeddings:
    def __init__(self, embedder: Any, meter: Meter) -> None:
        self.embedder, self.meter, self.cache = embedder, meter, {}

    def vectors(self, texts: list[str]) -> list[list[float]]:
        missing = [t for t in dict.fromkeys(texts) if t not in self.cache]
        for i in range(0, len(missing), 10):  # text-embedding-v4 takes at most 10 inputs per call
            batch = missing[i:i + 10]
            out = self.embedder.embed(batch)
            self.meter.add(embed_calls=1, embed_tokens=out.tokens)
            self.cache.update(zip(batch, out.vectors))
        return [self.cache[t] for t in texts]


def cosine(a: list[float], b: list[float]) -> float:
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


def concept_text(c: dict[str, Any]) -> str:
    return f"{c['name']}：{c['description']} {c.get('quote') or ''}".strip()


# -- the candidate link pass (harness only) ----------------------------------

def link_pass(service: Any, router: Any, model: str, emb: Embeddings, corpus: dict[str, Any],
              source_id: str, new_ids: list[str]) -> dict[str, Any]:
    """Compare each new concept with every concept grown before, by embedding, and let
    the model name the relation type. Writes through CognitivePlane.propose_relation."""
    from sai.cognition.capabilities import CognitivePlane, CognitiveProvenance, ProvenanceOrigin

    graph = snapshot(service.candidates, service.ref, corpus)
    unique = {c["id"]: c for c in graph["concepts"].values()}
    new = [unique[i] for i in new_ids if i in unique]
    old = [c for c in unique.values() if c["id"] not in set(new_ids)]
    if not new or not old:
        return {"shown": 0, "proposed": 0, "written": 0, "rejected": []}
    new_vecs = emb.vectors([concept_text(c) for c in new])
    old_vecs = emb.vectors([concept_text(c) for c in old])
    picked: dict[str, float] = {}
    for nv in new_vecs:
        ranked = sorted(((cosine(nv, ov), c["id"]) for ov, c in zip(old_vecs, old)), reverse=True)
        for score, cid in ranked[:LINK_NEIGHBOURS]:
            picked[cid] = max(picked.get(cid, 0.0), score)
    shown = [unique[cid] for cid in sorted(picked, key=lambda k: -picked[k])[:LINK_SHOWN_MAX]]
    ids = {f"N{i}": c for i, c in enumerate(new, start=1)} | {f"X{i}": c for i, c in enumerate(shown, start=1)}

    def line(key: str, c: dict[str, Any]) -> str:
        return f"{key} — {c['name']}：{c['description']}\n    passage: 「{c.get('quote') or '(none)'}」"

    prompt = "\n".join(["NEW CONCEPTS:"] + [line(k, c) for k, c in ids.items() if k[0] == "N"]
                       + ["", "EXISTING CONCEPTS:"] + [line(k, c) for k, c in ids.items() if k[0] == "X"])
    from sai.cognition.growth_engine import parse_proposal

    raw = chat(router, model, LINK_SYSTEM, prompt, task_type="knowledge_extraction")
    proposal = parse_proposal(raw)
    plane = CognitivePlane(service.ref, candidates=service.candidates, growth=service.growth,
                           run_id=f"link-{source_id}")
    written, rejected = 0, []
    for item in (proposal.get("relations") or [])[:8]:
        src, tgt = ids.get(str(item.get("source"))), ids.get(str(item.get("target")))
        if not src or not tgt or not str(item.get("rationale") or "").strip():
            rejected.append({"item": item, "reason": "unknown id or no rationale"})
            continue
        try:
            plane.propose_relation(
                source_ref=src["id"], target_ref=tgt["id"],
                relation_type=str(item.get("relation_type") or "RELATED_TO"),
                notes=str(item.get("notes") or "") or None,
                provenance=CognitiveProvenance(origin=ProvenanceOrigin.ASSISTANT_INFERENCE,
                                               run_id=f"link-{source_id}", source_refs=[f"corpus:{source_id}"],
                                               note=str(item["rationale"])[:400]),
            )
            written += 1
        except Exception as exc:  # noqa: BLE001 — recorded, the run continues
            rejected.append({"item": item, "reason": f"{type(exc).__name__}: {exc}"})
    return {"shown": len(shown), "shown_regions": [c.get("region") for c in shown],
            "proposed": len(proposal.get("relations") or []), "written": written,
            "rejected": rejected, "prompt": prompt, "raw": raw}


# -- run ---------------------------------------------------------------------

def run(approach: str, model: str, out: Path, corpus: dict[str, Any]) -> dict[str, Any]:
    from sai.cognition.candidates import CandidateKind
    from sai.runtime.growth_service import GrowthService

    meter = Meter()
    router = counted_router(meter)
    emb = None
    if approach == "candidate":
        from sai.models import embedding

        embedder = embedding.from_router(router)
        if embedder is None:
            raise SystemExit("no embedding provider: check config/models.yaml retrieval and DASHSCOPE_API_KEY")
        emb = Embeddings(embedder, meter)
    service = GrowthService(workspace_id=f"sai392-{approach}", router=router, enabled=True,
                            conversation_enabled=False)
    grant = {"provider": PROVIDER, "chain": [model]}
    passes = []
    for sid in corpus["order"]:
        src = corpus["by_source"][sid]
        text = "\n\n".join(src["paragraphs"])
        before = snapshot(service.candidates, service.ref, corpus)["concepts"]
        shown = [before.get(r["id"]) or {} for r in service.existing_context(text)]
        other = {c["id"] for c in before.values() if c.get("region") not in (None, src["region"])}
        meter.phase = "growth"
        started = time.perf_counter()
        outcome = service.from_activated_source(
            run_id=f"sai392-{sid}", text=text, source_ref=f"corpus:{sid}",
            title=src["title"], authority="USER_SUPPLIED", grant=grant)
        if not outcome.ok or not outcome.ran:
            raise SystemExit(f"growth failed on {sid}: {outcome.error or outcome.no_change_reason}")
        new_ids = [c.id for c in outcome.created if c.kind is CandidateKind.CONCEPT]
        row = {"source": sid, "seconds": round(time.perf_counter() - started, 1), "model": outcome.model,
               "created": [{"kind": c.kind.value, "title": c.title} for c in outcome.created],
               "rejected": outcome.rejected, "downgraded": outcome.downgraded,
               "existing_shown": len(shown),
               "existing_shown_other_region": sum(1 for c in shown if c.get("region") not in (None, src["region"])),
               "other_region_concepts": len(other)}
        if emb is not None:
            meter.phase = "link"
            row["link"] = link_pass(service, router, model, emb, corpus, sid, new_ids)
        passes.append(row)
        print(f"[{approach}] {sid}: {len(new_ids)} concepts, "
              f"{sum(1 for c in outcome.created if c.kind is CandidateKind.RELATION)} relations"
              + (f", link pass wrote {row['link']['written']}" if emb else ""), flush=True)

    graph = snapshot(service.candidates, service.ref, corpus)
    answers = []
    meter.phase = "answer"
    for q in corpus["questions"]:
        if approach == "baseline":
            notes = []
            for item in service.recall(q["text"]):
                ref = next((r for r in graph["relations"] if r["id"] == item.id), None)
                if ref is not None:
                    notes.append(relation_note(ref, graph))
                elif item.id in graph["concepts"]:
                    notes.append(concept_note(graph["concepts"][item.id]))
        else:
            unique = {c["id"]: c for c in graph["concepts"].values()}
            qv = emb.vectors([q["text"]])[0]
            cv = emb.vectors([concept_text(c) for c in unique.values()])
            seeds = [cid for _s, cid in sorted(((cosine(qv, v), cid) for v, cid in zip(cv, unique)),
                                               reverse=True)[:SEEDS]]
            notes = walk_notes(seeds, graph)
        prompt = answer_prompt(q["text"], notes)
        text = chat(router, model, ANSWER_SYSTEM, prompt, task_type="chat", max_tokens=2048)
        answers.append({"id": q["id"], "question": q["text"], "notes": notes, "prompt": prompt, "answer": text})
        print(f"[{approach}] {q['id']}: {len(notes)} notes", flush=True)

    result = {"approach": approach, "provider": PROVIDER, "model": model,
              "embedding_model": getattr(emb.embedder, "embedding_model", None) if emb else None,
              "passes": passes, "graph": graph, "answers": answers, "usage": meter.rows,
              "sources": len(corpus["order"])}
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{approach}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def funnel(result: dict[str, Any], links: dict[str, Any], corpus: dict[str, Any]) -> list[dict[str, Any]]:
    """Per expected link, how far it got: a grounded concept on each passage, the pair
    shown together in one link-pass prompt (candidate only), linked."""
    by_passage: dict[str, list[dict[str, Any]]] = {}
    for c in {c["id"]: c for c in result["graph"]["concepts"].values()}.values():
        if c.get("passage"):
            by_passage.setdefault(c["passage"], []).append(c)
    prompts = [p["link"]["prompt"] for p in result["passes"] if (p.get("link") or {}).get("prompt")]
    rows = []
    for e in corpus["expected_links"]:
        ca, cb = by_passage.get(e["a"], []), by_passage.get(e["b"], [])
        shown = any(any(f"— {x['name']}：" in p for x in ca) and any(f"— {y['name']}：" in p for y in cb)
                    for p in prompts) if prompts else None
        rows.append({"id": e["id"], "a_concepts": [c["name"] for c in ca], "b_concepts": [c["name"] for c in cb],
                     "both_grown": bool(ca and cb), "shown_together": shown,
                     "linked": e["id"] in links["expected_found"]})
    return rows


def score(out: Path, corpus: dict[str, Any], judgments_path: Optional[Path]) -> dict[str, Any]:
    judgments = yaml.safe_load(judgments_path.read_text(encoding="utf-8")) if judgments_path else {}
    summary = {}
    for approach in ("baseline", "candidate"):
        path = out / f"{approach}.json"
        if not path.exists():
            continue
        result = json.loads(path.read_text(encoding="utf-8"))
        links = score_links(result["graph"], corpus, judgments)
        answers = [{"id": a["id"], "cited_regions": cited_regions(a["answer"], a["notes"]),
                    "notes_regions": sorted({r for n in a["notes"] for r in n["regions"] if r})}
                   for a in result["answers"]]
        usage = result["usage"]
        total = {k: sum(row.get(k, 0) for row in usage.values()) for k in
                 ("calls", "prompt_tokens", "completion_tokens", "embed_calls", "embed_tokens", "retries")}
        summary[approach] = {
            "model": result["model"], "links": {k: v for k, v in links.items() if k != "rows"},
            "rows": links["rows"], "funnel": funnel(result, links, corpus), "answers": answers, "verdict": verdict(links, answers),
            "usage": usage, "usage_total": total,
            "per_source": {k: round(v / result["sources"], 1) for k, v in total.items()},
        }
    (out / "score.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def print_summary(summary: dict[str, Any]) -> None:
    for approach, s in summary.items():
        links, v = s["links"], s["verdict"]
        print(f"== {approach} ({s['model']})")
        print(f"  relations {links['relations_total']}, cross-region {links['cross_total']} "
              f"(grounded {links['cross_grounded']}, hypotheses {links['cross_hypotheses']}, "
              f"unjudged {links['cross_unjudged']}, violations {links['violations']})")
        print(f"  precision {links['precision']}  recall {links['recall']} {links['expected_found']}")
        print(f"  regions per answer {v['region_counts']} mean {v['mean_regions']}  checks {v['checks']} "
              f"pass={v['pass']}")
        print(f"  usage {s['usage_total']}  per source {s['per_source']}")
        for f in s["funnel"]:
            print(f"    {f['id']}: grown {f['a_concepts']} / {f['b_concepts']} shown_together={f['shown_together']} "
                  f"linked={f['linked']}")
        for r in s["rows"]:
            if r["cross"]:
                print(f"    [{r['verdict']}] {r['a']} ({r['a_passage']}) -{r['type']}-> {r['b']} ({r['b_passage']})")


def scratch_root() -> Path:
    root = Path(tempfile.mkdtemp(prefix="sai392-"))
    shutil.copytree(ROOT / "config", root / "config")
    (root / "data").mkdir()
    return root


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_run = sub.add_parser("run")
    p_run.add_argument("--approach", choices=("baseline", "candidate"), required=True)
    p_run.add_argument("--env-file", required=True, help="dotenv file with DASHSCOPE_API_KEY")
    p_run.add_argument("--model", default=DEFAULT_MODEL)
    p_run.add_argument("--out", required=True)
    p_score = sub.add_parser("score")
    p_score.add_argument("--out", required=True)
    p_score.add_argument("--judgments", default="")
    args = parser.parse_args(argv)
    corpus = load_corpus()
    if args.cmd == "run":
        from dotenv import dotenv_values

        key = dotenv_values(args.env_file).get("DASHSCOPE_API_KEY") or ""
        if not key:
            raise SystemExit("DASHSCOPE_API_KEY is not in the env file")
        os.environ["DASHSCOPE_API_KEY"] = key
        os.environ["SAI_ROOT"] = str(scratch_root())  # router logs and health go here, never to data/
        run(args.approach, args.model, Path(args.out), corpus)
        return 0
    print_summary(score(Path(args.out), corpus, Path(args.judgments) if args.judgments else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

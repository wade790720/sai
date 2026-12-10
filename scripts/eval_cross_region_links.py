"""Cross-region link experiment: can Sai grow source-backed links between concepts
of different regions, and does an answer use them?

    python scripts/eval_cross_region_links.py run --approach baseline  --out <dir> [--run r1]
    python scripts/eval_cross_region_links.py run --approach candidate --out <dir> [--run r1]
    python scripts/eval_cross_region_links.py run --approach verified --provider qwen --env-file <dotenv> --out <dir>
    python scripts/eval_cross_region_links.py run ... [--growth-thinking off] [--link-thinking off] [--answer-thinking on]
    python scripts/eval_cross_region_links.py sheet --out <dir> [<dir> ...] [--seed 409]
    python scripts/eval_cross_region_links.py score --out <dir> [--judgments <yaml>]

`run` reads tests/fixtures/cross_region/corpus.yaml in its fixed order into an
in-memory candidate store, then answers the corpus questions. Generation calls go
to --provider only (`codex_subscription` by default, the ChatGPT plan, with the plan's own model unless
--model names one; or `qwen`, which needs --env-file with DASHSCOPE_API_KEY);
the `retrieval:` embedding model is the configured engine. It works in a scratch SAI_ROOT and never touches data/.

- baseline: the production path, unchanged. Growth is
  GrowthService.from_activated_source (existing_context: 24 lexical rows);
  the answer notes are GrowthService.recall (lexical, at most 4, no walk).
- candidate: the same growth pass, then a link pass that lives only here: each
  new concept is compared by embedding with every concept already grown, the
  closest ones go to the model, and the model names the relation type. The
  answer notes start from the concepts closest to the question by embedding and
  walk grounded relations one and two steps outward.
- mechanism: the candidate, but the link pass must name the mechanism both
  passages share and copy one sentence from each; a quote not in its passage is
  rejected.
- rerank: the candidate, but the nearest concepts pass a rerank floor first.
- mechanism_rerank: both.
- link_only: the candidate, but growth's own cross-region relations are dropped from
  the store after each growth pass, so only the link pass writes cross-region links.
- verified: link_only, with a pool of 10 nearest concepts; every relation the link
  pass proposes is checked again with the mechanism rules and written only if it passes.

`sheet` writes every distinct link that needs a hand judgment, from every run in
--out, shuffled and without the approach or run, for a blind judge.
`score` needs no model. It reads the run files and the hand judgments, and gives
each approach the median of its runs.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml

from sai.cognition.grounding import normalize, segment_id_for_quote

CORPUS = ROOT / "tests" / "fixtures" / "cross_region" / "corpus.yaml"
PROVIDER = "codex_subscription"
GEN_PROVIDERS = ("codex_subscription", "qwen")
#: "" is the plan's default model: the call sends no model name.
DEFAULT_MODEL = {"codex_subscription": "", "qwen": "qwen3.8-max"}

LINK_NEIGHBOURS = 5
LINK_SHOWN_MAX = 16
#: SAI-403: Qwen3-Reranker-0.6B scores concept pairs near 0 or near 1. On the pairs SAI-403 reranked,
#: 0.1 keeps 15 of 37 expected-link pairs among 38 kept, 0.5 keeps 8 among 21 (docs/reports/sai-500/).
#: 0.1 was chosen in-sample on the retired cloud embedder's pool; re-check on the first real harness run.
#: Production's RELEVANCE_MIN is for question-to-passage and does not carry over.
RERANK_POOL = 10
RERANK_MIN = 0.1
_ARM = {"mechanism": False, "rerank": False, "drop_growth_cross": False, "verify": False,
        "neighbours": LINK_NEIGHBOURS, "shown_max": LINK_SHOWN_MAX}
APPROACHES: dict[str, Optional[dict[str, Any]]] = {
    "baseline": None, "candidate": _ARM, "mechanism": {**_ARM, "mechanism": True},
    "rerank": {**_ARM, "rerank": True}, "mechanism_rerank": {**_ARM, "mechanism": True, "rerank": True},
    "link_only": {**_ARM, "drop_growth_cross": True},
    "verified": {**_ARM, "drop_growth_cross": True, "verify": True, "neighbours": 10, "shown_max": 30},
}
SHEET_SEED = 409
MIN_RUNS = 3
SEEDS = 4
WALK_STEPS = 2
NOTES_MAX = 12

RETRY_WAITS = (20, 60, 120)
STOP_CODES = frozenset({"QUOTA_EXHAUSTED", "BILLING", "AUTH", "AUTHENTICATION", "INVALID_MODEL"})

#: SAI-422/429: None sends no enable_thinking, so the phase keeps what production sends (growth: off since SAI-428).
THINKING: dict[str, Optional[bool]] = {"growth": None, "link": None, "answer": None}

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

MECHANISM_SYSTEM = """You connect NEW concepts, just grown from one source, to EXISTING concepts grown from other sources.

Return ONLY a JSON object: {"relations": [{"source": "N1", "target": "X3", "relation_type": "", "mechanism": "", "source_quote": "", "target_quote": "", "rationale": ""}]}

RULES
- "source" is a NEW id, "target" an EXISTING id. Never invent an id.
- Propose a relation only when both passages describe the same mechanism. A shared word or a shared broad topic is not a reason.
- "mechanism" names, in one sentence in the language of the passages, the mechanism both passages describe. If you cannot name one, do not propose the relation.
- "source_quote" is one sentence copied exactly from the source concept's passage, and "target_quote" one sentence copied exactly from the target concept's passage. Each must show the mechanism on its side.
- relation_type is one of: SUPPORTS, CONTRADICTS, QUALIFIES, USES, PART_OF, GENERALIZES, SPECIALIZES, APPLIES_TO, ANALOGOUS_TO, RELATED_TO.
- "rationale" says why the link will matter later.
- Returning {"relations": []} is a normal result. At most 8 relations."""

VERIFY_SYSTEM = """You check relations another step proposed between concepts grown from different sources. Be strict.

Return ONLY a JSON object: {"checks": [{"id": "V1", "mechanism": "", "source_quote": "", "target_quote": ""}]}

RULES
- Check every relation V1, V2, ... on its own. Return one entry per id.
- Keep a relation only when both passages describe the same mechanism and the relation type fits it. A shared word or a shared broad topic is not a reason.
- "mechanism" names, in one sentence in the language of the passages, the mechanism both passages describe. If you cannot name one, or the type does not fit, return "mechanism": "" for that id.
- "source_quote" is one sentence copied exactly from the source concept's passage, and "target_quote" one sentence copied exactly from the target concept's passage. Each must show the mechanism on its side."""

ANSWER_SYSTEM = """你是 Sai。用繁體中文回答使用者的問題。
下面的筆記是 Sai 從使用者讀過的來源長出的知識。
用到某條筆記時，在那句話後面標上它的編號，例如 [K2]。沒用到的筆記不要標。
筆記不夠時，可以用你自己的知識，但不要為它標編號。回答控制在 400 字以內。"""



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
    return segment_id_for_quote(corpus["passages"], quote) if quote else None


def quote_of(provenance: Optional[dict[str, Any]]) -> str:
    support = str((provenance or {}).get("support") or "")
    return support.split(": ", 1)[1] if ": " in support else support


def source_of(refs: list[str]) -> Optional[str]:
    for ref in refs or []:
        if str(ref).startswith("corpus:"):
            return str(ref)[len("corpus:"):]
    return None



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



def link_key(a: Optional[str], b: Optional[str]) -> str:
    return "|".join(sorted([str(a), str(b)]))


def score_links(graph: dict[str, Any], corpus: dict[str, Any],
                judgments: Optional[dict[str, Any]] = None) -> dict[str, Any]:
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



class Meter:

    def __init__(self) -> None:
        self.phase = "setup"
        self.rows: dict[str, dict[str, int]] = {}

    def add(self, *, calls: int = 0, prompt: int = 0, completion: int = 0, embed_tokens: int = 0,
            embed_calls: int = 0, rerank_calls: int = 0, rerank_tokens: int = 0, retries: int = 0,
            reasoning: int = 0) -> None:
        row = self.rows.setdefault(self.phase, dict.fromkeys(USAGE_KEYS, 0))
        row["calls"] += calls
        row["prompt_tokens"] += prompt
        row["completion_tokens"] += completion
        row["reasoning_tokens"] += reasoning
        row["embed_calls"] += embed_calls
        row["embed_tokens"] += embed_tokens
        row["rerank_calls"] += rerank_calls
        row["rerank_tokens"] += rerank_tokens
        row["retries"] += retries


USAGE_KEYS = ("calls", "prompt_tokens", "completion_tokens", "reasoning_tokens", "embed_calls", "embed_tokens",
              "rerank_calls", "rerank_tokens", "retries")


def counted_router(meter: Meter) -> Any:
    from sai.models.routing import ModelRouter

    router = ModelRouter()
    original = router.generate_request

    def generate_request(*args: Any, **kwargs: Any) -> Any:
        want = THINKING.get(meter.phase)
        if want is not None and PROVIDER == "qwen":
            request = args[0] if args else kwargs["request"]
            meta = dict(request.metadata or {})
            meta["extra_body"] = {**(meta.get("extra_body") or {}), "enable_thinking": want}
            request.metadata = meta
        for wait in (*RETRY_WAITS, None):
            response = original(*args, **kwargs)
            usage = getattr(response, "usage", None) or {}
            # Qwen reports prompt/completion tokens, the Codex CLI input/output tokens.
            meter.add(calls=1, prompt=int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0),
                      completion=int(usage.get("completion_tokens") or usage.get("output_tokens") or 0),
                      reasoning=int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0))
            if getattr(response, "status", "ok") == "ok" and not getattr(response, "error", None):
                return response
            code = str(getattr(response, "error_code", "") or "")
            if code in STOP_CODES or wait is None:
                raise SystemExit(f"provider failed ({meter.phase}): {code} {getattr(response, 'error', '')}")
            meter.add(retries=1)
            print(f"  retry in {wait}s after {code}: {str(getattr(response, 'error', ''))[:160]} "
                  f"{json.dumps(getattr(response, 'metadata', None) or {}, ensure_ascii=False, default=str)[:300]}",
                  flush=True)
            time.sleep(wait)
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
        for i in range(0, len(missing), 10):
            batch = missing[i:i + 10]
            out = self.embedder.embed(batch)
            self.meter.add(embed_calls=1, embed_tokens=out.tokens)
            self.cache.update(zip(batch, out.vectors))
        return [self.cache[t] for t in texts]

    def rerank(self, query: str, documents: list[str]) -> list[tuple[int, float]]:
        out = self.embedder.rerank(query, documents)
        self.meter.add(rerank_calls=1, rerank_tokens=out.tokens)
        return list(out.scores)


def cosine(a: list[float], b: list[float]) -> float:
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


def concept_text(c: dict[str, Any]) -> str:
    return f"{c['name']}：{c['description']} {c.get('quote') or ''}".strip()



def quote_problem(item: dict[str, Any], src: dict[str, Any], tgt: dict[str, Any]) -> Optional[str]:
    if not str(item.get("mechanism") or "").strip():
        return "no mechanism"
    for side, concept in (("source", src), ("target", tgt)):
        quote = normalize(str(item.get(f"{side}_quote") or ""))
        if not quote or quote not in normalize(concept.get("quote") or ""):
            return f"{side} quote not in passage"
    return None


def concept_line(key: str, c: dict[str, Any]) -> str:
    return f"{key} — {c['name']}：{c['description']}\n    passage: 「{c.get('quote') or '(none)'}」"


def verify_prompt(items: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]) -> str:
    return "\n\n".join(
        "\n".join([f"V{n}", concept_line("  SOURCE", src),
                   f"  RELATION: {item.get('relation_type') or 'RELATED_TO'}", concept_line("  TARGET", tgt)])
        for n, (item, src, tgt) in enumerate(items, start=1))


def verify_checks(parsed: dict[str, Any], count: int) -> list[Optional[dict[str, Any]]]:
    by_id = {str(c.get("id")): c for c in (parsed.get("checks") or []) if isinstance(c, dict)}
    return [by_id.get(f"V{n}") for n in range(1, count + 1)]


def ask_json(router: Any, model: str, system: str, prompt: str) -> tuple[Optional[dict[str, Any]], list[str]]:
    from sai.cognition.growth_engine import GrowthError, parse_proposal

    raws: list[str] = []
    for _attempt in range(2):
        raws.append(chat(router, model, system, prompt, task_type="knowledge_extraction"))
        try:
            return parse_proposal(raws[-1]), raws
        except GrowthError:
            continue
    return None, raws


def link_pass(service: Any, router: Any, model: str, emb: Embeddings, corpus: dict[str, Any],
              source_id: str, new_ids: list[str], arm: dict[str, Any]) -> dict[str, Any]:
    from sai.cognition.capabilities import CognitivePlane, CognitiveProvenance, ProvenanceOrigin

    mechanism, rerank = arm["mechanism"], arm["rerank"]
    graph = snapshot(service.candidates, service.ref, corpus)
    unique = {c["id"]: c for c in graph["concepts"].values()}
    new = [unique[i] for i in new_ids if i in unique]
    old = [c for c in unique.values() if c["id"] not in set(new_ids)]
    if not new or not old:
        return {"shown": 0, "proposed": 0, "written": 0, "rejected": []}
    new_vecs = emb.vectors([concept_text(c) for c in new])
    old_vecs = emb.vectors([concept_text(c) for c in old])
    picked: dict[str, float] = {}
    reranked: list[dict[str, Any]] = []
    for nc, nv in zip(new, new_vecs):
        ranked = sorted(((cosine(nv, ov), c["id"]) for ov, c in zip(old_vecs, old)), reverse=True)
        if not rerank:
            for score, cid in ranked[:arm["neighbours"]]:
                picked[cid] = max(picked.get(cid, 0.0), score)
            continue
        pool = [unique[cid] for _s, cid in ranked[:RERANK_POOL]]
        kept = 0
        for i, score in emb.rerank(concept_text(nc), [concept_text(c) for c in pool]):
            keep = score >= RERANK_MIN and kept < arm["neighbours"]
            reranked.append({"new": nc["id"], "old": pool[i]["id"], "score": round(score, 3), "kept": keep})
            if keep:
                kept += 1
                picked[pool[i]["id"]] = max(picked.get(pool[i]["id"], 0.0), score)
    shown = [unique[cid] for cid in sorted(picked, key=lambda k: -picked[k])[:arm["shown_max"]]]
    if not shown:
        return {"shown": 0, "proposed": 0, "written": 0, "rejected": [], "reranked": reranked}
    ids = {f"N{i}": c for i, c in enumerate(new, start=1)} | {f"X{i}": c for i, c in enumerate(shown, start=1)}
    prompt = "\n".join(["NEW CONCEPTS:"] + [concept_line(k, c) for k, c in ids.items() if k[0] == "N"]
                       + ["", "EXISTING CONCEPTS:"] + [concept_line(k, c) for k, c in ids.items() if k[0] == "X"])
    proposal, raws = ask_json(router, model, MECHANISM_SYSTEM if mechanism else LINK_SYSTEM, prompt)
    raw = raws[-1]
    failed = {"shown": len(shown), "proposed": 0, "written": 0, "rejected": [], "reranked": reranked,
              "prompt": prompt, "raw": raw, "parse_retries": raws[:-1]}
    if proposal is None:
        return {**failed, "link_failed": "proposal"}
    rejected: list[dict[str, Any]] = []
    valid: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = []
    for item in (proposal.get("relations") or [])[:8]:
        src, tgt = ids.get(str(item.get("source"))), ids.get(str(item.get("target")))
        if not src or not tgt or not str(item.get("rationale") or "").strip():
            rejected.append({"item": item, "reason": "unknown id or no rationale"})
            continue
        problem = quote_problem(item, src, tgt) if mechanism else None
        if problem:
            rejected.append({"item": item, "reason": problem})
            continue
        valid.append((item, src, tgt))
    verify: dict[str, Any] = {}
    if arm["verify"] and valid:
        verify["prompt"] = verify_prompt(valid)
        parsed, raws = ask_json(router, model, VERIFY_SYSTEM, verify["prompt"])
        verify["raw"], verify["parse_retries"] = raws[-1], raws[:-1]
        if parsed is None:
            return {**failed, "proposed": len(proposal.get("relations") or []), "verify": verify,
                    "link_failed": "verify"}
        checked = []
        for (item, src, tgt), check in zip(valid, verify_checks(parsed, len(valid))):
            problem = "no verify entry" if check is None else quote_problem(check, src, tgt)
            if problem:
                rejected.append({"item": item, "check": check, "reason": f"verify: {problem}"})
                continue
            checked.append(({**item, "mechanism": check["mechanism"], "source_quote": check.get("source_quote"),
                             "target_quote": check.get("target_quote")}, src, tgt))
        verify["passed"] = len(checked)
        valid = checked
    plane = CognitivePlane(service.ref, candidates=service.candidates, growth=service.growth,
                           run_id=f"link-{source_id}")
    written = 0
    for item, src, tgt in valid:
        notes = str(item.get("mechanism") if mechanism or arm["verify"] else item.get("notes") or "").strip()
        try:
            plane.propose_relation(
                source_ref=src["id"], target_ref=tgt["id"],
                relation_type=str(item.get("relation_type") or "RELATED_TO"),
                notes=notes or None,
                provenance=CognitiveProvenance(origin=ProvenanceOrigin.ASSISTANT_INFERENCE,
                                               run_id=f"link-{source_id}", source_refs=[f"corpus:{source_id}"],
                                               note=str(item["rationale"])[:400]),
            )
            written += 1
        except Exception as exc:
            rejected.append({"item": item, "reason": f"{type(exc).__name__}: {exc}"})
    return {"shown": len(shown), "shown_regions": [c.get("region") for c in shown],
            "proposed": len(proposal.get("relations") or []), "written": written,
            "rejected": rejected, "reranked": reranked, "prompt": prompt, "raw": raw,
            "parse_retries": failed["parse_retries"], **({"verify": verify} if verify else {})}


def drop_growth_cross(store: Any, owner: Any, corpus: dict[str, Any],
                      created_ids: list[str]) -> list[dict[str, Any]]:
    graph = snapshot(store, owner, corpus)
    created, dropped = set(created_ids), []
    for rel in graph["relations"]:
        a, b = graph["concepts"].get(str(rel["source"])), graph["concepts"].get(str(rel["target"]))
        ra, rb = (a or {}).get("region"), (b or {}).get("region")
        if rel["id"] in created and ra and rb and ra != rb:
            dropped.append({**rel, "a": a["name"], "b": b["name"], "a_passage": a.get("passage"),
                            "b_passage": b.get("passage")})
    with store._lock:
        for rel in dropped:
            store._by_id.pop(rel["id"], None)
            store._order.remove(rel["id"])
    return dropped



def run(approach: str, model: str, out: Path, corpus: dict[str, Any], tag: str = "") -> dict[str, Any]:
    from sai.cognition.candidates import CandidateKind
    from sai.runtime.growth_service import GrowthService

    meter = Meter()
    router = counted_router(meter)
    emb = None
    arm = APPROACHES[approach]
    if arm is not None:
        from sai.models import embedding

        embedder = embedding.from_router(router)
        if embedder is None:
            raise SystemExit("no embedding provider: check config/models.yaml retrieval and the server")
        emb = Embeddings(embedder, meter)
    service = GrowthService(workspace_id=f"sai392-{approach}", router=router, enabled=True,
                            conversation_enabled=False)
    grant = {"provider": PROVIDER, "chain": [model]}
    name = f"{approach}{'-' + tag if tag else ''}"
    partial = out / f"{name}.partial.json"
    header = {"approach": approach, "run": tag, "provider": PROVIDER, "model": model,
              "embedding_model": getattr(emb.embedder, "embedding_model", None) if emb else None,
              "sources": len(corpus["order"]), "thinking": dict(THINKING)}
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
        dropped = (drop_growth_cross(service.candidates, service.ref, corpus,
                                     [c.id for c in outcome.created if c.kind is CandidateKind.RELATION])
                   if arm is not None and arm["drop_growth_cross"] else None)
        row = {"source": sid, "seconds": round(time.perf_counter() - started, 1), "model": outcome.model,
               "created": [{"kind": c.kind.value, "title": c.title} for c in outcome.created],
               "rejected": outcome.rejected, "downgraded": outcome.downgraded,
               "existing_shown": len(shown),
               "existing_shown_other_region": sum(1 for c in shown if c.get("region") not in (None, src["region"])),
               "other_region_concepts": len(other)}
        if dropped is not None:
            row["growth_cross_dropped"] = dropped
        if emb is not None:
            meter.phase = "link"
            row["link"] = link_pass(service, router, model, emb, corpus, sid, new_ids, arm)
        passes.append(row)
        print(f"[{approach}] {sid}: {len(new_ids)} concepts, "
              f"{sum(1 for c in outcome.created if c.kind is CandidateKind.RELATION)} relations"
              + (f" ({len(dropped)} cross-region dropped)" if dropped is not None else "")
              + (f", link pass wrote {row['link']['written']}" if emb else "")
              + (f", LINK PASS FAILED ({row['link']['link_failed']})" if emb and row["link"].get("link_failed") else ""),
              flush=True)
        save(partial, {**header, "complete": False, "passes": passes, "usage": meter.rows})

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

    result = {**header, "passes": passes, "graph": graph, "answers": answers, "usage": meter.rows}
    save(out / f"{name}.json", result)
    partial.unlink(missing_ok=True)
    return result


def save(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def funnel(result: dict[str, Any], links: dict[str, Any], corpus: dict[str, Any]) -> list[dict[str, Any]]:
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


REJECTION_REASONS = (("unknown relation_type", "unknown type"), ("does not exist", "does not exist"),
                     ("quote is not in the segment", "quote not in segment"), ("ambiguous", "ambiguous"),
                     ("to itself", "self relation"), ("duplicate relation", "duplicate"))


def rejection_counts(result: dict[str, Any]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {"growth": {}, "link": {}}
    for p in result["passes"]:
        for stage, items in (("growth", p.get("rejected") or []), ("link", (p.get("link") or {}).get("rejected") or [])):
            for item in items:
                text = str(item.get("reason") or "")
                reason = next((name for needle, name in REJECTION_REASONS if needle in text), text[:40] or "other")
                key = f"{item.get('kind', 'relation')}: {reason}"
                out[stage][key] = out[stage].get(key, 0) + 1
    return out


def run_files(out: Path) -> list[Path]:
    return sorted(p for p in out.glob("*.json")
                  if p.stem.split("-", 1)[0] in APPROACHES and not p.name.endswith(".partial.json"))


def judge_key(row: dict[str, Any]) -> str:
    return f"{link_key(row['a_passage'], row['b_passage'])}|{row['type']}"


PROMPT_ID = re.compile(r"(?<![A-Za-z0-9])[NXV]\d+(?![0-9])")


def judging_sheet(out: Path | list[Path], corpus: dict[str, Any],
                  seed: Optional[int] = SHEET_SEED) -> list[dict[str, Any]]:
    text = {p["id"]: p["text"] for p in corpus["passages"]}
    items: dict[str, dict[str, Any]] = {}
    for path in (p for o in ([out] if isinstance(out, Path) else out) for p in run_files(o)):
        result = json.loads(path.read_text(encoding="utf-8"))
        for row in score_links(result["graph"], corpus, {})["rows"]:
            if not row["cross"] or row["verdict"] != "unjudged":
                continue
            key = judge_key(row)
            first, second = sorted([row["a_passage"], row["b_passage"]])
            item = items.setdefault(key, {"key": key, "type": row["type"],
                                          "passage_1": {"id": first, "text": text[first]},
                                          "passage_2": {"id": second, "text": text[second]},
                                          "statements": set()})
            item["statements"].add(f"{row['a']} ({row['a_passage']}) -{row['type']}-> {row['b']} "
                                   f"({row['b_passage']}): {PROMPT_ID.sub('該概念', row['notes'])}")
    rows = [dict(i, statements=sorted(i["statements"])) for i in items.values()]
    random.Random(seed).shuffle(rows)
    for n, row in enumerate(rows, start=1):
        row["id"] = f"J{n:03d}"
    return rows


def run_summary(result: dict[str, Any], corpus: dict[str, Any], judgments: dict[str, Any]) -> dict[str, Any]:
    links = score_links(result["graph"], corpus, judgments)
    answers = [{"id": a["id"], "cited_regions": cited_regions(a["answer"], a["notes"]),
                "notes_regions": sorted({r for n in a["notes"] for r in n["regions"] if r})}
               for a in result["answers"]]
    usage = result["usage"]
    total = {k: sum(row.get(k, 0) for row in usage.values()) for k in USAGE_KEYS}
    return {
        "approach": result["approach"], "run": result.get("run", ""), "model": result["model"],
        "links": {k: v for k, v in links.items() if k != "rows"},
        "rows": links["rows"], "funnel": funnel(result, links, corpus), "answers": answers,
        "verdict": verdict(links, answers), "rejections": rejection_counts(result),
        "relations_by": {by: sum(1 for r in result["graph"]["relations"] if r["by"] == by)
                         for by in ("growth", "link")},
        "link_failed": [p["source"] for p in result["passes"] if (p.get("link") or {}).get("link_failed")],
        "usage": usage, "usage_total": total,
        "per_source": {k: round(v / result["sources"], 1) for k, v in total.items()},
    }


def arm_verdict(runs: list[dict[str, Any]]) -> dict[str, Any]:
    values = {
        "precision": [r["links"]["precision"] or 0.0 for r in runs],
        "violations": [r["links"]["violations"] for r in runs],
        "recall": [r["links"]["recall"] for r in runs],
        "mean_regions": [r["verdict"]["mean_regions"] for r in runs],
        "answers_multi_region": [r["verdict"]["answers_multi_region"] for r in runs],
    }
    med = {k: statistics.median(v) if v else None for k, v in values.items()}
    t = THRESHOLDS
    complete = len(runs) >= MIN_RUNS
    checks = {
        "precision": complete and med["precision"] >= t["precision"] and med["violations"] <= t["max_violations"],
        "recall": complete and med["recall"] >= t["recall"],
        "regions": complete and med["mean_regions"] >= t["mean_regions"]
        and med["answers_multi_region"] >= t["answers_multi_region"],
    }
    unjudged = sum(r["links"]["cross_unjudged"] for r in runs)
    return {"runs": len(runs), "complete": complete, "unjudged": unjudged,
            "values": values, "median": med,
            "range": {k: [min(v), max(v)] if v else None for k, v in values.items()},
            "checks": checks, "pass": complete and unjudged == 0 and all(checks.values())}


def score(out: Path, corpus: dict[str, Any], judgments_path: Optional[Path]) -> dict[str, Any]:
    judgments = (yaml.safe_load(judgments_path.read_text(encoding="utf-8")) or {}) if judgments_path else {}
    runs = {p.stem: run_summary(json.loads(p.read_text(encoding="utf-8")), corpus, judgments)
            for p in run_files(out)}
    arms = {a: arm_verdict([r for r in runs.values() if r["approach"] == a])
            for a in APPROACHES if any(r["approach"] == a for r in runs.values())}
    summary = {"runs": runs, "arms": arms}
    (out / "score.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def print_summary(summary: dict[str, Any], *, detail: bool = True) -> None:
    for name, s in summary["runs"].items():
        links, v = s["links"], s["verdict"]
        print(f"== {name} ({s['model']})")
        print(f"  relations {links['relations_total']} {s['relations_by']}, cross-region {links['cross_total']} "
              f"(grounded {links['cross_grounded']}, hypotheses {links['cross_hypotheses']}, "
              f"unjudged {links['cross_unjudged']}, violations {links['violations']})")
        print(f"  precision {links['precision']}  recall {links['recall']} {links['expected_found']}")
        print(f"  regions per answer {v['region_counts']} mean {v['mean_regions']}  checks {v['checks']}")
        print(f"  rejections {s['rejections']}")
        print(f"  usage {s['usage_total']}  per source {s['per_source']}")
        if not detail:
            continue
        for f in s["funnel"]:
            print(f"    {f['id']}: grown {f['a_concepts']} / {f['b_concepts']} shown_together={f['shown_together']} "
                  f"linked={f['linked']}")
        for r in s["rows"]:
            if r["cross"]:
                print(f"    [{r['verdict']}] {r['a']} ({r['a_passage']}) -{r['type']}-> {r['b']} ({r['b_passage']})")
    for arm, a in summary["arms"].items():
        print(f"## {arm}: runs {a['runs']} median {a['median']} range {a['range']} "
              f"checks {a['checks']} unjudged {a['unjudged']} pass={a['pass']}")


def scratch_root() -> Path:
    root = Path(tempfile.mkdtemp(prefix="sai392-"))
    shutil.copytree(ROOT / "config", root / "config")
    (root / "data").mkdir()
    return root


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_run = sub.add_parser("run")
    p_run.add_argument("--approach", choices=tuple(APPROACHES), required=True)
    p_run.add_argument("--env-file", help="dotenv file with DASHSCOPE_API_KEY (for --provider qwen)")
    p_run.add_argument("--model", help="default: the provider's entry in DEFAULT_MODEL")
    p_run.add_argument(
        "--provider",
        choices=GEN_PROVIDERS,
        default=GEN_PROVIDERS[0],
        help="generation provider; embeddings use the configured retrieval engine",
    )
    p_run.add_argument("--out", required=True)
    p_run.add_argument("--run", default="", help="run label; the file is <approach>-<run>.json")
    for phase in THINKING:
        p_run.add_argument(f"--{phase}-thinking", choices=("on", "off"),
                           help=f"send enable_thinking on every Qwen {phase} call; unset sends nothing extra")
    p_sheet = sub.add_parser("sheet")
    p_sheet.add_argument("--out", required=True, nargs="+", help="one sheet over every run in these folders")
    p_sheet.add_argument("--seed", type=int, default=SHEET_SEED)
    p_score = sub.add_parser("score")
    p_score.add_argument("--out", required=True)
    p_score.add_argument("--judgments", default="")
    p_score.add_argument("--brief", action="store_true", help="no per-link lines")
    args = parser.parse_args(argv)
    corpus = load_corpus()
    if args.cmd == "run":
        from dotenv import dotenv_values

        global PROVIDER
        PROVIDER = args.provider
        if PROVIDER == "qwen":
            key = (dotenv_values(args.env_file).get("DASHSCOPE_API_KEY") if args.env_file else None) or ""
            if not key:
                raise SystemExit("--provider qwen needs --env-file with DASHSCOPE_API_KEY")
            os.environ["DASHSCOPE_API_KEY"] = key
        os.environ["SAI_ROOT"] = str(scratch_root())
        if PROVIDER == "codex_subscription":
            os.environ["SAI_CODEX_SUBSCRIPTION"] = "1"
        for phase in THINKING:
            value = getattr(args, f"{phase}_thinking")
            THINKING[phase] = None if value is None else value == "on"
        model = DEFAULT_MODEL[PROVIDER] if args.model is None else args.model
        run(args.approach, model, Path(args.out), corpus, args.run)
        return 0
    if args.cmd == "sheet":
        rows = judging_sheet([Path(o) for o in args.out], corpus, seed=args.seed)
        path = Path(args.out[0]) / "judging-sheet.yaml"
        path.write_text(yaml.safe_dump(rows, allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8")
        print(f"{len(rows)} links to judge: {path}")
        return 0
    print_summary(score(Path(args.out), corpus, Path(args.judgments) if args.judgments else None),
                  detail=not args.brief)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

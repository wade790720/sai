"""Retrieval-stage experiment: concepts, claims and links on one path for chat.

    python scripts/eval_claims_links_retrieval.py probe --env-file <dotenv> --out <dir>
    python scripts/eval_claims_links_retrieval.py run --graph candidate-r1 --env-file <dotenv> --out <dir>
    python scripts/eval_claims_links_retrieval.py score --out <dir>

question -> semantic seeds (concepts and claims) -> walk links one and two steps
-> attach claims to the concepts reached -> status gate -> evidence -> source check.

The concepts and links are the graphs SAI-403 stored; nothing grows here, so no
generation model is called. `run` calls only the `retrieval:` embedding model
(text-embedding-v4), in a scratch SAI_ROOT. The claims are a MOCK store built
from the corpus and tests/fixtures/cross_region/retrieval.yaml. No answer is
written: this measures what reaches an answer, not the answer.

Arms: chat_recall (production candidate recall, lexical, no claims),
semantic_walk (seed floor 0.45) and semantic_walk_strict (seed floor 0.55).
The design and thresholds: docs/reports/2026-11-13-sai-384-claims-links-retrieval.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from scripts import eval_cross_region_links as ref  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "cross_region" / "retrieval.yaml"
GRAPH_DIR = ROOT / "docs" / "reports" / "2026-11-12-sai-403"
PRIMARY = ("candidate-r1", "candidate-r2", "candidate-r3")
SECONDARY = ("baseline-r1", "baseline-r2", "baseline-r3")

#: Seed floors on cosine. Pre-registered, not measured (no earlier cosine data for this model).
FLOORS = {"semantic_walk": 0.45, "semantic_walk_strict": 0.55}
ARMS = ("chat_recall", *FLOORS)
SEEDS = ref.SEEDS            # 4, the production recall budget
WALK_STEPS = ref.WALK_STEPS  # 2
NOTES_MAX = ref.NOTES_MAX    # 12 concepts and links
CLAIMS_MAX = 6
MIN_RUNS = 3

THRESHOLDS = {"recall": 0.50, "integrity": 1.0, "relevance": 0.50, "mean_regions": 2.0,
              "multi_region": 4, "unrelated_max": 1, "violations": 0}

OFF_STATUSES = {"rejected", "retired", "archived"}


# -- fixture ----------------------------------------------------------------

def load_fixture(path: Path = FIXTURE) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def first_sentence(text: str) -> str:
    head, sep, _rest = text.partition("。")
    return head + sep


def source_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class FixtureLibrary:
    """Just what derive_source_check reads: a source, whether it is visible, the lineage."""

    def __init__(self, hashes: dict[str, str], withdrawn: set[str]) -> None:
        self.hashes, self.withdrawn = hashes, withdrawn

    def _find_source(self, source_id: str) -> Any:
        h = self.hashes.get(source_id)
        return None if h is None else SimpleNamespace(metadata={"content_hash": h})

    def _visible(self, source_id: str) -> bool:
        return source_id in self.hashes and source_id not in self.withdrawn

    def _lineage_index(self) -> dict[str, Any]:
        return {"superseded": ()}


def build_world(corpus: dict[str, Any], fixture: dict[str, Any]) -> dict[str, Any]:
    """Claims (MOCK, one per passage), source regions and kinds, and the fixture library."""
    extra = fixture.get("extra_sources") or {}
    hashes = {sid: source_hash("\n\n".join(s["paragraphs"])) for sid, s in corpus["by_source"].items()}
    hashes.update({sid: source_hash(sid) for sid in extra})
    region = {sid: s["region"] for sid, s in corpus["by_source"].items()} | {k: v["region"] for k, v in extra.items()}
    kind = {sid: "library" for sid in corpus["by_source"]} | {k: v.get("kind", "library") for k, v in extra.items()}
    spec = fixture["claims"]
    claims: dict[str, dict[str, Any]] = {}
    for p in corpus["passages"]:
        pid, sid = p["id"], p["id"].split("#")[0]
        rev = "" if pid in spec.get("no_rev", []) else ("stale" if pid in spec.get("stale_rev", []) else hashes[sid])
        status = "confirmed" if pid in spec.get("confirmed", []) or pid in (spec.get("disputed") or {}) else \
            "rejected" if pid in spec.get("rejected", []) else "candidate"
        evidence = [{"side": "support", "source_id": sid, "passage": pid, "quote": first_sentence(p["text"]),
                     "source_rev": rev}]
        if pid in (spec.get("refined_support") or {}):
            rsid = spec["refined_support"][pid]
            evidence.append({"side": "support", "source_id": rsid, "passage": None,
                             "quote": first_sentence(p["text"]), "source_rev": hashes[rsid]})
        dispute = (spec.get("disputed") or {}).get(pid)
        if dispute:
            evidence.append({"side": "counter", "source_id": dispute["counter_source"], "passage": None,
                             "quote": dispute["counter_quote"], "source_rev": hashes[dispute["counter_source"]]})
        claims[f"clm-{pid}"] = {"id": f"clm-{pid}", "text": first_sentence(p["text"]), "status": status,
                                "review": "disputed" if dispute else None, "evidence": evidence}
    library = FixtureLibrary(hashes, set(spec.get("withdrawn_sources") or []))
    return {"claims": claims, "region": region, "kind": kind, "library": library}


# -- status gate (pure) ------------------------------------------------------

def _check(world: dict[str, Any], source_id: str, source_rev: Optional[str]) -> dict[str, Any]:
    from sai.knowledge.claims import derive_source_check

    return derive_source_check(world["library"], source_id, source_rev).model_dump()


def evidence_row(world: dict[str, Any], ev: dict[str, Any]) -> dict[str, Any]:
    refined = world["kind"].get(ev["source_id"]) == "refined"
    return {"source_id": ev["source_id"], "passage": ev.get("passage"), "quote": ev["quote"],
            "origin": "refined" if refined else "library",
            # Sai's own refined document is never an independent source (rule 6).
            "independence_key": None if refined else ev["source_id"],
            "source_check": _check(world, ev["source_id"], ev.get("source_rev"))}


def gate_claim(claim: dict[str, Any], world: dict[str, Any]) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    """(note, None) or (None, reason). Rules 1-4 and 6 of the design."""
    if claim["status"] in OFF_STATUSES:
        return None, claim["status"]
    visible = [e for e in claim["evidence"] if world["library"]._visible(e["source_id"])]
    support = [evidence_row(world, e) for e in visible if e["side"] == "support"]
    counters = [evidence_row(world, e) for e in visible if e["side"] == "counter"]
    if not support:
        return None, "withdrawn_source"
    if not any(e["independence_key"] for e in support):
        return None, "sai_refined_only"
    if claim["status"] == "confirmed":
        stance = "disputed" if claim.get("review") == "disputed" else "owner_adopted"
    else:
        stance = "unconfirmed"
    regions = sorted({world["region"][e["source_id"]] for e in support + counters if e["independence_key"]})
    note = {"kind": "claim", "ref": claim["id"], "role": "evidence", "stance": stance, "status": claim["status"],
            "text": f"主張（{stance}）：{claim['text']}", "regions": regions, "evidence": support,
            "counters": counters}
    return note, None


def gate_concept(c: dict[str, Any], world: dict[str, Any]) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    if str(c.get("status") or "").upper() == "REJECTED":
        return None, "rejected"
    sid = (c.get("passage") or "").split("#")[0] or c.get("source")
    note = {"kind": "concept", "ref": c["id"], "role": "clue", "stance": "unconfirmed", "status": c.get("status"),
            "text": ref.concept_note(c)["text"], "regions": [c.get("region")], "evidence": [], "counters": []}
    if not c.get("passage") or world["kind"].get(sid) == "refined":
        return note, None  # no located passage, or Sai's own refined text (rule 6): a clue, never evidence
    if not world["library"]._visible(sid):
        return None, "withdrawn_source"
    # A concept row records no source revision, so its check can only be unknown.
    note["role"] = "evidence"
    note["evidence"] = [{"source_id": sid, "passage": c["passage"], "quote": c.get("quote") or "",
                         "origin": "library", "independence_key": sid,
                         "source_check": _check(world, sid, None)}]
    return note, None


def link_note(rel: dict[str, Any], graph: dict[str, Any]) -> dict[str, Any]:
    """A link is a clue: it shows where to look, the concepts it reaches carry the evidence (rule 5)."""
    base = ref.relation_note(rel, graph)
    return {"kind": "link", "ref": rel["id"], "role": "clue", "stance": None, "status": rel.get("status"),
            "text": base["text"], "regions": [r for r in base["regions"] if r], "evidence": [], "counters": []}


def gate_violations(notes: list[dict[str, Any]], world: dict[str, Any]) -> list[str]:
    """An independent check of rules 1-6 on what reached the notes."""
    out = []
    for n in notes:
        claim = world["claims"].get(n["ref"]) if n["kind"] == "claim" else None
        if n["kind"] == "link" and (n["role"] != "clue" or n["evidence"]):
            out.append(f"{n['ref']}: a link as evidence")
        if claim is not None:
            if claim["status"] in OFF_STATUSES:
                out.append(f"{n['ref']}: {claim['status']} claim in notes")
            if claim["status"] == "candidate" and n["stance"] != "unconfirmed":
                out.append(f"{n['ref']}: candidate shown as {n['stance']}")
            if claim["status"] == "confirmed" and n["stance"] not in ("owner_adopted", "disputed"):
                out.append(f"{n['ref']}: confirmed shown as {n['stance']}")
            if claim.get("review") == "disputed" and (n["stance"] != "disputed" or not n["counters"]):
                out.append(f"{n['ref']}: disputed without its counters")
        if any(k in n for k in ("true", "verified", "is_true")):
            out.append(f"{n['ref']}: a truth field")
        for e in n["evidence"] + n["counters"]:
            if not world["library"]._visible(e["source_id"]):
                out.append(f"{n['ref']}: evidence from a withdrawn source")
            if e["origin"] == "refined" and e["independence_key"]:
                out.append(f"{n['ref']}: refined document counted as independent")
    return out


# -- the two retrieval paths --------------------------------------------------

def unique_concepts(graph: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["id"]: c for c in graph["concepts"].values()}


def semantic_walk(scores: dict[str, float], graph: dict[str, Any], world: dict[str, Any],
                  floor: float) -> dict[str, Any]:
    """scores: cosine per concept id and per claim id (keys starting clm-)."""
    seeds = [(k, s) for k, s in sorted(scores.items(), key=lambda kv: -kv[1]) if s >= floor][:SEEDS]
    concepts = unique_concepts(graph)
    concept_seeds = [k for k, _s in seeds if k in concepts]
    walked = ref.walk_notes(concept_seeds, graph, steps=WALK_STEPS, cap=NOTES_MAX) if concept_seeds else []
    notes, excluded = [], []
    rel_by_id = {r["id"]: r for r in graph["relations"]}
    for w in walked:
        if w["kind"] == "relation":
            notes.append(link_note(rel_by_id[w["ref"]], graph))
            continue
        note, why = gate_concept(concepts[w["ref"]], world)
        notes.append(note) if note else excluded.append({"ref": w["ref"], "reason": why})
    passages = {e["passage"] for n in notes for e in n["evidence"]}
    claim_ids = [k for k, _s in seeds if k in world["claims"]]
    claim_ids += [cid for cid, c in world["claims"].items()
                  if cid not in claim_ids and any(e["passage"] in passages for e in c["evidence"] if e["passage"])]
    shown = 0
    for cid in claim_ids:
        if shown >= CLAIMS_MAX:
            break
        note, why = gate_claim(world["claims"][cid], world)
        if note:
            notes.append(note)
            shown += 1
        else:
            excluded.append({"ref": cid, "reason": why})
    return {"seeds": [{"ref": k, "cosine": round(s, 4)} for k, s in seeds], "notes": notes, "excluded": excluded}


def recall_store(graph: dict[str, Any]) -> tuple[Any, Any, dict[str, str]]:
    """The graph written into an in-memory candidate store, the way growth writes it."""
    from sai.cognition.candidates import KnowledgeCandidateStore
    from sai.cognition.capabilities import CognitivePlane
    from sai.cognition.growth import GrowthEventStore
    from sai.cognition.universe import UniverseRef

    store = KnowledgeCandidateStore(persist=False)
    owner = UniverseRef.for_workspace("workspace.sai384")
    plane = CognitivePlane(owner, candidates=store, growth=GrowthEventStore(persist=False), run_id="run_0000000384ab")
    prov = {"origin": "ASSISTANT_INFERENCE", "run_id": "run_0000000384ab"}
    back: dict[str, str] = {}   # store id -> graph id
    to_store: dict[str, str] = {}
    for c in unique_concepts(graph).values():
        made = plane.propose_concept(canonical_name=c["name"], description=c["description"] or None, provenance=prov)
        back[made.id] = c["id"]
        for key, row in graph["concepts"].items():
            if row["id"] == c["id"]:
                to_store[key] = made.id
    for r in graph["relations"]:
        s, t = to_store.get(str(r["source"])), to_store.get(str(r["target"]))
        if not s or not t:
            continue
        try:
            made = plane.propose_relation(source_ref=s, target_ref=t, relation_type=r["type"],
                                          notes=r["notes"] or None, provenance=prov)
        except Exception:  # noqa: BLE001 — a row the store refuses is simply not recallable
            continue
        back[made.id] = r["id"]
    return store, owner, back


def chat_recall(question: str, graph: dict[str, Any], world: dict[str, Any], store: Any, owner: Any,
                back: dict[str, str]) -> dict[str, Any]:
    from sai.runtime.candidate_recall import retrieve_candidates

    concepts = unique_concepts(graph)
    rel_by_id = {r["id"]: r for r in graph["relations"]}
    notes, excluded = [], []
    for item in retrieve_candidates(request_text=question, owner=owner, store=store):
        gid = back.get(item.id)
        if gid in rel_by_id:
            notes.append(link_note(rel_by_id[gid], graph))
        elif gid in concepts:
            note, why = gate_concept(concepts[gid], world)
            notes.append(note) if note else excluded.append({"ref": gid, "reason": why})
    return {"seeds": [], "notes": notes, "excluded": excluded}


# -- scoring (pure) ------------------------------------------------------------

def score_question(result: dict[str, Any], relevant: list[str], corpus: dict[str, Any]) -> dict[str, Any]:
    ev_notes = [n for n in result["notes"] if n["role"] == "evidence"]
    rel = set(relevant)

    def covered(kind: Optional[str]) -> set[str]:
        return {e["passage"] for n in ev_notes if kind in (None, n["kind"]) for e in n["evidence"] if e["passage"]}

    rows = [e for n in ev_notes for e in n["evidence"] if e["passage"]]
    regions = sorted({r for n in ev_notes for r in n["regions"] if r})
    return {
        "recall": round(len(covered(None) & rel) / len(rel), 3),
        "concept_recall": round(len(covered("concept") & rel) / len(rel), 3),
        "claim_recall": round(len(covered("claim") & rel) / len(rel), 3),
        "evidence": len(rows),
        "integrity": round(sum(1 for e in rows if ref.locate(e["quote"], corpus) == e["passage"]) / len(rows), 3)
        if rows else None,
        "relevance": round(sum(1 for e in rows if e["passage"] in rel) / len(rows), 3) if rows else None,
        "regions": regions,
        "notes": len(result["notes"]),
    }


def _mean(xs: list[Optional[float]]) -> Optional[float]:
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 3) if xs else None


def score_arm(arm_result: dict[str, Any], fixture: dict[str, Any], corpus: dict[str, Any],
              world: dict[str, Any]) -> dict[str, Any]:
    per_q = [score_question(r, fixture["relevant"][r["id"]], corpus) | {"id": r["id"]}
             for r in arm_result["questions"]]
    counts = [len(q["regions"]) for q in per_q]
    violations = [v for r in arm_result["questions"] + arm_result["unrelated"] for v in gate_violations(r["notes"], world)]
    return {
        "recall": _mean([q["recall"] for q in per_q]),
        "concept_recall": _mean([q["concept_recall"] for q in per_q]),
        "claim_recall": _mean([q["claim_recall"] for q in per_q]),
        "integrity": _mean([q["integrity"] for q in per_q]),
        "relevance": _mean([q["relevance"] for q in per_q]),
        "mean_regions": round(sum(counts) / len(counts), 2) if counts else 0.0,
        "multi_region": sum(1 for c in counts if c >= 2),
        "unrelated_with_notes": sum(1 for r in arm_result["unrelated"] if r["notes"]),
        "violations": len(violations),
        "violation_lines": violations,
        "per_question": per_q,
    }


def arm_verdict(runs: list[dict[str, Any]], baseline_recall: Optional[float]) -> dict[str, Any]:
    keys = ("recall", "concept_recall", "claim_recall", "integrity", "relevance", "mean_regions",
            "multi_region", "unrelated_with_notes", "violations")
    # None (no evidence in a run) counts as 0 for the median, like SAI-403's "無".
    median = {k: statistics.median([r[k] if r[k] is not None else 0 for r in runs]) for k in keys} if runs else {}
    rng = {k: (min(r[k] or 0 for r in runs), max(r[k] or 0 for r in runs)) for k in keys} if runs else {}
    t = THRESHOLDS
    checks = {} if len(runs) < MIN_RUNS else {
        "recall": median["recall"] >= t["recall"] and (baseline_recall is None or median["recall"] > baseline_recall),
        "integrity": median["integrity"] >= t["integrity"],
        "relevance": median["relevance"] >= t["relevance"],
        "regions": median["mean_regions"] >= t["mean_regions"] and median["multi_region"] >= t["multi_region"],
        "unrelated": median["unrelated_with_notes"] <= t["unrelated_max"],
        "gate": median["violations"] <= t["violations"],
    }
    return {"runs": len(runs), "median": median, "range": rng, "checks": checks,
            "pass": bool(checks) and all(checks.values()), "blocked": len(runs) < MIN_RUNS}


def decide(arms: dict[str, dict[str, Any]]) -> dict[str, Any]:
    passing = [a for a in FLOORS if arms.get(a, {}).get("pass")]
    if not passing:
        return {"go": False, "arm": None}
    best = min(passing, key=lambda a: (arms[a]["median"]["unrelated_with_notes"], -arms[a]["median"]["recall"]))
    return {"go": True, "arm": best}


# -- runs --------------------------------------------------------------------

def load_graph(name: str) -> dict[str, Any]:
    return json.loads((GRAPH_DIR / f"{name}.json").read_text(encoding="utf-8"))["graph"]


def claim_text(c: dict[str, Any]) -> str:
    return c["text"]


def run(graph_name: str, out: Path, corpus: dict[str, Any], fixture: dict[str, Any], embedder: Any) -> dict[str, Any]:
    graph = load_graph(graph_name)
    world = build_world(corpus, fixture)
    meter = ref.Meter()
    meter.phase = "embed"
    emb = ref.Embeddings(embedder, meter)
    concepts = unique_concepts(graph)
    keys = list(concepts) + list(world["claims"])
    texts = [ref.concept_text(c) for c in concepts.values()] + [claim_text(c) for c in world["claims"].values()]
    item_vecs = emb.vectors(texts)
    questions = [{"id": q["id"], "text": q["text"]} for q in corpus["questions"]]
    questions += [{"id": f"U{i}", "text": t} for i, t in enumerate(fixture["unrelated"], start=1)]
    q_vecs = emb.vectors([q["text"] for q in questions])
    cosines = {q["id"]: {k: round(ref.cosine(qv, v), 4) for k, v in zip(keys, item_vecs)}
               for q, qv in zip(questions, q_vecs)}
    store, owner, back = recall_store(graph)
    arms: dict[str, Any] = {}
    for arm in ARMS:
        rows = {"questions": [], "unrelated": []}
        for q in questions:
            got = chat_recall(q["text"], graph, world, store, owner, back) if arm == "chat_recall" \
                else semantic_walk(cosines[q["id"]], graph, world, FLOORS[arm])
            rows["unrelated" if q["id"].startswith("U") else "questions"].append({**q, **got})
        arms[arm] = rows
    result = {"graph": graph_name, "embedding_model": getattr(embedder, "embedding_model", None),
              "dim": getattr(embedder, "dim", None), "usage": meter.rows, "cosines": cosines, "arms": arms}
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{graph_name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


def score(out: Path, corpus: dict[str, Any], fixture: dict[str, Any]) -> dict[str, Any]:
    world = build_world(corpus, fixture)
    summary: dict[str, Any] = {}
    for label, graphs in (("primary", PRIMARY), ("secondary", SECONDARY)):
        results = [json.loads((out / f"{g}.json").read_text(encoding="utf-8"))
                   for g in graphs if (out / f"{g}.json").exists()]
        per_run = {arm: [score_arm(r["arms"][arm], fixture, corpus, world) | {"graph": r["graph"]} for r in results]
                   for arm in ARMS}
        base = arm_verdict(per_run["chat_recall"], None)
        arms = {"chat_recall": base} | {a: arm_verdict(per_run[a], base["median"].get("recall")) for a in FLOORS}
        summary[label] = {"runs": per_run, "arms": arms, "decision": decide(arms)}
    (out / "score.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return summary


def print_summary(summary: dict[str, Any]) -> None:
    for label, part in summary.items():
        print(f"# {label}")
        for arm, runs in part["runs"].items():
            for r in runs:
                print(f"  {arm:22} {r['graph']:13} recall {r['recall']} (concept {r['concept_recall']}, claim "
                      f"{r['claim_recall']}) integrity {r['integrity']} relevance {r['relevance']} regions "
                      f"{r['mean_regions']}/{r['multi_region']} unrelated {r['unrelated_with_notes']} "
                      f"violations {r['violations']}")
        for arm, a in part["arms"].items():
            print(f"  ## {arm}: runs {a['runs']} median {a['median']} checks {a['checks']} pass={a['pass']}")
        print(f"  decision {part['decision']}")


# -- main --------------------------------------------------------------------

def embedder_from_env(env_file: str) -> Any:
    from dotenv import dotenv_values

    key = dotenv_values(env_file).get("DASHSCOPE_API_KEY") or ""
    if not key:
        raise SystemExit("DASHSCOPE_API_KEY is not in the env file")
    os.environ["DASHSCOPE_API_KEY"] = key  # this process only
    os.environ["SAI_RETRIEVAL_PROVIDER"] = "qwen"  # the seed floors were measured on text-embedding-v4
    os.environ["SAI_ROOT"] = str(ref.scratch_root())  # router logs go here, never to data/
    from sai.models import embedding
    from sai.models.routing import ModelRouter

    embedder = embedding.from_router(ModelRouter())
    if embedder is None:
        raise SystemExit("no embedding provider: check config/models.yaml retrieval and the key")
    return embedder


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("probe", "run"):
        p = sub.add_parser(name)
        p.add_argument("--env-file", required=True)
        p.add_argument("--out", required=True)
        if name == "run":
            p.add_argument("--graph", choices=PRIMARY + SECONDARY, required=True)
    sub.add_parser("score").add_argument("--out", required=True)
    args = parser.parse_args(argv)
    corpus, fixture, out = ref.load_corpus(), load_fixture(), Path(args.out)
    if args.cmd == "score":
        print_summary(score(out, corpus, fixture))
        return 0
    from sai.models.embedding import EmbeddingError

    embedder = embedder_from_env(args.env_file)
    try:
        if args.cmd == "probe":
            got = embedder.embed(["測試"])
            row = {"model": embedder.embedding_model, "dim": len(got.vectors[0]), "tokens": got.tokens, "ok": True}
        else:
            r = run(args.graph, out, corpus, fixture, embedder)
            row = {"graph": args.graph, "ok": True, "usage": r["usage"]}
    except EmbeddingError as exc:
        # A used-up quota stops here: the Owner allows Qwen's free quota only.
        row = {"ok": False, "error": str(exc)}
    out.mkdir(parents=True, exist_ok=True)
    with (out / "calls.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"cmd": args.cmd, **row}, ensure_ascii=False) + "\n")
    print(json.dumps(row, ensure_ascii=False))
    return 0 if row["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

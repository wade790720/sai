"""LIB-IDEAL-003: coverage and omission of the long-document extraction, against a gold set.

  python scripts/eval_long_documents.py --mock                      # mock router, no network
  python scripts/eval_long_documents.py --spawn --env-file PATH \
      --models groq:openai/gpt-oss-120b,qwen:qwen-plus [--benchmark PATH --corpus PATH] [--out FILE.json]

Documents: tests/fixtures/long_documents/gold.yaml. D081-D084 are rendered by the LIB-IDEAL-001
benchmark (`scripts/library_benchmark.py` and its corpus.yaml; pass --benchmark/--corpus while that
branch is not on main); they are skipped when the benchmark is absent. L001 is a file in that folder.

--spawn reruns this script in a child process with SAI_ROOT set to a new temporary folder (a copy of
config/, an empty data/), SAI_REQUIRE_ISOLATED_ROOT=1 and every *_API_KEY removed, then only
GROQ_API_KEY and DASHSCOPE_API_KEY added from --env-file. Keys are never written to a file or printed.
Not --sandbox: the sandbox drops every key and blocks the network (ADR-069). No server, no port.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
FIXTURES = ROOT / "tests" / "fixtures" / "long_documents"
WS = "workspace.local-default"
KEY_NAMES = ("GROQ_API_KEY", "DASHSCOPE_API_KEY")
#: Tried in order when a Qwen model has no quota left (Owner, 2026-10-29). Same list as LIB-IDEAL-001.
QWEN_MODELS = ("qwen-plus", "qwen3.5-plus-2026-02-15", "qwen-plus-latest", "qwen3.8-max", "qwen-max", "qwen-turbo")
#: USD per 1M tokens (input, output), list prices as recorded by LIB-IDEAL-001 on 2026-10-29. Estimates.
PRICES = {
    ("groq", "openai/gpt-oss-120b"): (0.15, 0.60),
    ("groq", "openai/gpt-oss-20b"): (0.075, 0.30),
    ("qwen", "qwen-plus"): (0.40, 1.20),
    ("qwen", "qwen-plus-latest"): (0.40, 1.20),
    ("qwen", "qwen3.5-plus-2026-02-15"): (0.40, 2.40),
    ("qwen", "qwen3.8-max"): (2.00, 6.00),
}


# -- documents ------------------------------------------------------------------------------


def _load_module(path: Path) -> Any:
    spec = importlib.util.spec_from_file_location("library_benchmark_for_003", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def documents(gold: dict[str, Any], benchmark: Optional[Path], corpus: Optional[Path]) -> dict[str, tuple[str, bytes]]:
    """doc id -> (upload path, file bytes)."""
    out: dict[str, tuple[str, bytes]] = {}
    bench = by_id = None
    if benchmark and benchmark.is_file() and corpus and corpus.is_file():
        bench = _load_module(benchmark)
        data = yaml.safe_load(corpus.read_text(encoding="utf-8"))
        by_id = {d["id"]: d for d in data["docs"]}
    cache: dict[str, bytes] = {}
    for doc_id, spec in gold["documents"].items():
        if spec.get("source") == "file":
            path = FIXTURES / spec["file"]
            out[doc_id] = (f"long/{path.name}", path.read_bytes())
        elif bench is not None and doc_id in by_id:
            doc = by_id[doc_id]
            out[doc_id] = (f"long/{Path(doc['file']).name}", bench.render(doc, by_id, cache))
    return out


def ingest(root: Path, docs: dict[str, tuple[str, bytes]]) -> tuple[Any, dict[str, str]]:
    from sai.knowledge.ingestion.collection import CollectionService
    from sai.knowledge.library import Library

    library = Library(WS, root=root / "k", staging_root=root / "s")
    service = CollectionService(root=root / "c", staging_root=root / "s")
    service.library = library
    cid = service.create(WS, "long documents")["id"]
    for path, data in docs.values():
        service.add_file(cid, WS, path, lambda sink, data=data: (sink(data), len(data))[1])
    items = {i["original_path"]: i for i in service.inventory(cid, WS)["items"]}
    ids = {}
    for doc_id, (path, _data) in docs.items():
        item = items.get(path)
        if item and item.get("status") == "STAGED":
            ids[doc_id] = f"source.ingest.{item['run_id']}"
    return library, ids


# -- scoring --------------------------------------------------------------------------------


def _norm(text: str) -> str:
    from sai.cognition.grounding import normalize

    return normalize(text)


def _haystack(item: dict[str, Any]) -> str:
    parts = [item.get("text") or "", item.get("name") or "", item.get("definition") or "", *item.get("conditions", [])]
    parts += [c.get("quote") or "" for c in item.get("citations", [])]
    parts += [m.get("text") or "" for m in item.get("merged", []) if isinstance(m, dict)]  # merged wording counts
    return _norm(" ".join(parts))


def _hit(expect: list[list[str]], hay: str) -> bool:
    return all(any(_norm(alt) in hay for alt in group) for group in expect)


def score(spec: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    claims, concepts = result.get("claims") or [], result.get("concepts") or []
    claim_hay = [(c, _haystack(c)) for c in claims]
    concept_hay = [(c, _haystack(c)) for c in concepts] + claim_hay  # a concept may be named only inside a claim
    found: dict[str, Optional[dict[str, Any]]] = {}
    for g in spec.get("claims", []):
        found[g["id"]] = next((c for c, hay in claim_hay if _hit(g["expect"], hay)), None)
    concept_found = {g["id"]: any(_hit(g["expect"], hay) for _c, hay in concept_hay) for g in spec.get("concepts", [])}
    # A gold claim the model gave only as a concept definition: present for a reader, but without claim flags.
    only_in_concepts = [g["id"] for g in spec.get("claims", []) if found[g["id"]] is None
                        and any(_hit(g["expect"], _haystack(c)) for c in concepts)]
    flags_expected = flags_caught = 0
    missed_flags = []
    contra_expected = contra_caught = 0
    because_expected = because_caught = 0
    for g in spec.get("claims", []):
        item = found[g["id"]]
        for flag in g.get("flags", []):
            flags_expected += 1
            if item is not None and flag in item.get("flags", []):
                flags_caught += 1
            else:
                missed_flags.append(f"{g['id']}:{flag}")
        for other in g.get("contradicts", []):
            if g["id"] > other:
                continue  # each pair once
            contra_expected += 1
            o = found.get(other)
            if item is not None and o is not None and (o["id"] in item.get("contradicted_by", []) or o is item):
                contra_caught += 1
        for reason in g.get("because", []):
            because_expected += 1
            r = found.get(reason)
            if item is not None and r is not None and r["id"] in item.get("because", []):
                because_caught += 1
    cited = [c for c in claims + concepts if c.get("citations")]
    paged = [c for c in cited if isinstance(c["citations"][0].get("page"), int)]
    return {
        "claims_gold": len(found), "claims_covered": sum(1 for v in found.values() if v is not None),
        "claims_missed": [k for k, v in found.items() if v is None], "claims_only_in_concepts": only_in_concepts,
        "concepts_gold": len(concept_found), "concepts_covered": sum(concept_found.values()),
        "concepts_missed": [k for k, v in concept_found.items() if not v],
        "flags_expected": flags_expected, "flags_caught": flags_caught, "flags_missed": missed_flags,
        "contradictions_expected": contra_expected, "contradictions_caught": contra_caught,
        "because_expected": because_expected, "because_caught": because_caught,
        "extracted_claims": len(claims), "extracted_concepts": len(concepts),
        "supported": sum(1 for c in cited if c.get("label") == "SUPPORTED"), "cited": len(cited), "paged": len(paged),
        "flag_counts": {k: v for k, v in (result.get("counts") or {}).items()
                        if k in ("hedged", "conditional", "ambiguous", "contradicted", "framed")},
    }


def _tokens(calls: list[dict[str, Any]]) -> tuple[int, int, float]:
    tin = tout = 0
    ms = 0.0
    for call in calls:
        if call.get("cached"):
            continue
        usage = call.get("usage") or {}
        tin += int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
        tout += int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
        ms += float(call.get("latency_ms") or 0)
    return tin, tout, ms


# -- running --------------------------------------------------------------------------------


def _probe(router: Any, provider: str, model: str) -> Optional[str]:
    """None when this provider and model answer; else the error."""
    from sai.models.schema import ModelRequest

    try:
        response = router.generate_request(ModelRequest(prompt="Reply with OK.", max_tokens=8), task_type="library_understand",
                                           provider=provider, model=model, allow_fallback=False,
                                           only_providers=frozenset({provider}))
    except Exception as exc:  # noqa: BLE001
        return type(exc).__name__
    return None if getattr(response, "status", "") == "ok" else str(getattr(response, "error_code", None) or response.error)


def run(models: list[tuple[str, str]], mock: bool, benchmark: Optional[Path], corpus: Optional[Path],
        only: Optional[set[str]] = None, rounds: int = 1) -> dict[str, Any]:
    from sai.runtime import understand

    gold = yaml.safe_load((FIXTURES / "gold.yaml").read_text(encoding="utf-8"))
    docs = {k: v for k, v in documents(gold, benchmark, corpus).items() if not only or k in only}
    work = Path(tempfile.mkdtemp(prefix="lib003-"))
    library, ids = ingest(work, docs)
    if mock:
        from sai.models.routing import ModelRouter

        router, models = ModelRouter(config={"providers": {}}), [("mock", None)]
    else:
        from sai.models.routing import ModelRouter

        router = ModelRouter()
    results: dict[str, Any] = {"documents": {d: {"source_id": s, "segments": len(library.segments(s))} for d, s in ids.items()},
                               "skipped": [d for d in gold["documents"] if d not in ids], "runs": []}
    for provider, model in models:
        tried = []
        if provider == "qwen":
            for candidate in [model] + [m for m in QWEN_MODELS if m != model]:
                error = _probe(router, provider, candidate)
                tried.append({"model": candidate, "error": error})
                if error is None:
                    model = candidate
                    break
            else:
                results["runs"].append({"provider": provider, "model": None, "tried": tried})
                continue
        run_row: dict[str, Any] = {"provider": provider, "model": model, "tried": tried, "docs": {}}
        for doc_id, sid in ids.items():
            start = time.perf_counter()
            pin = {"provider": None if mock else provider, "model": None if mock else model}
            result = understand.extract(library, router, sid, force=True, **pin)
            spent = list(result.get("calls") or [])
            attempts = 1
            # A rate limit or timeout fails a part; wait out the route's cooldown and rerun. The rerun
            # reuses every stored answer and sends only the missing parts (the re-runnable pipeline).
            while (result.get("partial") or not result.get("consolidated")) and attempts < rounds:
                time.sleep(30 * attempts)
                result = understand.extract(library, router, sid, **pin)
                spent += [c for c in result.get("calls") or [] if not c.get("cached")]
                attempts += 1
            wall = time.perf_counter() - start
            tin, tout, ms = _tokens(spent)
            price = PRICES.get((provider, model or ""))
            row = {"ok": result.get("ok"), "partial": result.get("partial"), "consolidated": result.get("consolidated"),
                   "windows": (result.get("counts") or {}).get("windows"), "attempts": attempts,
                   "calls": sum(1 for c in spent if not c.get("cached")),
                   "answered": sum(1 for c in spent if not c.get("cached") and not c.get("error")),
                   "errors": [f"{c.get('error')}: {c.get('detail') or ''}"[:160] for c in spent if c.get("error")],
                   "truncated": sum(1 for c in spent if c.get("truncated")),
                   "input_tokens": tin, "output_tokens": tout, "model_ms": round(ms), "wall_s": round(wall, 1),
                   "cost_usd": round(tin / 1e6 * price[0] + tout / 1e6 * price[1], 5) if price else None,
                   **score(gold["documents"][doc_id], result)}
            row["claims"] = [{"id": c["id"], "text": c["text"], "label": c["label"], "flags": c["flags"],
                              "reason": c["citations"][0].get("reason"),
                              "page": c["citations"][0].get("page"), "segment": c["citations"][0].get("segment_id"),
                              "contradicted_by": c["contradicted_by"], "because": c["because"],
                              "merged": [m.get("text") for m in c.get("merged", []) if isinstance(m, dict)]}
                             for c in result.get("claims") or []]
            run_row["docs"][doc_id] = row
        results["runs"].append(run_row)
    shutil.rmtree(work, ignore_errors=True)
    return results


def totals(run_row: dict[str, Any]) -> dict[str, Any]:
    keys = ("claims_gold", "claims_covered", "concepts_gold", "concepts_covered", "flags_expected", "flags_caught",
            "contradictions_expected", "contradictions_caught", "because_expected", "because_caught",
            "extracted_claims", "supported", "cited", "calls", "input_tokens", "output_tokens", "model_ms")
    out = {k: sum(int(d.get(k) or 0) for d in run_row["docs"].values()) for k in keys}
    out["cost_usd"] = round(sum(float(d.get("cost_usd") or 0) for d in run_row["docs"].values()), 5)
    return out


def spawn(argv: list[str], env_file: Optional[Path], provider_timeout: Optional[float] = None) -> int:
    root = Path(tempfile.mkdtemp(prefix="sai-lib003-root-"))
    shutil.copytree(ROOT / "config", root / "config", dirs_exist_ok=True)
    if provider_timeout:
        # Only the temporary copy changes: the repository config keeps its timeouts.
        path = root / "config" / "models.yaml"
        cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
        for name in ("groq", "qwen"):
            if name in cfg.get("providers", {}):
                cfg["providers"][name]["timeout_seconds"] = provider_timeout
        path.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
    (root / "data").mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    env.update(SAI_ROOT=str(root), SAI_REQUIRE_ISOLATED_ROOT="1", PYTHONIOENCODING="utf-8")
    if env_file:
        from dotenv import dotenv_values

        values = dotenv_values(env_file)
        env.update({k: values[k] for k in KEY_NAMES if values.get(k)})
    child = [a for a in argv if a != "--spawn"]
    if "--env-file" in child:
        i = child.index("--env-file")
        del child[i:i + 2]
    try:
        return subprocess.call([sys.executable, "-u", str(Path(__file__).resolve()), *child], cwd=ROOT, env=env)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def main(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--spawn", action="store_true")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--models", default="groq:openai/gpt-oss-120b,qwen:qwen-plus")
    parser.add_argument("--benchmark", type=Path, default=ROOT / "scripts" / "library_benchmark.py")
    parser.add_argument("--corpus", type=Path, default=ROOT / "tests" / "fixtures" / "library_benchmark" / "corpus.yaml")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--only", default="", help="comma-separated document ids")
    parser.add_argument("--provider-timeout", type=float, help="seconds; only in the --spawn copy of config/")
    parser.add_argument("--rounds", type=int, default=1, help="runs per document; a rerun follows a failed part")
    args = parser.parse_args(argv)
    if args.spawn:
        return spawn(argv, args.env_file, args.provider_timeout)
    models = [tuple(m.split(":", 1)) for m in args.models.split(",") if ":" in m]
    only = {d for d in args.only.split(",") if d} or None
    result = run(models, args.mock, args.benchmark, args.corpus, only, max(args.rounds, 1))  # type: ignore[arg-type]
    for row in result["runs"]:
        if "docs" in row:
            row["totals"] = totals(row)
    text = json.dumps(result, ensure_ascii=False, indent=1)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Chat retrieval measuring stick: does the right source reach the chat prompt? No chat model.

    python scripts/library_retrieval_eval.py                       # lexical only, no service needed
    python scripts/run_local_retrieval.py                          # Sai's own server, in another terminal
    python scripts/library_retrieval_eval.py --settings lexical,hybrid
    python scripts/library_retrieval_eval.py --settings lexical,hybrid --env-file <dotenv with DASHSCOPE_API_KEY>
    python scripts/library_retrieval_eval.py --char-budget 4000    # SAI-444: another chat retrieval limit

It builds the LIB-IDEAL-001 test set (tests/fixtures/library_benchmark) into a scratch library with
the ingestion and activation functions the collection import calls, then asks each of the 40
questions through ContextAssembler, the chat path, with the chat limits (8 objects, 5 sources,
DEFAULT_CHAR_BUDGET characters unless --char-budget). For each question it records where the first
support document sits in the knowledge block of the prompt, whether it got there inside the
character limit, and whether its passage was cut. It writes <date>-<commit>-<settings>[-<options>].md and .json to --out.

`lexical` is KnowledgeRetriever alone. `hybrid` adds embedding and rerank on the engine that
config/models.yaml `retrieval` picks (with --env-file, the cloud engine). Only the synthetic test
set is sent. The chat query rewrite (ADR-071) is a model call, so it is not part of either setting.
"""

from __future__ import annotations

import argparse
import datetime as dt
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
sys.path.insert(0, str(ROOT))

from scripts.library_benchmark import STATE_FILE, equivalents, load, render  # noqa: E402

FLOORS = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7)
KS = (1, 5, 8)
#: Questions whose wording differs from the support document's wording in the same language.
#: The test set has no synonym kind; this is the closest it has (see the report's proposal).
SYNONYMS = {
    "Q03": "per kilogram ↔ every 1 kg",
    "Q05": "stop drinking coffee ↔ no coffee after",
    "Q08": "補水 ↔ 喝…的水",
    "Q13": "pile temperature ↔ core temperature",
    "Q15": "pricing experiments ↔ decoy pricing study",
}
GROUPS = {
    "zh_zh": "中文問中文",
    "cross_language": "跨語言（Q26–Q31）",
    "synonym": "同義詞",
    "multi_step": "多步關聯（synthesis）",
    "all": "全部（不含無答案題）",
}


def groups_for(corpus: dict[str, Any], questions: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Question id -> the report groups it counts in. An abstain question is in none."""
    by_id = {d["id"]: d for d in corpus["docs"]}
    lang_of = {i: (by_id[d["copy_of"]] if d.get("copy_of") else d)["lang"] for i, d in by_id.items()}
    return {q["id"]: _groups(q, lang_of) for q in questions}


def _groups(q: dict[str, Any], lang_of: dict[str, str]) -> list[str]:
    if q["kind"] == "abstain":
        return []
    out = ["all"]
    if q["lang"] == "zh" and any(lang_of[s["doc"]] == "zh" for s in q["support"]):
        out.append("zh_zh")
    if q["kind"] == "cross_language":
        out.append("cross_language")
    if q["id"] in SYNONYMS:
        out.append("synonym")
    if q["kind"] == "synthesis":
        out.append("multi_step")
    return out


def build_library(root: Path, corpus: dict[str, Any]) -> dict[str, str]:
    """Doc id -> source id, for the documents ingestion can read. The library lands under root."""
    from sai.knowledge.ingestion import IngestionError, IngestionRequest, run_ingestion
    from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
    from sai.knowledge.workspace_store import promote_bundle
    from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID as WS

    by_id = {d["id"]: d for d in corpus["docs"]}
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)
    staging, files, cache = root / "staging", root / "files", {}
    source_of = {}
    # Path order, as an upload of the folder would be: equal scores keep this order.
    for n, d in enumerate(sorted(corpus["docs"], key=lambda d: d["file"])):
        path = files / d["file"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(render(d, by_id, cache))
        run_id = f"bench-{n:04d}"
        try:
            run_ingestion(IngestionRequest(source_path=str(path), requested_destination_scope=scope,
                                           run_id=run_id, title=path.stem), staging_root=staging)
        except IngestionError:
            continue  # the two scans have no text layer; the import leaves them unreadable too
        promote_bundle(run_id, destination_scope=scope, staging_root=staging, workspace_root=root / "workspace")
        source_of[d["id"]] = f"source.ingest.{run_id}"
    return source_of


def _norm(text: str) -> str:
    return " ".join(text.split()).lower()


def measure(assembler, lexical, questions, *, eq, doc_of, char_budget, setting) -> list[dict[str, Any]]:
    """One row per question: what the chat path put in the prompt, and why a support document is missing."""
    from sai.runtime.hybrid_retriever import RELEVANCE_MIN
    from sai.runtime.schema import SaiRequest
    from sai.runtime.session import ConversationSession

    seen: dict[str, Any] = {}
    select = lexical.select

    def spy_select(ranked, **limits):
        seen["pool"], seen["items"] = list(ranked), select(ranked, **limits)
        return seen["items"]

    lexical.select = spy_select  # the instance attribute shadows the static method for every caller
    hybrid = assembler.hybrid_retriever
    if hybrid is not None:
        reranked = hybrid.reranked

        def spy_reranked(*a, **k):
            seen["scored"] = out = reranked(*a, **k)
            return out

        hybrid.reranked = spy_reranked
    rows = []
    try:
        for q in questions:
            seen.clear()
            start = time.perf_counter()
            a = assembler.assemble(SaiRequest(input=q["text"]), ConversationSession())
            seconds = round(time.perf_counter() - start, 2)
            mode = a.retrieval.get("mode", "lexical")
            if setting == "hybrid" and mode != "hybrid":
                raise SystemExit(f"{q['id']}: hybrid retrieval did not run: {a.retrieval}")
            items = seen.get("items", [])
            assert [i.to_ref() for i in items] == a.knowledge_used, f"{q['id']}: the prompt is not what retrieval chose"
            gold = set().union(*(eq[s["doc"]] for s in q.get("support") or []))

            def is_gold(source_id):
                return doc_of.get(source_id) in gold

            prompt = [doc_of.get(i.source_id) for i in items]
            rank = next((n for n, i in enumerate(items, 1) if is_gold(i.source_id)), None)
            pool = seen.get("pool", [])
            pool_rank = next((n for n, r in enumerate(pool, 1) if is_gold(r.candidate.source_id)), None)
            first = items[rank - 1] if rank else None
            quotes = [_norm(s["quote"]) for s in q.get("support") or []]
            excerpts = [_norm(i.excerpt) for i in items if is_gold(i.source_id)]
            row = {
                "id": q["id"], "kind": q["kind"], "lang": q["lang"], "setting": setting, "mode": mode,
                "support": sorted(s["doc"] for s in q.get("support") or []), "prompt": prompt,
                "rank": rank, "pool_rank": pool_rank, "in_prompt": rank is not None,
                "all_support": bool(q.get("support")) and all(any(d in eq[s["doc"]] for d in prompt) for s in q["support"]),
                "truncated": bool(first and first.excerpt.endswith("[truncated]")),
                "quote_in_prompt": any(qt in ex for qt in quotes for ex in excerpts),
                "chars_used": a.retrieval["chars_used"],
                "char_budget": char_budget, "seconds": seconds,
            }
            if q["kind"] != "abstain":
                row["cause"] = cause(row, pool, select, is_gold)
            if "scored" in seen and not isinstance(seen["scored"], str):
                scored = seen["scored"][0]
                row["scored"] = [[round(r.score, 3), doc_of.get(r.candidate.source_id)] for r in scored]
                below = [r for r in scored if r.score < RELEVANCE_MIN and is_gold(r.candidate.source_id)]
                if row.get("cause") == "not_found" and below:
                    row["cause"] = "below_floor"
                row["floors"] = {}
                for f in FLOORS:
                    kept = [doc_of.get(i.source_id) for i in select([r for r in scored if r.score >= f],
                                                                    char_budget=char_budget)]
                    row["floors"][str(f)] = {"hit": any(d in gold for d in kept), "kept": len(kept),
                                             "good": sum(1 for d in kept if d in gold), "all_support": bool(
                        q.get("support")) and all(any(d in eq[s["doc"]] for d in kept) for s in q["support"])}
            rows.append(row)
    finally:
        lexical.select = select
        if hybrid is not None:
            hybrid.reranked = reranked
    return rows


def cause(row, pool, select, is_gold) -> Optional[str]:
    """Why the first support document is not first in the prompt, or None when it is and its quote is there."""
    if row["rank"] == 1 and row["quote_in_prompt"]:
        return None
    if row["pool_rank"] is None:
        return "not_found"
    if row["rank"] is None:
        fits = any(is_gold(i.source_id) for i in select(pool, char_budget=10**9))
        return "cut_by_budget" if fits else "ranked_low"
    if not row["quote_in_prompt"] and row["truncated"]:
        return "cut_by_budget"
    return "ranked_low" if row["rank"] > 1 else "quote_elsewhere"


def summarize(rows: list[dict[str, Any]], groups: dict[str, list[str]]) -> dict[str, dict[str, Any]]:
    out = {}
    for g in GROUPS:
        some = [r for r in rows if g in groups[r["id"]]]
        n = len(some)
        out[g] = {"n": n, **{f"recall@{k}": sum(1 for r in some if r["rank"] and r["rank"] <= k) for k in KS},
                  "mrr": round(sum(1 / r["rank"] for r in some if r["rank"]) / max(n, 1), 3),
                  "all_support": sum(1 for r in some if r["all_support"]),
                  "quote": sum(1 for r in some if r["quote_in_prompt"]),
                  "ids": [r["id"] for r in some]}
    abstain = [r for r in rows if r["kind"] == "abstain"]
    out["abstain"] = {"n": len(abstain), "empty_prompt": sum(1 for r in abstain if not r["prompt"])}
    return out


def git_version() -> str:
    def git(*a):
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True).stdout.strip()

    return git("rev-parse", "--short=8", "HEAD") + (" (working tree has changes)" if git("status", "--porcelain") else "")


def floor_table(rows: list[dict[str, Any]]) -> list[str]:
    """Per reranker floor: what the prompt would hold. `RELEVANCE_MIN` is picked from this table."""
    from sai.runtime.hybrid_retriever import RELEVANCE_MIN

    asked = [r for r in rows if r["kind"] != "abstain"]
    abstain = [r for r in rows if r["kind"] == "abstain"]
    out = ["相關性門檻（`RELEVANCE_MIN` 用這張表選）：", "",
           "| 門檻 | 支持文件進提示 | 全部支持 | 段落來自支持文件 | 無答案題的提示是空的 |", "|---|---|---|---|---|"]
    for f in FLOORS:
        x = [r["floors"][str(f)] for r in asked]
        kept = sum(y["kept"] for y in x)
        mark = "（目前的 RELEVANCE_MIN）" if f == RELEVANCE_MIN else ""
        out.append(f"| {f}{mark} | {sum(y['hit'] for y in x)}/{len(asked)} | {sum(y['all_support'] for y in x)}/"
                   f"{len(asked)} | {sum(y['good'] for y in x) / max(kept, 1):.0%}（{kept} 段） | "
                   f"{sum(1 for r in abstain if not r['floors'][str(f)]['kept'])}/{len(abstain)} |")
    return out + [""]


def report(meta: dict[str, Any], results: dict[str, list[dict[str, Any]]], groups: dict[str, list[str]]) -> str:
    lines = [f"# 對話檢索量尺：{meta['date']}", "",
             f"- 版本：`{meta['version']}`", f"- 日期：{meta['date']}",
             f"- 圖書館：{meta['library']}（{meta['sources']} 份來源）",
             f"- 對話上限：{meta['limits']}",
             f"- 檢索引擎：{meta['engine']}", f"- 指令：`{meta['command']}`", "",
             "recall@k = 第一份支持文件在提示的知識區塊前 k 個段落內的題數。MRR = 1/排名的平均（沒進提示算 0）。"
             "全部支持 = 每一份支持文件都進了提示。引文 = 至少一段金標引文完整出現在提示裡（字數上限會影響它）。", ""]
    for setting, rows in results.items():
        s = summarize(rows, groups)
        lines += [f"## {setting}", "", "| 組別 | 題數 | recall@1 | recall@5 | recall@8 | MRR | 全部支持 | 引文 |",
                  "|---|---|---|---|---|---|---|---|"]
        for g, label in GROUPS.items():
            x = s[g]
            lines.append(f"| {label} | {x['n']} | {x['recall@1']} | {x['recall@5']} | {x['recall@8']} | "
                         f"{x['mrr']} | {x['all_support']} | {x['quote']} |")
        chars = sorted(r["chars_used"] for r in rows)
        lines += ["", f"無答案題的提示是空的：{s['abstain']['empty_prompt']}/{s['abstain']['n']}。"
                  f"提示字數平均 {sum(chars) / len(chars):.0f}、最多 {chars[-1]}。", ""]
        if rows and "floors" in rows[0]:
            lines += floor_table(rows)
    lines += ["## 每一題", "", "排名：第一份支持文件在提示的第幾個段落；— 表示沒進提示。"
              "原因：not_found 檢索沒找到、below_floor 重排分數低於門檻、ranked_low 找到但排太後面、"
              "cut_by_budget 被字數上限截掉、quote_elsewhere 排第一但金標引文不在那一段。", "",
              "| 題 | 類型 | 組別 | " + " | ".join(f"{s} 排名 | {s} 原因" for s in results) + " |",
              "|---|---|---|" + "---|---|" * len(results)]
    by_setting = {s: {r["id"]: r for r in rows} for s, rows in results.items()}
    for qid in by_setting[next(iter(results))]:
        r0 = by_setting[next(iter(results))][qid]
        cells = []
        for s in results:
            r = by_setting[s][qid]
            cells += [str(r["rank"] or "—"), r.get("cause") or ""]
        lines.append(f"| {qid} | {r0['kind']} | {', '.join(g for g in groups[qid] if g != 'all')} | "
                     + " | ".join(cells) + " |")
    asked = [qid for qid, r in by_setting[next(iter(results))].items() if r["kind"] != "abstain"]
    worst = sorted(asked, key=lambda qid: (sum(1 / by_setting[s][qid]["rank"] for s in results
                                               if by_setting[s][qid]["rank"]), qid))[:5]
    lines += ["", "## 命中率最差的五題", "", "依兩種設定 1/排名 的和由低到高。", ""]
    for qid in worst:
        detail = "；".join(f"{s}：排名 {by_setting[s][qid]['rank'] or '—'}，檢索池排名 "
                          f"{by_setting[s][qid]['pool_rank'] or '—'}，{by_setting[s][qid].get('cause') or 'ok'}"
                          for s in results)
        lines.append(f"- {qid}（{by_setting[next(iter(results))][qid]['kind']}）：{detail}")
    return "\n".join(lines) + "\n"


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--settings", default="lexical", help="comma list from lexical, hybrid")
    parser.add_argument("--root", default="", help="a SAI_ROOT made by library_benchmark.py --prepare, instead of "
                                                   "building the library here")
    parser.add_argument("--env-file", default="",
                        help="dotenv file with DASHSCOPE_API_KEY: hybrid uses the cloud engine (qwen)")
    parser.add_argument("--char-budget", type=int, default=0, help="chat retrieval characters (default: DEFAULT_CHAR_BUDGET)")
    parser.add_argument("--out", default=str(ROOT / "docs" / "reports" / "chat-retrieval-eval"),
                        help="folder for <date>-<commit>-<settings>[-<options>].md and .json")
    args = parser.parse_args(argv)
    settings = [s.strip() for s in args.settings.split(",") if s.strip()]
    if not settings or set(settings) - {"lexical", "hybrid"}:
        parser.error("--settings takes lexical and/or hybrid")

    # The router's call log and the vector index go to a scratch root, never data/.
    scratch = Path(tempfile.mkdtemp(prefix="chat-retrieval-eval-"))
    os.environ["SAI_ROOT"] = str(scratch)
    try:
        return run(args, settings, scratch, argv)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)  # an index file still open on Windows stays behind


def run(args, settings: list[str], scratch: Path, argv: Optional[list[str]]) -> int:
    from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
    from sai.runtime.context import ContextAssembler
    from sai.runtime.knowledge_retriever import (DEFAULT_CHAR_BUDGET, DEFAULT_MAX_OBJECTS, DEFAULT_MAX_SOURCES,
                                                 KnowledgeRetriever)
    from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID as WS

    corpus, questions = load()
    if args.root:
        state = json.loads((Path(args.root) / STATE_FILE).read_text(encoding="utf-8"))
        source_of, store_dir, library = state["source_of"], Path(args.root) / "data" / "knowledge" / "workspace", args.root
    else:
        source_of, store_dir, library = build_library(scratch / "library", corpus), scratch / "library" / "workspace", \
            "built here from tests/fixtures/library_benchmark"
    doc_of = {source: doc for doc, source in source_of.items()}
    budget = args.char_budget or DEFAULT_CHAR_BUDGET
    lexical = KnowledgeRetriever(WorkspaceKnowledgeStore(persist_dir=store_dir))
    eq = equivalents(corpus)
    groups = groups_for(corpus, questions)
    engine = "lexical only"
    results = {}
    for setting in settings:
        assembler = ContextAssembler(knowledge_retriever=lexical, workspace_id=WS)
        assembler.retrieval_budget = lambda _req: {"char_budget": budget}
        if setting == "hybrid":
            assembler.hybrid_retriever = make_hybrid(lexical, scratch, args.env_file)
            e = assembler.hybrid_retriever.embedder
            engine = f"{e.name} at {e.host}: {e.embedding_model} ({e.dim}) + {e.rerank_model}"
            print("index:", assembler.hybrid_retriever.build(WS), flush=True)
        results[setting] = measure(assembler, lexical, questions, eq=eq, doc_of=doc_of, char_budget=budget,
                                   setting=setting)
    meta = {"date": dt.date.today().isoformat(), "version": git_version(), "library": library,
            "sources": len(source_of), "engine": engine,
            "limits": f"{DEFAULT_MAX_OBJECTS} 個段落、{DEFAULT_MAX_SOURCES} 個來源、{budget} 字",
            "command": "python scripts/library_retrieval_eval.py " + " ".join(argv if argv is not None else sys.argv[1:])}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    # The settings and every non-default option are in the name, so one run never replaces another.
    stem = "-".join([meta["date"], meta["version"].split()[0], *settings] + [f"budget{budget}"] * bool(args.char_budget)
                    + ["cloud"] * bool(args.env_file) + ["root"] * bool(args.root))
    text = report(meta, results, groups)
    (out / f"{stem}.md").write_text(text, encoding="utf-8")
    (out / f"{stem}.json").write_text(json.dumps({"meta": meta, "groups": groups, "results": results},
                                                 ensure_ascii=False, indent=1), encoding="utf-8")
    print(text)
    print("wrote", out / f"{stem}.md")
    return 0


def make_hybrid(lexical, scratch: Path, env_file: str):
    from sai.models import embedding
    from sai.models.routing import ModelRouter
    from sai.runtime.hybrid_retriever import HybridRetriever

    if env_file:
        from dotenv import dotenv_values

        os.environ["DASHSCOPE_API_KEY"] = dotenv_values(env_file).get("DASHSCOPE_API_KEY") or ""
        os.environ["SAI_RETRIEVAL_PROVIDER"] = "qwen"
    config = yaml.safe_load((ROOT / "config" / "models.yaml").read_text(encoding="utf-8"))
    embedder = embedding.from_router(ModelRouter(config=config))
    if embedder is None:
        raise SystemExit("no embedding provider: check config/models.yaml retrieval, the server and the key")
    return HybridRetriever(lexical, embedder=embedder, index_root=scratch / "index",
                           permit=lambda tokens: None)  # synthetic data in a scratch root


if __name__ == "__main__":
    raise SystemExit(main())

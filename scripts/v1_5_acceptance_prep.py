"""V1-5-ACCEPTANCE-PREP-001: measure the five v1.5 criteria on an isolated copy.

Copies the Owner's data/ (read-only source) into a scratch SAI_ROOT, imports the
LIB-IDEAL-001 corpus on top, runs organize/growth via the existing benchmark
helpers, then writes:

  docs/reports/<date>-v1-5-acceptance-prep.md   (git)
  <evidence>/v1-5-acceptance-prep-<date>.json   (not git)

Never touches port 8787 or the live data/. Keys come only from --env-file
(DASHSCOPE_API_KEY); Groq is turned off. Qwen only.

  python scripts/v1_5_acceptance_prep.py --env-file .env.local
  python scripts/v1_5_acceptance_prep.py --env-file .env.local --keep
  python scripts/v1_5_acceptance_prep.py --env-file .env.local --skip-import
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sai.knowledge.concept_key import concept_key  # noqa: E402

from scripts.library_benchmark import (  # noqa: E402
    Bench,
    Runtime,
    cost,
    prepare_models,
    restore_config,
    spawn,
    unpriced,
    _tokens,
)

FIXTURES = ROOT / "tests" / "fixtures" / "library_benchmark"
EVIDENCE = Path(r"C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive")

# Five corpus topics with ≥3 docs (for essence). Five Owner source groups below.
CORPUS_ESSENCE = [
    {"id": "C-E01", "question": "這幾篇對老麵種餵養間隔有什麼共同的邏輯與分歧？",
     "docs": ["D001", "D002", "D003"], "from": "corpus"},
    {"id": "C-E02", "question": "這幾篇對可頌摺疊結構有什麼共同的邏輯與分歧？",
     "docs": ["D007", "D008", "D009"], "from": "corpus"},
    {"id": "C-E03", "question": "這幾篇對番茄株距有什麼共同的邏輯與分歧？",
     "docs": ["D013", "D014", "D015"], "from": "corpus"},
    {"id": "C-E04", "question": "這幾篇對訂價有什麼共同的邏輯？",
     "docs": ["D061", "D062", "D063"], "from": "corpus"},
    {"id": "C-E05", "question": "這幾篇對電子報經營有什麼共同的邏輯？",
     "docs": ["D067", "D068", "D069"], "from": "corpus"},
]

OWNER_ESSENCE = [
    {"id": "O-E01", "question": "這幾篇對自媒體經營與流量有什麼共同的邏輯？",
     "source_ids": [
         "source.ingest.col_00efa5074122eaea2aaa-0000",
         "source.ingest.col_22c99d5f9c216f33d1f3-0000",
         "source.ingest.col_a4543fb65945d7840aba-0004",
     ], "from": "owner"},
    {"id": "O-E02", "question": "這幾篇對創業存活與商業框架有什麼共同的邏輯？",
     "source_ids": [
         "source.ingest.col_00efa5074122eaea2aaa-0001",
         "source.ingest.col_a4543fb65945d7840aba-0002",
         "source.ingest.col_d80b20ceadbb6f1060e2-0000",
     ], "from": "owner"},
    {"id": "O-E03", "question": "這幾篇對為什麼／底層邏輯有什麼共同的邏輯？",
     "source_ids": [
         "source.ingest.col_a4543fb65945d7840aba-0000",
         "source.ingest.col_a4543fb65945d7840aba-0001",
         "source.ingest.col_a4543fb65945d7840aba-0003",
     ], "from": "owner"},
    {"id": "O-E04", "question": "這幾篇對一人公司與 AI 創業有什麼共同的邏輯？",
     "source_ids": [
         "source.ingest.ingest-20260917-183532-c86f27d9",
         "source.ingest.col_a4543fb65945d7840aba-0002",
         "source.ingest.col_00efa5074122eaea2aaa-0001",
     ], "from": "owner"},
    {"id": "O-E05", "question": "這幾篇對買房與理財有什麼共同的邏輯？",
     "source_ids": [
         "source.ingest.col_00efa5074122eaea2aaa-0002",
         "source.ingest.ingest-20261024-061226-90aec01b",
         "source.ingest.col_d80b20ceadbb6f1060e2-0000",
     ], "from": "owner"},
]

CITATION_QUESTIONS = [
    {"id": "CIT-01", "text": "怎麼定價？", "gold_docs": ["D061", "D062", "D063", "D064", "D065", "D066"],
     "note": "語料 marketing/pricing；現有資料由 Owner 判"},
    {"id": "CIT-02", "text": "Hook 怎麼寫？", "gold_docs": [],
     "note": "對現有自媒體／流量來源；Owner 判"},
    {"id": "CIT-03", "text": "一人公司怎麼開始？", "gold_docs": [],
     "note": "對現有創業／AI 創業來源；Owner 判"},
]


def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def current_shelves(rt: Runtime) -> dict[str, dict[str, Any]]:
    """Latest shelf per source_id, with owner rows sticky (same rule as Library)."""
    path = rt.root / "data" / "knowledge" / "workspace" / "workspace.local-default" / "library" / "shelves.jsonl"
    latest: dict[str, dict[str, Any]] = {}
    if not path.is_file():
        return latest
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        sid = row.get("source_id")
        if not sid:
            continue
        cur = latest.get(sid)
        if cur is None:
            latest[sid] = row
        elif row.get("by") == "owner":
            latest[sid] = row
        elif cur.get("by") != "owner":
            latest[sid] = row
    return latest


def measure_library_depth(rt: Runtime) -> dict[str, Any]:
    _, tree = rt.call("GET", "/v1/library")
    domains = tree.get("domains") or []
    topics = 0
    sources = 0
    deepest = 0
    lines: list[str] = []
    for d in domains:
        topics += len(d.get("topics") or [])
        lines.append(f"- {d.get('domain')}（{d.get('count') or 0}）")
        for t in d.get("topics") or []:
            sources += int(t.get("count") or 0)
            deepest = max(deepest, 3)
            lines.append(f"  - {t.get('topic')}（{t.get('count') or 0}）")
    if domains and not topics:
        deepest = 2
    elif not domains:
        deepest = 0
    one_page = (len(domains) + topics) <= 40
    return {
        "max_depth": deepest,
        "domains": len(domains),
        "topics": topics,
        "sources": sources,
        "one_page_heuristic": one_page,
        "one_page_rule": "domain+topic rows ≤ 40",
        "tree_text": "\n".join(lines),
        "raw_domains": [{"domain": d.get("domain"), "count": d.get("count"),
                         "topics": [{"topic": t.get("topic"), "count": t.get("count")}
                                    for t in d.get("topics") or []]} for d in domains],
    }


def measure_duplicate_concepts(rt: Runtime) -> dict[str, Any]:
    """Duplicate rate among live CONCEPT candidates by concept_key(title|aliases)."""
    cand_path = rt.root / "data" / "cognition" / "candidates.jsonl"
    latest: dict[str, dict[str, Any]] = {}
    if cand_path.is_file():
        for line in cand_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            cid = row.get("id")
            if cid:
                latest[cid] = row
    live = []
    for row in latest.values():
        if row.get("kind") != "CONCEPT":
            continue
        if row.get("status") == "REJECTED":
            continue
        if (row.get("metadata") or {}).get("merged_into"):
            continue
        live.append(row)

    key_to_ids: dict[str, set[str]] = defaultdict(set)
    id_meta: dict[str, dict[str, Any]] = {}
    for row in live:
        cid = row["id"]
        title = str(row.get("title") or "")
        aliases = list((row.get("payload") or {}).get("aliases") or [])
        keys = {concept_key(title), *(concept_key(a) for a in aliases)}
        keys.discard("")
        id_meta[cid] = {"title": title, "aliases": aliases, "keys": sorted(keys)}
        for k in keys:
            key_to_ids[k].add(cid)

    parent = {cid: cid for cid in id_meta}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for ids in key_to_ids.values():
        ids_list = list(ids)
        for other in ids_list[1:]:
            union(ids_list[0], other)

    clusters: dict[str, list[str]] = defaultdict(list)
    for cid in id_meta:
        clusters[find(cid)].append(cid)

    multi = {root: members for root, members in clusters.items() if len(members) > 1}
    extras = sum(len(m) - 1 for m in multi.values())
    total = len(live)
    rate = (extras / total) if total else 0.0
    pairs = []
    for members in multi.values():
        titles = [(cid, id_meta[cid]["title"]) for cid in sorted(members)]
        for i, (a, ta) in enumerate(titles):
            for b, tb in titles[i + 1:]:
                pairs.append({"a": a, "a_title": ta, "b": b, "b_title": tb,
                              "shared_keys": sorted(set(id_meta[a]["keys"]) & set(id_meta[b]["keys"]))})
    return {
        "total_concepts": total,
        "unique_clusters": len(clusters),
        "multi_clusters": len(multi),
        "extra_copies": extras,
        "duplicate_rate": round(rate, 4),
        "duplicate_rate_pct": round(rate * 100, 2),
        "formula": "(sum of cluster_size-1 for multi-member synonym clusters) / total CONCEPT candidates",
        "pairs": pairs,
    }


def citation_label_ratio(essence: dict[str, Any]) -> dict[str, Any]:
    logic = essence.get("logic") or []
    with_src = sum(1 for s in logic if s.get("source_ids"))
    labels: dict[str, int] = defaultdict(int)
    for e in essence.get("evidence") or []:
        labels[str(e.get("label") or e.get("status") or "?")] += 1
    for s in logic:
        for sup in s.get("support") or []:
            if isinstance(sup, dict) and sup.get("label"):
                labels[str(sup["label"])] += 1
    return {
        "logic_sentences": len(logic),
        "logic_with_source_ids": with_src,
        "logic_cited_ratio": (with_src / len(logic)) if logic else None,
        "stances": len(essence.get("stances") or []),
        "conflicts": len(essence.get("conflicts") or []),
        "evidence_labels": dict(labels),
        "ok": bool(essence.get("ok")),
        "error": essence.get("error"),
        "truncated": essence.get("truncated"),
    }


def run_essence(rt: Runtime, question: str, source_ids: list[str]) -> tuple[dict[str, Any], float, dict]:
    before = len(rt.usage_rows())
    start = time.perf_counter()
    status, body = rt.call("POST", "/v1/essence", {
        "source_ids": source_ids,
        "question": question,
        "language": "zh-TW",
    })
    seconds = round(time.perf_counter() - start, 1)
    tokens = _tokens(rt.usage_rows()[before:])
    return {"http_status": status, **body}, seconds, tokens


def resolve_corpus_sources(bench: Bench, doc_ids: list[str]) -> list[str]:
    return [bench.source_of[doc] for doc in doc_ids if doc in bench.source_of]


def measure_citations(rt: Runtime, bench: Optional[Bench]) -> list[dict[str, Any]]:
    rows = []
    for q in CITATION_QUESTIONS:
        rt.wait_ready("qwen")
        before = len(rt.usage_rows())
        start = time.perf_counter()
        status, resp = rt.call("POST", "/v1/chat", {
            "input": q["text"], "locale": "zh-TW", "provider": "qwen",
        })
        seconds = round(time.perf_counter() - start, 1)
        tokens = _tokens(rt.usage_rows()[before:])
        r = resp.get("response") or {}
        md = r.get("metadata") or {}
        cites = md.get("citations") or []
        cited_docs = []
        if bench:
            for c in cites:
                sid = c.get("source_id")
                doc = bench.doc_of.get(sid)
                if doc:
                    cited_docs.append(doc)
        gold = set(q.get("gold_docs") or [])
        hit = sorted(set(cited_docs) & gold) if gold else []
        rows.append({
            "id": q["id"], "text": q["text"], "note": q["note"],
            "http_status": status, "seconds": seconds,
            "answer": r.get("text") or "",
            "citations": cites,
            "cited_corpus_docs": cited_docs,
            "gold_docs": sorted(gold),
            "gold_hits": hit,
            "gold_hit_count": len(hit),
            "tokens": tokens, "cost_usd": cost(tokens),
            "provider": r.get("provider") or md.get("provider"),
            "model": r.get("model") or md.get("model"),
            "retrieval": (resp.get("run_summary") or {}).get("retrieval"),
        })
    return rows


def citations_only(rt: Runtime, corpus: dict[str, Any], questions: list[dict[str, Any]], *, hybrid: bool,
                   out: Path, meta: dict[str, Any]) -> int:
    """Criterion 4 alone. The corpus is imported and activated without a growth grant, so
    activation grows nothing and costs nothing; then Qwen answers the three questions."""
    bench = Bench(rt, corpus, questions, ["qwen"], log=log)
    bench._growth_grant = lambda folder: {"id": None, "provider": None, "chain": None}  # no grant: no growth
    for name in ("import", "activate"):
        bench.stage(name, getattr(bench, f"do_{name}"))
        if bench.stages[name]["error"]:
            raise SystemExit(f"{name}: {bench.stages[name]['error']}")
    index = None
    if hybrid:
        index = bench.stage("index", bench.do_index)
        if bench.stages["index"]["error"]:  # never report a "hybrid" run that is lexical
            raise SystemExit(f"index: {bench.stages['index']['error']}")
    rows = measure_citations(rt, bench)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({**meta, "hybrid": index, "citations": rows}, ensure_ascii=False, indent=2, default=str),
                   encoding="utf-8")
    for r in rows:
        titles = [str(c.get("title") or "")[:24] for c in r["citations"]]
        log(f"{r['id']} {r['text']} | {r['model']} | {(r.get('retrieval') or {}).get('mode')} | "
            f"{len(r['citations'])} citations {titles} | gold hits {r['gold_hits']}")
    log(f"evidence → {out}")
    return 0


def seed_root(scratch: Path, data_src: Path) -> None:
    scratch.mkdir(parents=True, exist_ok=True)
    if (scratch / "config").exists():
        shutil.rmtree(scratch / "config")
    shutil.copytree(ROOT / "config", scratch / "config")
    dest = scratch / "data"
    if dest.exists():
        shutil.rmtree(dest)
    log(f"copying data/ from {data_src} → {dest}")
    shutil.copytree(data_src, dest, ignore=shutil.ignore_patterns(
        ".env", ".env.local", "__pycache__", "*.pyc", "sandbox",
    ))


def write_report(path: Path, result: dict[str, Any]) -> None:
    lib = result["library_depth"]
    dup = result["duplicate_concepts"]
    shelf = result["shelf_stability"]
    ten = result["ten_essence"]
    cites = result["citations"]
    lines = [
        f"# V1-5-ACCEPTANCE-PREP-001（{result['date']}）",
        "",
        "這張票只把五個判準的數字跑出來；打分與改 ROADMAP 不在這張（Owner 打分，Fable 記進 V1-5-ACCEPTANCE-001）。",
        "",
        f"- 隔離 SAI_ROOT：`{result['scratch_root']}`（跑完{'保留' if result.get('kept') else '已刪'}）",
        f"- 起點：Owner `data/` 只讀副本（來源 `{result['data_src']}`）+ LIB-IDEAL-001 100 份語料",
        f"- 模型：只用 Qwen（`.env.local` 的 DASHSCOPE_API_KEY）；Groq 關閉",
        f"- 原始 JSON：`{result['evidence_json']}`（不進 git）",
        f"- 費用估計（有價目的模型合計）：USD {result['total_cost_usd']:.4f}；未定價模型：{', '.join(result['unpriced']) or '無'}",
        f"- 總秒數：{result['total_seconds']}",
        "",
        "## 五個判準",
        "",
        "### 1. 圖書館三層一頁",
        "",
        f"- **最深層數**：{lib['max_depth']}（產品形狀固定是領域 → 主題 → 來源，最多 3）",
        f"- **領域 / 主題 / 來源列**：{lib['domains']} / {lib['topics']} / {lib['sources']}",
        f"- **一頁啟發式**：{'是' if lib['one_page_heuristic'] else '否'}（規則：{lib['one_page_rule']}）",
        "- 截圖：見證據資料夾 `library-tree.txt`；瀏覽器截圖若有會放同資料夾。",
        "",
        "```",
        lib["tree_text"] or "(empty tree)",
        "```",
        "",
        "### 2. 重複概念 <5%",
        "",
        f"- **重複率**：{dup['duplicate_rate_pct']}%（{dup['extra_copies']} / {dup['total_concepts']}）",
        f"- **怎麼算**：{dup['formula']}",
        f"- 多成員同義群集：{dup['multi_clusters']}；唯一群集：{dup['unique_clusters']}",
        f"- 被算成重複的對：{len(dup['pairs'])}（完整列表在 JSON）",
        "",
    ]
    if dup["pairs"][:20]:
        lines.append("| A | B | 共用鍵 |")
        lines.append("|---|---|---|")
        for p in dup["pairs"][:20]:
            lines.append(f"| {p['a_title'][:40]} | {p['b_title'][:40]} | {', '.join(p['shared_keys'])[:40]} |")
        if len(dup["pairs"]) > 20:
            lines.append(f"| … | … | 另有 {len(dup['pairs']) - 20} 對 |")
        lines.append("")

    lines += [
        "### 3. 十題三篇（Owner 認可至少七題）",
        "",
        "語料五題 + 現有資料五題。每題三個來源，跑 `POST /v1/essence`。下面是回答摘要；完整原文在 JSON。",
        "",
    ]
    for row in ten:
        ratio = row.get("citation_ratio") or {}
        lines += [
            f"#### {row['id']}（{row['from']}）",
            "",
            f"- 問題：{row['question']}",
            f"- 來源：{', '.join(row.get('source_ids') or [])}",
            f"- 秒數 / 費用：{row['seconds']} s / USD {row['cost_usd']:.4f}",
            f"- ok={ratio.get('ok')}；邏輯句 {ratio.get('logic_with_source_ids')}/{ratio.get('logic_sentences')} 有出處；"
            f"立場 {ratio.get('stances')}；衝突 {ratio.get('conflicts')}；截斷={ratio.get('truncated')}",
            f"- 引文標籤：{ratio.get('evidence_labels') or '{}'}",
            "",
            "**摘要 / 邏輯**",
            "",
        ]
        if row.get("essence", {}).get("summary"):
            lines.append(row["essence"]["summary"])
            lines.append("")
        for sent in (row.get("essence") or {}).get("logic") or []:
            srcs = ", ".join(sent.get("source_ids") or [])
            lines.append(f"- {sent.get('text')} 〔{srcs}〕")
        lines.append("")
        lines.append("**立場**")
        lines.append("")
        for st in (row.get("essence") or {}).get("stances") or []:
            lines.append(f"- {st.get('source_id')}：{st.get('position')}")
        lines.append("")
        lines.append("> Owner 打分：_（留空）_")
        lines.append("")

    lines += [
        "### 4. 三題引對來源",
        "",
        "語料有金標的那題列出命中；現有資料兩題由 Owner 判。",
        "",
    ]
    for row in cites:
        lines += [
            f"#### {row['id']}: {row['text']}",
            "",
            f"- 註：{row['note']}",
            f"- 秒數 / 費用 / 模型：{row['seconds']} s / USD {row['cost_usd']:.4f} / {row.get('provider')}/{row.get('model')}",
            f"- 金標命中（語料）：{row['gold_hits'] or '（無金標或未命中）'}（{row['gold_hit_count']}/{len(row['gold_docs'])}）",
            f"- 引用數：{len(row.get('citations') or [])}",
            "",
            "```",
            (row.get("answer") or "")[:2000],
            "```",
            "",
            "> Owner 判引用是否對：_（留空）_",
            "",
        ]

    lines += [
        "### 5. 架位不被改回",
        "",
        f"- 整理前 Owner 架位：{shelf['owner_before_count']} 筆",
        f"- 整理後仍在原位：{shelf['still_in_place']} / {shelf['owner_before_count']}",
        f"- 被改動：{len(shelf['moved'])}",
        "- 怎麼算：整理前快照 `by=owner` 的 (source_id → domain, topic)；跑完 classify（reorganize + accept-all）後再讀 shelves.jsonl，owner 列的 domain/topic 必須相同。",
        "",
    ]
    if shelf["moved"]:
        lines.append("| source_id | before | after |")
        lines.append("|---|---|---|")
        for m in shelf["moved"]:
            lines.append(f"| `{m['source_id']}` | {m['before']} | {m['after']} |")
        lines.append("")

    lines += [
        "## 怎麼重跑",
        "",
        "```bash",
        "python scripts/v1_5_acceptance_prep.py --env-file .env.local --data-src <Owner checkout>/data --keep",
        "```",
        "",
        "- 必須在非 Owner 真資料的 SAI_ROOT 上跑（`SAI_REQUIRE_ISOLATED_ROOT=1`）。",
        "- `--skip-import`：已有語料匯入的 scratch 可接著量（進階）。",
        "- 不碰 8787；金鑰不進報告。",
        "",
        "## 這張票沒做的事",
        "",
        "- Owner 打分與 ROADMAP 改 shipped（V1-5-ACCEPTANCE-001 / Fable）",
        "- RESET-ZERO-001",
        "- 改產品程式碼（本腳本與報告除外）",
        "",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--data-src", default="", help="Owner data/ to copy (default: sibling Sai checkout data/)")
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--skip-import", action="store_true",
                        help="reuse an existing scratch that already has the corpus")
    parser.add_argument("--scratch", default="", help="reuse this scratch root (implies keep)")
    parser.add_argument("--docs", type=int, default=0, help="limit corpus docs (0=all 100); for a dry slice")
    parser.add_argument("--citations-only", action="store_true",
                        help="criterion 4 alone: import the corpus with no model, then ask the three citation questions")
    parser.add_argument("--no-owner-data", action="store_true",
                        help="with --citations-only: start from an empty library (the corpus only)")
    parser.add_argument("--hybrid", action="store_true",
                        help="with --citations-only: grant retrieval and build the index first; it sends every "
                             "library passage to the retrieval provider, so use it with the Owner's data only when "
                             "the Owner said so")
    parser.add_argument("--out", default="", help="with --citations-only: the JSON file to write")
    args = parser.parse_args(argv)

    data_src = Path(args.data_src) if args.data_src else Path(r"C:\Users\Wade_TPE\Documents\Sai\data")
    if not data_src.is_dir():
        raise SystemExit(f"data source missing: {data_src}")
    if (args.no_owner_data or args.hybrid or args.out) and not args.citations_only:
        parser.error("--no-owner-data, --hybrid and --out need --citations-only")

    day = date.today().isoformat()
    evidence_dir = EVIDENCE / f"v1-5-acceptance-prep-{day}"
    evidence_dir.mkdir(parents=True, exist_ok=True)

    if args.scratch:
        scratch = Path(args.scratch)
        keep = True
    else:
        scratch = Path(tempfile.mkdtemp(prefix="v15-accept-prep-"))
        keep = args.keep
        if not args.no_owner_data:
            seed_root(scratch, data_src)

    log_path = evidence_dir / "runtime.log"
    t0 = time.perf_counter()
    proc, base = spawn(scratch, Path(args.env_file), log_path)
    rt = Runtime(base, root=scratch)
    result: dict[str, Any] = {
        "date": day, "scratch_root": str(scratch), "data_src": str(data_src),
        "base": base, "kept": keep, "phases": {},
    }
    try:
        log(f"runtime up at {base}")
        prepare_models(rt, ["qwen"])

        shelves_before = current_shelves(rt)
        owner_before = {sid: {"domain": r.get("domain"), "topic": r.get("topic")}
                        for sid, r in shelves_before.items() if r.get("by") == "owner"}
        result["owner_shelves_before"] = owner_before
        (evidence_dir / "owner-shelves-before.json").write_text(
            json.dumps(owner_before, ensure_ascii=False, indent=2), encoding="utf-8")

        corpus = yaml.safe_load((FIXTURES / "corpus.yaml").read_text(encoding="utf-8"))
        questions = yaml.safe_load((FIXTURES / "questions.yaml").read_text(encoding="utf-8"))["questions"]
        if args.docs:
            corpus = {**corpus, "docs": corpus["docs"][: args.docs]}
        if args.citations_only:
            name = f"citations-{'hybrid' if args.hybrid else 'lexical'}-{'corpus' if args.no_owner_data else 'owner'}-{day}.json"
            commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                                    text=True).stdout.strip()
            return citations_only(rt, corpus, questions, hybrid=args.hybrid,
                                  out=Path(args.out) if args.out else evidence_dir / name,
                                  meta={"date": day, "commit": commit, "owner_data": not args.no_owner_data})

        bench = Bench(rt, corpus, questions, ["qwen"], log=log)
        if not args.skip_import:
            log("import + activate corpus")
            before = len(rt.usage_rows())
            start = time.perf_counter()
            bench.stage("import", bench.do_import)
            bench.stage("activate", bench.do_activate)
            result["phases"]["import_activate"] = {
                "seconds": round(time.perf_counter() - start, 1),
                "tokens": _tokens(rt.usage_rows()[before:]),
                "activate": bench.result.get("activate"),
                "triage": bench.result.get("triage"),
            }
        else:
            log("skip-import: classify still runs; corpus essence needs source maps from this run's import")

        log("classify / reorganize")
        before = len(rt.usage_rows())
        start = time.perf_counter()
        classify = bench.stage("classify", bench.do_classify)
        result["phases"]["classify"] = {
            "seconds": round(time.perf_counter() - start, 1),
            "tokens": _tokens(rt.usage_rows()[before:]),
            "summary": {
                "domain_accuracy": (classify or {}).get("domain_accuracy") if isinstance(classify, dict) else None,
                "shelved": (classify or {}).get("shelved") if isinstance(classify, dict) else None,
                "rounds": (classify or {}).get("rounds") if isinstance(classify, dict) else None,
            },
        }

        shelves_after = current_shelves(rt)
        moved = []
        still = 0
        for sid, before_pos in owner_before.items():
            after = shelves_after.get(sid) or {}
            after_pos = {"domain": after.get("domain"), "topic": after.get("topic")}
            if after.get("by") == "owner" and after_pos == before_pos:
                still += 1
            else:
                moved.append({"source_id": sid, "before": before_pos, "after": {
                    "domain": after.get("domain"), "topic": after.get("topic"), "by": after.get("by"),
                }})
        result["shelf_stability"] = {
            "owner_before_count": len(owner_before),
            "still_in_place": still,
            "moved": moved,
        }

        log("library depth")
        result["library_depth"] = measure_library_depth(rt)
        (evidence_dir / "library-tree.txt").write_text(
            result["library_depth"]["tree_text"] or "", encoding="utf-8")

        log("duplicate concepts")
        result["duplicate_concepts"] = measure_duplicate_concepts(rt)

        log("ten essence questions")
        ten_rows = []
        for spec in CORPUS_ESSENCE:
            sids = resolve_corpus_sources(bench, spec["docs"])
            if len(sids) < 2:
                ten_rows.append({**spec, "source_ids": sids, "seconds": 0, "cost_usd": 0,
                                 "essence": {"ok": False, "error": "sources_missing"},
                                 "citation_ratio": citation_label_ratio({}), "tokens": {}})
                continue
            rt.wait_ready("qwen")
            body, seconds, tokens = run_essence(rt, spec["question"], sids)
            ten_rows.append({
                **spec, "source_ids": sids, "seconds": seconds, "tokens": tokens,
                "cost_usd": cost(tokens), "essence": body,
                "citation_ratio": citation_label_ratio(body),
            })
        _, listing = rt.call("GET", "/v1/library/sources")
        known = {s["id"] for s in listing.get("sources") or []}
        for spec in OWNER_ESSENCE:
            sids = [s for s in spec["source_ids"] if s in known]
            if len(sids) < 2:
                ten_rows.append({**spec, "source_ids": sids, "seconds": 0, "cost_usd": 0,
                                 "essence": {"ok": False, "error": "sources_missing"},
                                 "citation_ratio": citation_label_ratio({}), "tokens": {}})
                continue
            rt.wait_ready("qwen")
            body, seconds, tokens = run_essence(rt, spec["question"], sids)
            ten_rows.append({
                **spec, "source_ids": sids, "seconds": seconds, "tokens": tokens,
                "cost_usd": cost(tokens), "essence": body,
                "citation_ratio": citation_label_ratio(body),
            })
        result["ten_essence"] = ten_rows

        log("three citation questions")
        result["citations"] = measure_citations(rt, bench if bench.source_of else None)

        all_tokens: dict[str, dict[str, int]] = {}
        for phase in result["phases"].values():
            for k, v in (phase.get("tokens") or {}).items():
                t = all_tokens.setdefault(k, {"calls": 0, "input": 0, "output": 0})
                t["calls"] += v["calls"]
                t["input"] += v["input"]
                t["output"] += v["output"]
        for row in ten_rows:
            for k, v in (row.get("tokens") or {}).items():
                t = all_tokens.setdefault(k, {"calls": 0, "input": 0, "output": 0})
                t["calls"] += v["calls"]
                t["input"] += v["input"]
                t["output"] += v["output"]
        for row in result["citations"]:
            for k, v in (row.get("tokens") or {}).items():
                t = all_tokens.setdefault(k, {"calls": 0, "input": 0, "output": 0})
                t["calls"] += v["calls"]
                t["input"] += v["input"]
                t["output"] += v["output"]
        result["tokens"] = all_tokens
        result["total_cost_usd"] = cost(all_tokens)
        result["unpriced"] = unpriced(all_tokens)
        result["total_seconds"] = round(time.perf_counter() - t0, 1)
        result["exhausted"] = rt.exhausted()
        result["bench_source_of"] = dict(bench.source_of)
        result["bench_activate"] = bench.result.get("activate")

        evidence_json = evidence_dir / f"v1-5-acceptance-prep-{day}.json"
        evidence_json.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        result["evidence_json"] = str(evidence_json)

        report_path = ROOT / "docs" / "reports" / f"{day}-v1-5-acceptance-prep.md"
        write_report(report_path, result)
        log(f"report → {report_path}")
        log(f"evidence → {evidence_json}")
        print(json.dumps({
            "library_depth": result["library_depth"]["max_depth"],
            "duplicate_rate_pct": result["duplicate_concepts"]["duplicate_rate_pct"],
            "shelf_still": f"{still}/{len(owner_before)}",
            "essence_ok": sum(1 for r in ten_rows if (r.get("citation_ratio") or {}).get("ok")),
            "cost_usd": result["total_cost_usd"],
            "seconds": result["total_seconds"],
            "report": str(report_path),
        }, ensure_ascii=False))
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=30)
        except Exception:
            proc.kill()
        restore_config(scratch)
        if not keep:
            shutil.rmtree(scratch, ignore_errors=True)
            log(f"removed scratch {scratch}")
        else:
            log(f"kept scratch {scratch}")


if __name__ == "__main__":
    raise SystemExit(main())

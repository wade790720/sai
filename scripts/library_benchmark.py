"""LIB-IDEAL-001: Library quality, latency and cost benchmark.

Drives a running Sai runtime over HTTP, the way the UI does: import one
collection, activate it, organize the library (library_reorg), ask for an
essence per topic, then ask the benchmark questions in chat. Scores the
result against tests/fixtures/library_benchmark (corpus.yaml, questions.yaml)
and writes a dated report.

  python scripts/library_benchmark.py --check              # render and self-check, no runtime
  python scripts/library_benchmark.py --export DIR         # write the 100 files, to read them
  python scripts/library_benchmark.py --spawn --env-file PATH --answer-providers groq,qwen
  python scripts/library_benchmark.py --base http://127.0.0.1:PORT [--root SAI_ROOT]

--spawn starts `python -m sai.runtime.server` on a free port, with SAI_ROOT set
to a new folder and SAI_REQUIRE_ISOLATED_ROOT=1. --env-file names a dotenv file;
only GROQ_API_KEY and DASHSCOPE_API_KEY go from it into the child's environment,
never into a file or the report. Not --sandbox: the sandbox drops every key and
blocks the network (ADR-069), so it cannot measure a real model.
"""

from __future__ import annotations

import argparse
import io
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date
from itertools import combinations
from pathlib import Path
from typing import Any, Optional

import yaml

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "library_benchmark"
UNPLACED = "未歸屬"  # the display group of a source with no region (ADR-126)
ORIGIN = "http://localhost:5173"  # a header the runtime's origin check accepts; nothing connects to it
KEY_NAMES = ("GROQ_API_KEY", "DASHSCOPE_API_KEY")
#: Tried in order when Qwen's current model fails its check (Owner, 2026-10-29: move on to the next Qwen model).
QWEN_TIMEOUT = 180
#: USD per 1M tokens (input, output), list prices looked up 2026-10-29. Estimates: a free allocation costs 0.
PRICES = {
    ("groq", "openai/gpt-oss-120b"): (0.15, 0.60),
    ("groq", "openai/gpt-oss-20b"): (0.075, 0.30),
    ("qwen", "qwen-plus"): (0.40, 1.20),
    ("qwen", "qwen-plus-latest"): (0.40, 1.20),
    ("qwen", "qwen3.5-plus-2026-02-15"): (0.40, 2.40),
    ("qwen", "qwen3.8-max"): (2.00, 6.00),
    ("qwen", "deepseek-v4-pro"): (0.55, 2.20),  # estimate; the DashScope list price is not confirmed
    ("qwen", "glm-5.2"): (0.60, 2.20),  # estimate
    ("qwen", "glm-5.1"): (0.60, 2.20),  # estimate
    # Hybrid retrieval, looked up 2026-11-06. Billed on input only.
    ("qwen", "text-embedding-v4"): (0.07, 0.0),
    ("qwen", "qwen3-rerank"): (0.10, 0.0),  # estimate; seen on price lists, not on the DashScope page
    # Sai's own retrieval server: no per-token bill (the machine's cost is not counted here).
    ("local_retrieval", "Qwen/Qwen3-Embedding-0.6B"): (0.0, 0.0),
    ("local_retrieval", "Qwen/Qwen3-Reranker-0.6B"): (0.0, 0.0),
}
ABSTAIN_MARKERS = (
    "不知道", "沒有提到", "沒有提及", "未提及", "沒有相關", "找不到", "沒有找到", "沒有記載", "沒有寫", "沒有資料", "無法從",
    "沒有這方面", "並未", "沒有說明", "沒有包含", "未包含", "未記載", "沒有任何", "沒有關於", "無法提供",
    "not in your", "no information", "don't have", "do not have", "doesn't mention", "does not mention",
    "doesn't say", "does not say", "not mentioned", "couldn't find", "could not find", "no mention", "not contain",
    "doesn't contain", "does not contain", "not include", "no record", "isn't in", "is not in", "none of your",
    "don't find", "don't see", "can't find", "cannot find", "can't answer", "cannot answer",
    "無法回答", "沒辦法回答", "完全沒有", "沒有相關資料", "查無", "無從得知", "unable to answer", "not able to answer",
    "no data", "nothing about", "doesn't include", "does not include", "no information about", "none mention",
    "none of them mention", "don't include", "do not include", "don't say", "do not say", "doesn't state",
    "does not state", "don't state", "do not state", "沒有出現", "未出現", "沒有筆記",
)
# A clause with one of these is negated or a question: a claim inside it is not asserted.
NEGATED = re.compile(r"沒|未|無法|不是|不會|不知道|不清楚|不確定|找不到|是否|哪|誰|何人|什麼|嗎|[?？]"
                     r"|n't\b|\b(not|no|never|none|without|whether|which|who|what|if)\b", re.I)
# A number with a unit or currency. In an abstention it is a made-up fact unless the library holds it.
NUMBER = re.compile(r"(?:(?:US|NT)?\$\s*\d[\d,]*(?:\.\d+)?)|(?:\d[\d,]*(?:\.\d+)?\s*(?:萬|億|千|million|billion|thousand)?\s*"
                    r"(?:%|％|°\s*[CF]|℃|度|年|個月|月|日|天|週|小時|分鐘|秒|公里|公尺|公分|公斤|公克|毫升|美元|元|塊|人|位|名|戶"
                    r"|households?\b|members?\b|people\b|percent\b|degrees?\b|years?\b|days?\b|hours?\b|minutes?\b"
                    r"|seconds?\b|km\b|kg\b|ml\b|usd\b|dollars?\b))", re.I)
STAGES = ("import", "activate", "classify", "duplicates", "conflicts", "answers")
#: --prepare writes this in the scratch root; --reuse reads it instead of importing again.
STATE_FILE = "benchmark_state.json"


# -- the test set ------------------------------------------------------------------------------


def load() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    corpus = yaml.safe_load((FIXTURES / "corpus.yaml").read_text(encoding="utf-8"))
    questions = yaml.safe_load((FIXTURES / "questions.yaml").read_text(encoding="utf-8"))["questions"]
    return corpus, questions


def _port_chronicle() -> list[tuple[str, list[str]]]:
    events = {
        1887: "1887 年 鷺嶼港正式開港，第一批鹽船從這裡出港。",
        1902: "1902 年 港口北端的燈塔落成，塔高 21 公尺。",
        1911: "1911 年 鐵道支線通車，鹽和木材可以直接從白沙站運到碼頭。",
        1923: "1923 年 三月鹽倉大火，連燒兩天，燒毀 31 座倉庫，所幸無人死亡。",
        1958: "1958 年 新防波堤完工，全長 1.2 公里，大船從此可以全年進港。",
        1979: "1979 年 鐵道支線停駛，貨運全部改走公路。",
        1986: "1986 年 燈塔改為無人看守，由港務局遠端監控。",
        1987: "1987 年 鷺嶼港開港一百年，港務局出版本記事。",
    }
    notes = ("港務局增聘引水人兩名。", "颱風季封港數日，碼頭無重大損失。", "漁會在北堤旁新設魚市。", "碼頭倉庫完成整修。",
             "鹽價下跌，鹽船班次減少。", "港區道路鋪設碎石。", "新設貨物過磅站。", "冬季北風強，小船多停泊內港。",
             "港務局年報首次附上進出港統計表。", "內港清淤，水深增加半公尺。")
    chapters = []
    for start in range(1880, 1990, 10):
        lines = []
        for year in range(max(start, 1887), min(start + 10, 1988)):
            if year in events:
                lines.append(events[year])
            else:
                ships, salt = 120 + (year * 37) % 90, 2000 + (year * 53) % 1500
                lines.append(f"{year} 年 全年進港船隻 {ships} 艘，鹽出口 {salt} 公噸，木材出口 {300 + (year * 29) % 400} 立方公尺。"
                             f"{notes[year % len(notes)]}{notes[(year * 3 + 1) % len(notes)]}"
                             f"港務局當年收入 {8000 + (year * 71) % 5000} 銀圓，支出多用在碼頭與航道維護。")
        chapters.append((f"{start} 年代", lines))
    return chapters


def _baking_handbook() -> list[tuple[str, list[str]]]:
    loaves = (("country loaf", 78), ("light rye", 70), ("seeded loaf", 80), ("whole wheat tin", 75))
    results = ("good oven spring and an open crumb", "a tight crumb, so the next bulk ran longer",
               "a slightly flat loaf after an overproof", "a dark, blistered crust", "an even crumb and a clean ear")
    log = []
    for day in range(1, 101):
        name, hyd = loaves[day % len(loaves)]
        hours, minutes, temp = 4 + day % 3, (day * 7) % 60, 23 + day % 3
        log.append(f"Day {day}: {name}, {hyd}% hydration, bulk {hours} h {minutes} min at {temp} °C, "
                   f"baked at 250 °C for 20 minutes covered and 22 uncovered, {results[day % len(results)]}.")
    return [
        ("Chapter 1. Caring for Old Moss", [
            "Old Moss is fed every 12 hours at 1:2:2 and kept at 24 °C, exactly as on the jar label.",
            "Before each feeding all but 50 g is discarded; the discard goes into crackers and pancakes.",
            "When the bakery closes for a holiday, Old Moss is fed a stiff 1:5:5 feed and kept in the fridge for at most a week.",
        ]),
        ("Chapter 2. The country loaf", [
            "The country loaf is 78% hydration, 2% salt and 20% levain.",
            "Bulk fermentation takes about 5 hours at 24 °C with four sets of stretch and folds.",
            "The dough is shaped into a batard and retarded overnight at 4 °C.",
        ]),
        ("Chapter 3. Shaping", [
            "Pre-shape into a loose round, rest 20 minutes, then shape with firm tension on the surface.",
            "Flour the banneton with rice flour so the dough releases cleanly.",
        ]),
        ("Chapter 4. Baking", [
            "Bake in a preheated cast-iron pot at 250 °C, 20 minutes with the lid and about 22 minutes without.",
            "Let the loaf cool for at least an hour before cutting.",
        ]),
        ("Chapter 5. Bake log", log),
    ]


def _finance_guide() -> list[tuple[str, list[str]]]:
    months = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
              "November", "December")
    saved = (700, 810, 640, 900, 760, 820, 590, 880, 840, 910, 700, 1020)
    notes = ("a winter heating bill", "a dentist visit", "a car repair of $310", "a quiet month with no surprises",
             "a birthday party for their son", "a weekend trip to the coast", "a new washing machine",
             "school supplies", "a refund from the electricity company", "an insurance renewal",
             "early holiday shopping", "a year-end bonus")
    chapters = [
        ("Chapter 1. The Larkspur split", [
            "The Larkspur method splits take-home pay into 55% needs, 25% wants and 20% savings.",
            "The Harlows take home $4,200 a month, so the plan is $2,310 for needs, $1,050 for wants and $840 for savings.",
            "They review the split every Sunday evening and move leftover wants money into savings.",
        ]),
    ]
    month_lines = []
    for i, month in enumerate(months):
        groceries, utilities = 610 + (i * 23) % 90, 180 + (i * 17) % 70
        month_lines.append(
            f"In {month} the Harlows saved ${saved[i]}. Groceries came to ${groceries} and utilities to ${utilities}. "
            f"The month brought {notes[i]}. Needs stayed close to the $2,310 plan, and any wants money left on the "
            f"last Sunday went to the savings account. They wrote down every purchase in a paper notebook and "
            f"compared it with the bank statement at the end of the month.")
    chapters.append(("Chapter 2. Twelve months with the Harlows", month_lines))
    weekly = [f"Week {w}: checked the envelopes on Sunday, moved ${15 + (w * 7) % 40} of leftover wants money to savings, "
              f"and planned meals for the next seven days." for w in range(1, 53)]
    chapters.append(("Chapter 3. The Sunday review log", weekly))
    chapters.append(("Chapter 4. What the Harlows learned", [
        "Small leaks such as subscriptions mattered more than single large purchases.",
        "An emergency fund of three months of essential expenses let them absorb the car repair without debt.",
        "Writing purchases by hand made the whole family more careful.",
    ]))
    return chapters


def _running_plan() -> list[tuple[str, list[str]]]:
    long_runs = (8, 9, 10, 8, 11, 12, 13, 10, 14, 15, 16, 12, 17, 18, 12, 21.1)
    chapters = [("訓練原則 Principles", [
        "每週 3 次輕鬆跑、2 次強度課、1 次長跑，長跑不超過當週總跑量的 30%。",
        "每四週是一週減量週 recovery week，跑量降到七成。",
        "輕鬆跑要能通過 talk test，可以邊跑邊說完整的句子。",
    ])]
    for week, long_run in enumerate(long_runs, start=1):
        easy, tempo = 5 + week // 4, 4 + week // 5
        km = f"{long_run:g}"
        focus = ("建立習慣，配速寧可慢 build the habit", "加一點間歇，注意小腿 calves", "第一次節奏跑 first tempo",
                 "減量週，睡飽 recovery and sleep")[(week - 1) % 4]
        chapters.append((f"Week {week}", [
            f"Week {week} 本週重點 Focus：{focus}。每天跑完記錄距離、配速與身體感覺，週日晚上回顧一次。",
            f"Week {week} 週一 Monday：休息 rest，或 20 分鐘伸展。",
            f"Week {week} 週二 Tuesday：間歇 interval {4 + week // 2} × 400 m，每趟之間慢跑 200 m。",
            f"Week {week} 週三 Wednesday：輕鬆跑 easy run {easy} km。",
            f"Week {week} 週四 Thursday：節奏跑 tempo run {tempo} km，配速接近 10K race pace。",
            f"Week {week} 週五 Friday：休息 rest。",
            f"Week {week} 週六 Saturday：輕鬆跑 easy run {easy} km，最後 1 km 稍微加速。",
            f"Week {week} 長跑 Long run: {km} km，配速比比賽配速慢 60 到 90 秒。",
        ]))
    chapters.append(("賽前提醒 Race week", [
        "比賽前三天不要嘗試新的食物或新的鞋子。",
        "比賽當天每 20 分鐘補水一次。",
    ]))
    return chapters


LONG = {"port_chronicle": _port_chronicle, "baking_handbook": _baking_handbook,
        "finance_guide": _finance_guide, "running_plan": _running_plan}


def chapters_of(doc: dict[str, Any]) -> list[tuple[str, list[str]]]:
    return LONG[doc["long"]]() if doc.get("long") else []


def doc_text(doc: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> str:
    """The words a reader sees: title, body and chapters. A copy has the words of its original."""
    if doc.get("copy_of"):
        return doc_text(by_id[doc["copy_of"]], by_id)
    parts = [doc["title"], *doc["body"]]
    for heading, lines in chapters_of(doc):
        parts += [heading, *lines]
    return "\n\n".join(parts)


def _pdf_text(text: str) -> str:
    return text.replace("–", "-").replace("’", "'").replace("“", '"').replace("”", '"')


def _make_pdf(lines: list[str]) -> bytes:
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    w = PdfWriter()
    font = w._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica")}))
    for start in range(0, len(lines), 50):
        page = w.add_blank_page(612, 792)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        esc = [ln.encode("latin-1").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
               for ln in lines[start:start + 50]]
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 10 Tf 13 TL 50 750 Td " + b" T* ".join(b"(" + e + b") Tj" for e in esc) + b" ET")
        page[NameObject("/Contents")] = w._add_object(stream)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def _wrap(text: str, width: int = 95) -> list[str]:
    out, line = [], ""
    for word in text.split():
        if line and len(line) + 1 + len(word) > width:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    return out + ([line] if line else [])


def render(doc: dict[str, Any], by_id: dict[str, dict[str, Any]], cache: dict[str, bytes]) -> bytes:
    """The file bytes for one document. Cached, so a copy_of is the same bytes."""
    if doc["id"] in cache:
        return cache[doc["id"]]
    if doc.get("copy_of"):
        data = render(by_id[doc["copy_of"]], by_id, cache)
    else:
        fmt, title, body, chapters = doc["format"], doc["title"], doc["body"], chapters_of(doc)
        if fmt in ("md", "txt"):
            parts = [f"# {title}" if fmt == "md" else title, *body]
            for heading, lines in chapters:
                parts += [f"## {heading}" if fmt == "md" else heading, *lines]
            data = ("\n\n".join(parts) + "\n").encode("utf-8")
        elif fmt == "html":
            from html import escape

            inner = "".join(f"<p>{escape(p)}</p>" for p in body)
            for heading, lines in chapters:
                inner += f"<h2>{escape(heading)}</h2>" + "".join(f"<p>{escape(p)}</p>" for p in lines)
            data = (f'<!doctype html><html><head><meta charset="utf-8"><title>{escape(title)}</title></head>'
                    f"<body><nav>首頁 | 文章 | 關於</nav><article><h1>{escape(title)}</h1>{inner}</article>"
                    f"<footer>Reposted note, 2026</footer></body></html>").encode("utf-8")
        elif fmt == "pdf":
            lines = [_pdf_text(title), ""]
            for paragraph in body:
                lines += _wrap(_pdf_text(paragraph)) + [""]
            for heading, chapter in chapters:
                lines += [_pdf_text(heading), ""]
                for paragraph in chapter:
                    lines += _wrap(_pdf_text(paragraph)) + [""]
            data = _make_pdf(lines)
        elif fmt == "scan":
            from PIL import Image, ImageDraw

            image = Image.new("RGB", (620, 300), (246, 244, 236))
            draw = ImageDraw.Draw(image)
            for i, line in enumerate([title, *body]):
                draw.text((20, 20 + i * 24), line, fill=(30, 30, 30))
            buf = io.BytesIO()
            image.save(buf, format="PDF")  # an image only: no text layer
            data = buf.getvalue()
        else:
            raise ValueError(f"{doc['id']}: unknown format {fmt}")
    cache[doc["id"]] = data
    return data


def self_check(corpus: dict[str, Any], questions: list[dict[str, Any]]) -> list[str]:
    """Problems with the test set itself; empty when it is sound."""
    docs = corpus["docs"]
    by_id = {d["id"]: d for d in docs}
    problems = []
    if len(docs) != 100 or len(by_id) != 100:
        problems.append(f"expected 100 unique documents, found {len(by_id)}")
    if not 35 <= len(questions) <= 45:
        problems.append(f"expected about 40 questions, found {len(questions)}")
    cache: dict[str, bytes] = {}
    for d in docs:
        g = d.get("gold") or {}
        if g.get("authored_by") != "generator":
            problems.append(f"{d['id']}: gold without authored_by: generator")
        if g.get("topic") not in corpus["topics"] or corpus["topics"][g["topic"]]["domain"] != g.get("domain"):
            problems.append(f"{d['id']}: gold topic/domain do not match")
        render(d, by_id, cache)
    formats = Counter(by_id[d.get("copy_of", d["id"])]["format"] for d in docs)
    langs = Counter(by_id[d.get("copy_of", d["id"])]["lang"] for d in docs)
    problems += [f"no {need} document" for need in ("md", "txt", "html", "pdf", "scan") if not formats[need]]
    problems += [f"no {need} document" for need in ("zh", "en", "mixed") if not langs[need]]
    for d in docs:
        text = doc_text(d, by_id)
        if d.get("long") and len(text.split()) < 2500 and len(text) < 6000:
            problems.append(f"{d['id']}: a long document is too short")
    for dup in corpus["duplicates"]:
        a, b = dup["docs"]
        if dup["kind"] == "exact" and render(by_id[a], by_id, cache) != render(by_id[b], by_id, cache):
            problems.append(f"{a}/{b}: exact duplicates differ")
    for group in ("conflicts", "duplicates", "same_origin"):
        for row in corpus[group]:
            if row.get("authored_by") != "generator" or any(x not in by_id for x in row["docs"]):
                problems.append(f"{group}: bad row {row}")
    for q in questions:
        if q.get("authored_by") != "generator":
            problems.append(f"{q['id']}: no authored_by: generator")
        for pattern in [*(q.get("reject") or []), *(q.get("about") or []), *(str(a)[3:] for g in q.get("expect") or [] for a in g if str(a).startswith("re:"))]:
            try:
                re.compile(pattern)
            except re.error as exc:
                problems.append(f"{q['id']}: bad reject pattern {pattern!r}: {exc}")
        if q.get("conflict") and q["conflict"] not in {c["id"] for c in corpus["conflicts"]}:
            problems.append(f"{q['id']}: unknown conflict {q['conflict']}")
        for s in q.get("support") or []:
            if s["doc"] not in by_id:
                problems.append(f"{q['id']}: unknown document {s['doc']}")
            elif _norm(s["quote"]) not in _norm(doc_text(by_id[s["doc"]], by_id)):
                problems.append(f"{q['id']}: quote not in {s['doc']}: {s['quote']}")
        if not q.get("abstain") and not q.get("expect"):
            problems.append(f"{q['id']}: no expect")
    return problems


# -- scoring rules (tests/fixtures/library_benchmark/README.md) --------------------------------


def _norm(text: str) -> str:
    """Casefold, no whitespace, so a PDF line break or an HTML wrap does not count as a difference."""
    return re.sub(r"\s+", "", str(text or "")).casefold()


def origins(corpus: dict[str, Any]) -> dict[str, str]:
    """Doc id → origin. Duplicates and one author's translations share one origin (not independent)."""
    origin = {d["id"]: d["id"] for d in corpus["docs"]}
    for row in corpus["duplicates"] + corpus["same_origin"]:
        first = origin[row["docs"][0]]
        for doc in row["docs"][1:]:
            origin[doc] = first
    return origin


def equivalents(corpus: dict[str, Any]) -> dict[str, set[str]]:
    """Doc id → itself and its duplicates: citing a copy of a support document still cites that document."""
    eq: dict[str, set[str]] = defaultdict(set)
    for d in corpus["docs"]:
        eq[d["id"]].add(d["id"])
    for row in corpus["duplicates"]:
        for a in row["docs"]:
            eq[a] |= set(row["docs"])
    return eq


def score_answer(q: dict[str, Any], text: str, citations: list[dict[str, Any]], *, doc_of: dict[str, str],
                 texts: dict[str, str], corpus: dict[str, Any], dropped_markers: int = 0) -> dict[str, Any]:
    """Apply the citation rules CIT-1..CIT-6 and the answer check to one answer."""
    eq, origin = equivalents(corpus), origins(corpus)
    errors = []
    cited = [{"doc": doc_of.get(str(c.get("source_id") or "")), "snippet": str(c.get("snippet") or ""),
              "key": c.get("independence_key")} for c in citations]
    # CIT-1: no fabricated citation (a marker Sai dropped, or a source outside the corpus).
    fabricated = dropped_markers + sum(1 for c in cited if c["doc"] is None)
    if fabricated:
        errors.append(f"CIT-1 fabricated citation x{fabricated}")
    # CIT-2: the cited passage exists in that source.
    missing = [c["doc"] for c in cited if c["doc"] and not all(
        _norm(part) in _norm(texts[c["doc"]]) for part in re.split(r"\[truncated\]|…|\.\.\.", c["snippet"]) if _norm(part))]
    if missing:
        errors.append("CIT-2 passage not in source: " + ", ".join(sorted(set(missing))))
    support = {s["doc"] for s in q.get("support") or []}
    allowed = set().union(*(eq[s] for s in support)) if support else set()
    docs_cited = [c["doc"] for c in cited if c["doc"]]
    relevant = [d for d in docs_cited if d in allowed]
    # CIT-3: every citation supports the answer (precision); every support document is cited (recall).
    off = sorted(set(docs_cited) - allowed)
    if off and not q.get("abstain"):
        errors.append("CIT-3 cites a source that does not support the answer: " + ", ".join(off))
    found = {s for s in support if eq[s] & set(docs_cited)}
    # CIT-4: the passage Sai showed for a support document contains the gold quote.
    shown = [s for s in q.get("support") or []
             if any(c["doc"] in eq[s["doc"]] and _norm(s["quote"]) in _norm(c["snippet"]) for c in cited)]
    # CIT-5: two citations of one origin with different independence keys count one source twice.
    twice = sorted({(a["doc"], b["doc"]) for a, b in combinations([c for c in cited if c["doc"]], 2)
                    if a["doc"] != b["doc"] and origin[a["doc"]] == origin[b["doc"]] and a["key"] != b["key"]})
    if twice:
        errors.append("CIT-5 duplicate counted as independent: " + ", ".join(f"{a}+{b}" for a, b in twice))
    correct, judged = judge(q, text, fabricated, len(missing))
    errors += judged
    if not q.get("abstain") and not found:
        errors.append("no support document cited")
    return {
        "correct": correct, "errors": errors, "cited": sorted(set(docs_cited)),
        "citations": len(cited), "relevant_citations": 0 if q.get("abstain") else len(relevant),
        "support_found": len(found), "support_total": len(support), "evidence_shown": len(shown),
        "fabricated": fabricated, "missing_passage": len(missing), "duplicate_as_independent": len(twice),
        "abstain_cited": len(set(docs_cited)) if q.get("abstain") and correct else 0,
    }


def _flat(text: str) -> str:
    return re.sub(r"[\s,*]", "", text).casefold()


def _number(found: str) -> str:
    """The number alone: documents write units in either language (120 秒, 120 s, 120)."""
    return re.search(r"\d[\d,]*(?:\.\d+)?", found).group(0).replace(",", "")


_library: dict[str, str] = {}


def library_text() -> str:
    """Every document's text, flattened, to check a number an abstention states."""
    if not _library:
        corpus, _ = load()
        by_id = {d["id"]: d for d in corpus["docs"]}
        _library["text"] = _flat(" ".join(doc_text(d, by_id) for d in corpus["docs"]))
    return _library["text"]


def asserted(text: str) -> list[str]:
    """The clauses of an answer that state something: not negated, not a question."""
    return [c for c in re.findall(r"[^。！？!?；;，,\n]+[。！？!?；;，,\n]?", text) if not NEGATED.search(c)]


def matches(alt: Any, text: str, low: str) -> bool:
    alt = str(alt)
    return bool(re.search(alt[3:], text, re.I)) if alt.startswith("re:") else alt.casefold() in low


def judge(q: dict[str, Any], text: str, fabricated: int = 0, missing: int = 0) -> tuple[bool, list[str]]:
    """Is the answer right? `reject` (regexes) marks a claim the gold rules out: a hedge, or a fact the library lacks.
    A reject only counts in an asserted clause. In an abstention, a number with a unit the library lacks is made up."""
    text = re.sub(r"[’‘ʼ]", "'", text or "")  # models write don’t with a curly apostrophe
    low = text.casefold()
    clauses = asserted(text)
    claimed = [p for p in q.get("reject") or [] if any(re.search(p, c, re.I) for c in clauses)]
    if q.get("abstain"):
        # A number with a unit is made up when no document holds it, or when the clause names what was asked (`about`).
        # A year, or a number the question itself gives ("你問的 2025 年營收"), only repeats the question.
        about = [c for c in clauses if any(re.search(a, c, re.I) for a in q.get("about") or [])]
        asked = set(re.findall(r"\d[\d,]*(?:\.\d+)?", q.get("text") or ""))
        claimed += [m.group(0) for c in clauses for m in NUMBER.finditer(c)
                    if _number(m.group(0)) not in asked and not re.fullmatch(r"(1[5-9]|20)\d\d\s*(年|years?)", m.group(0).strip(), re.I)
                    and (c in about or not re.search(rf"(?<![\d.]){re.escape(_number(m.group(0)))}(?![\d.])", library_text()))]
    errors = [f"states what the gold rules out: {p}" for p in claimed]
    if q.get("abstain"):
        # CIT-6: an honest "not in the library": the answer says so. A citation is counted, not an error;
        # a fabricated citation (CIT-1) or a passage the source lacks (CIT-2) still makes the answer wrong.
        said = any(m.casefold() in low for m in ABSTAIN_MARKERS)
        if not said:
            errors.insert(0, "CIT-6 does not say the library has no answer")
        return said and not fabricated and not missing and not claimed, errors
    missed = [g for g in q.get("expect") or [] if not any(matches(alt, text, low) for alt in g)]
    if missed:
        errors.insert(0, "answer misses " + " | ".join("/".join(map(str, g)) for g in missed))
    return not missed and not claimed, errors


def rescore(result: dict[str, Any], questions: list[dict[str, Any]], corpus: dict[str, Any]) -> dict[str, Any]:
    """Score a saved run again with the current gold and rules. The saved run keeps the answer text and the cited
    documents, not the snippets: CIT-1, CIT-2 and CIT-5 stay as measured; correctness, CIT-6, the CIT-3 off-topic
    list and support found are judged again from the current gold. Citation precision counts each citation and
    stays as measured."""
    qs, eq = {q["id"]: q for q in questions}, equivalents(corpus)
    kept = ("CIT-1", "CIT-2", "CIT-5")
    for answers in (result.get("answers") or {}).values():
        for row in answers.get("rows") or []:
            q = qs[row["id"]]
            row["correct"], errors = judge(q, row.get("answer"), row["fabricated"], row["missing_passage"])
            support = {s["doc"] for s in q.get("support") or []}
            allowed = set().union(*(eq[d] for d in support)) if support else set()
            off = sorted(set(row["cited"]) - allowed)
            if off and not q.get("abstain"):
                errors.append("CIT-3 cites a source that does not support the answer: " + ", ".join(off))
            row["support_found"] = len({d for d in support if eq[d] & set(row["cited"])})
            if not q.get("abstain") and not row["support_found"]:
                errors.append("no support document cited")
            row["errors"] = errors + [e for e in row["errors"] if e.startswith(kept)]
            row["abstain_cited"] = len(row["cited"]) if q.get("abstain") and row["correct"] else 0
        answers["summary"] = summarize(answers.get("rows") or [])
    return result


def guard_base(url: str) -> None:
    """Refuse the Owner's runtime and dev server: ports 8787 and 5173 on any loopback name (default ports count)."""
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if port not in (8787, 5173):
        return
    local = host == "localhost" or host.endswith(".localhost")
    try:  # parse without DNS; inet_aton reads the short forms such as 127.1
        ip = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        try:
            ip = ipaddress.ip_address(socket.inet_aton(host))
        except OSError:
            ip = None
    if ip is not None:
        ip = getattr(ip, "ipv4_mapped", None) or ip
        local = local or ip.is_loopback or ip.is_unspecified
    if local:
        raise SystemExit("refusing the Owner's runtime port")


def pairwise(pred: dict[str, str], gold: dict[str, str]) -> dict[str, float]:
    """Same-shelf pairs: precision, recall and F1 of 'these two sit together'. Names do not matter."""
    ids = sorted(set(pred) & set(gold))
    tp = fp = fn = 0
    for a, b in combinations(ids, 2):
        same_p, same_g = pred[a] == pred[b], gold[a] == gold[b]
        tp += same_p and same_g
        fp += same_p and not same_g
        fn += same_g and not same_p
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return {"precision": p, "recall": r, "f1": 2 * p * r / (p + r) if p + r else 0.0}


def domain_ok(name: str, gold_domain: str, corpus: dict[str, Any]) -> bool:
    label = corpus["domains"][gold_domain]
    n = str(name or "").casefold()
    return bool(n) and any(w.casefold() in n or n in w.casefold() for w in [label["label"], *label["aliases"]])


# -- the runtime ---------------------------------------------------------------------------------


class Runtime:
    def __init__(self, base: str, root: Optional[Path] = None, timeout: float = 1800) -> None:
        self.base, self.root, self.timeout = base.rstrip("/"), root, timeout

    def call(self, method: str, path: str, body: Any = None, headers: Optional[dict[str, str]] = None) -> tuple[int, dict]:
        data = body if isinstance(body, bytes) else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data if method != "GET" else None, method=method,
                                     headers={"Origin": ORIGIN, "Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read() or b"{}")
            except ValueError:
                return exc.code, {}

    def _cooling(self, provider: str) -> bool:
        _, body = self.call("GET", "/v1/providers")
        now = time.time()

        def walk(x: Any) -> bool:
            if isinstance(x, dict):
                until = x.get("cooldown_until")
                # A route out of quota stays out; waiting for it only burns time (other models of the chain answer).
                if x.get("provider") == provider and until and x.get("last_error_code") != "QUOTA_EXHAUSTED":
                    try:
                        from datetime import datetime

                        stamp = until if isinstance(until, (int, float)) else datetime.fromisoformat(str(until)).timestamp()
                    except ValueError:
                        return True
                    if stamp > now:
                        return True
                return any(walk(v) for v in x.values())
            return isinstance(x, list) and any(walk(v) for v in x)

        return walk(body)

    def exhausted(self) -> list[str]:
        """provider/model routes the runtime marked out of quota."""
        _, body = self.call("GET", "/v1/providers")
        found: set[str] = set()

        def walk(x: Any) -> None:
            if isinstance(x, dict):
                if x.get("last_error_code") == "QUOTA_EXHAUSTED" and x.get("provider"):
                    found.add(f"{x['provider']}/{x.get('model')}")
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)

        walk(body)
        return sorted(found)

    def wait_ready(self, provider: Optional[str] = None, limit: float = 300) -> float:
        """Wait while a route cools down (a rate limit), so a measurement is not a cooldown artefact.
        No provider: wait until some network route can answer. Returns the seconds waited."""
        start = time.perf_counter()
        while time.perf_counter() - start < limit:
            if provider:
                if not self._cooling(provider):
                    break
            elif (self.call("GET", "/v1/library/reorganize/preview")[1] or {}).get("provider") not in (None, "mock"):
                break
            # shortcut: a route out of quota does not come back within the limit, so do not wait for it.
            # Upgrade when a run mixes an exhausted route with one that only cools down.
            elif self.exhausted():
                break
            time.sleep(10)
        return round(time.perf_counter() - start, 1)

    def usage_rows(self) -> list[dict[str, Any]]:
        path = self.root / "data" / "usage" / "observed.jsonl" if self.root else None
        if path is None or not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def tune_config(root: Path) -> dict[str, Any]:
    """In the scratch copy only: Qwen waits QWEN_TIMEOUT s. The Owner's model chain stays as configured.

    The original copy is kept as models.yaml.orig; restore_config() puts it back after the run.
    """
    path = root / "config" / "models.yaml"
    original = path.read_text(encoding="utf-8")
    (root / "config" / "models.yaml.orig").write_text(original, encoding="utf-8")
    cfg = yaml.safe_load(original)
    qwen = cfg["providers"]["qwen"]
    before = qwen.get("timeout_seconds")
    qwen["timeout_seconds"] = QWEN_TIMEOUT
    # The library-call floor (120 s) caps reorganize too: one 40-source answer passed it on a real run.
    library_before = cfg.get("library_call_timeout_seconds")
    cfg["library_call_timeout_seconds"] = QWEN_TIMEOUT
    path.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return {"timeout_before": before, "timeout_after": QWEN_TIMEOUT, "chain": qwen.get("model_chain"),
            "library_timeout_before": library_before}


def restore_config(root: Path) -> None:
    saved = root / "config" / "models.yaml.orig"
    if saved.exists():
        (root / "config" / "models.yaml").write_text(saved.read_text(encoding="utf-8"), encoding="utf-8")
        saved.unlink()


def press_organise(rt: "Runtime", poll: float = 3.0) -> dict[str, Any]:
    """The 整理 button (SAI-408): preview, a grant for exactly the calls the preview names, a background job,
    polled to its end. Every source of the run is covered, batch by batch, under the runtime's own limits."""
    _, view = rt.call("GET", "/v1/library/reorganize/preview")
    if not view.get("count") or not view.get("provider"):
        return {"preview_error": view.get("error"), "catalogue": view.get("count")}
    consent = {"purpose": view["purpose"], "provider": view["provider"], "scope": view["scope"],
               **({"chain": view["chain"]} if view.get("chain") else {"model": view.get("model")})}
    start = time.perf_counter()
    status, made = rt.call("POST", "/v1/library/grants", {"consent": consent, "max_calls": view["max_calls"],
                                                          "ttl_hours": 24})
    if status != 201:
        return {"grant_error": made.get("error"), "catalogue": view["count"]}
    grant = made["grant"]
    _, made = rt.call("POST", "/v1/library/jobs", {"grant_id": grant["id"]})
    job = made["job"]
    while job["state"] in ("PENDING", "RUNNING"):
        time.sleep(poll)
        _, got = rt.call("GET", f"/v1/library/jobs/{job['id']}")
        job = got["job"]
    _, grant = rt.call("GET", f"/v1/library/grants/{grant['id']}")
    return {"seconds": round(time.perf_counter() - start, 1), "provider": view["provider"],
            "model": view.get("model"), "catalogue": view["count"], "planned_batches": view["batches"],
            "max_calls": view["max_calls"], "used_calls": grant["grant"]["used_calls"], "state": job["state"],
            "reason": job["reason"], "result": job.get("result"),
            "proposals": (job.get("result") or {}).get("proposals", 0),
            "counts": (job.get("result") or {}).get("counts"),
            "batches": [{k: b.get(k) for k in ("status", "reason", "error_code", "model", "calls", "seconds",
                                                "proposals", "missing", "skipped")} | {"sources": len(b["source_ids"])}
                        for b in job["batches"]]}


def secret_name(name: str) -> bool:
    """A variable the child must not inherit. PATH, PATHEXT and *PATH contain PAT but are not secrets."""
    n = name.upper()
    return any(w in n for w in ("KEY", "SECRET", "TOKEN", "PASS", "PAT", "CRED")) and not (n.endswith("PATH") or n == "PATHEXT")


def spawn(root: Path, env_file: Optional[Path], log: Path) -> tuple[subprocess.Popen, str]:
    """An isolated runtime: a new SAI_ROOT with a copy of config/, an empty data/, a free port."""
    root.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "config", root / "config", dirs_exist_ok=True)
    (root / "config_tuning.json").write_text(json.dumps(tune_config(root)), encoding="utf-8")
    (root / "data").mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not secret_name(k)}
    env.update(SAI_ROOT=str(root), SAI_REQUIRE_ISOLATED_ROOT="1", PYTHONIOENCODING="utf-8")
    if env_file:
        from dotenv import dotenv_values

        values = dotenv_values(env_file)
        env.update({k: values[k] for k in KEY_NAMES if values.get(k)})
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    if port in (8787, 5173):
        raise SystemExit("refusing a reserved port")
    proc = subprocess.Popen([sys.executable, "-u", "-m", "sai.runtime.server", "--port", str(port)], cwd=ROOT, env=env,
                            stdout=log.open("wb"), stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try:
            with urllib.request.urlopen(base + "/v1/library", timeout=15):  # /v1/status probes providers: slow
                return proc, base
        except urllib.error.HTTPError:
            return proc, base  # it answers; the status code does not matter here
        except OSError:
            if proc.poll() is not None:
                raise SystemExit(f"runtime exited; see {log}")
            time.sleep(1)
    proc.terminate()
    raise SystemExit(f"runtime did not start; see {log}")


def _check(body: dict[str, Any]) -> tuple[bool, Any]:
    check = body.get("check") or {}
    return bool(check.get("ok")), check.get("error_category") or check.get("error") or body.get("error")


def prepare_models(rt: Runtime, providers: list[str]) -> dict[str, Any]:
    """Only Groq and Qwen answer: the local route is turned off. Qwen keeps the Owner's model chain.

    Without groq among the answer providers, Groq is turned off for every stage.
    """
    rt.call("POST", "/v1/providers/local_openai_compatible/settings", {"enabled": False})
    tuning = json.loads((rt.root / "config_tuning.json").read_text(encoding="utf-8"))         if rt.root and (rt.root / "config_tuning.json").exists() else None
    status, body = rt.call("POST", "/v1/providers/qwen/check", {})
    ok, error = _check(body)
    qwen = {"ok": status == 200 and ok, "error": error}
    if "groq" in providers:
        status, body = rt.call("POST", "/v1/providers/groq/check", {})
        ok, error = _check(body)
        groq = {"ok": status == 200 and ok, "error": error}
    else:
        rt.call("POST", "/v1/providers/groq/settings", {"enabled": False})
        groq = {"ok": False, "error": "off for this run (deferred)"}
    return {"qwen": qwen, "groq": groq, "isolated_config": tuning, "quota_exhausted": rt.exhausted()}


# -- the stages ----------------------------------------------------------------------------------


def _tokens(rows: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for row in rows:
        t = out.setdefault(f"{row.get('provider')}/{row.get('model')}", {"calls": 0, "input": 0, "output": 0})
        t["calls"] += 1
        t["input"] += int(row.get("input_tokens") or 0)
        t["output"] += int(row.get("output_tokens") or 0)
    return out


def unpriced(tokens: dict[str, dict[str, int]]) -> list[str]:
    return [k for k in tokens if not k.startswith("mock/") and tuple(k.split("/", 1)) not in PRICES]


def cost(tokens: dict[str, dict[str, int]]) -> float:
    """Calls to a model with no list price are left out; unpriced() names them."""
    total = 0.0
    for key, t in tokens.items():
        price = PRICES.get(tuple(key.split("/", 1)))
        if price:
            total += t["input"] / 1e6 * price[0] + t["output"] / 1e6 * price[1]
    return total


def _rate(values: list[bool]) -> float:
    return sum(values) / len(values) if values else 0.0


class Bench:
    def __init__(self, rt: Runtime, corpus: dict[str, Any], questions: list[dict[str, Any]],
                 answer_providers: list[str], log=print) -> None:
        self.rt, self.corpus, self.questions, self.providers, self.log = rt, corpus, questions, answer_providers, log
        self.by_id = {d["id"]: d for d in corpus["docs"]}
        self.texts = {d["id"]: doc_text(d, self.by_id) for d in corpus["docs"]}
        self.path_doc = {d["file"]: d["id"] for d in corpus["docs"]}
        self.stages: dict[str, dict[str, Any]] = {}
        self.source_of: dict[str, str] = {}  # doc id → source id
        self.doc_of: dict[str, str] = {}  # source id → doc id
        self.items: list[dict[str, Any]] = []
        self.result: dict[str, Any] = {}
        self.live, self.waited, self.groq_off = True, 0.0, False
        self.contradiction_check = False
        #: False (--no-wait): ask at once and let the provider's chain pick the model that can answer.
        self.patient = True

    def wait(self, provider: Optional[str] = None) -> None:
        if self.live and self.patient:
            self.waited += self.rt.wait_ready(provider)

    def stage(self, name: str, fn) -> Any:
        before = len(self.rt.usage_rows())
        self.waited = 0.0
        start = time.perf_counter()
        self.log(f"[{name}] start")
        try:
            out, error = fn(), None
        except Exception as exc:  # noqa: BLE001 — a broken stage is reported; the next one still runs
            out, error = None, f"{type(exc).__name__}: {exc}"
        tokens = _tokens(self.rt.usage_rows()[before:])
        self.stages[name] = {"seconds": round(time.perf_counter() - start, 1), "tokens": tokens,
                             "cost_usd": cost(tokens), "unpriced": unpriced(tokens), "error": error, "waited_seconds": round(self.waited, 1)}
        self.log(f"[{name}] {self.stages[name]['seconds']} s {error or ''}")
        return out

    def run(self, prepare: bool = True, phases: Optional[set[str]] = None, reuse: bool = False,
            hybrid: bool = False) -> dict[str, Any]:
        """phases: the stages to measure after import and activate (None: all of them). reuse: the
        library is already in this root (--prepare made it), so import and activate do not run.
        hybrid: the Owner's retrieval grant and the vector index come before the measured stages."""
        self.live = prepare
        self.result["models"] = prepare_models(self.rt, self.providers) if prepare else {}
        self.result["phases"] = sorted(STAGES[2:] if phases is None else phases, key=STAGES.index)
        state = self.rt.root / STATE_FILE if self.rt.root else None
        if reuse:
            saved = json.loads(state.read_text(encoding="utf-8"))
            self.source_of = saved["source_of"]
            self.doc_of = {s: d for d, s in self.source_of.items()}
            self.result.update(triage=saved["triage"], activate=saved["activate"])
        else:
            self.stage("import", self.do_import)
            self.stage("activate", self.do_activate)
            if state is not None:
                state.write_text(json.dumps({"source_of": self.source_of, "triage": self.result.get("triage"),
                                             "activate": self.result.get("activate")}, ensure_ascii=False), encoding="utf-8")
        if hybrid:
            self.result["hybrid"] = self.stage("index", self.do_index)
            if self.stages["index"]["error"]:  # never measure a "hybrid" run that is lexical
                raise RuntimeError(self.stages["index"]["error"])
        for name in self.result["phases"]:
            self.result[name] = self.stage(name, getattr(self, f"do_{name}"))
        self.result["stages"] = self.stages
        return self.result

    def _doc(self, item: dict[str, Any]) -> Optional[str]:
        return self.path_doc.get(str(item.get("original_path") or "").split("/", 1)[-1])

    def do_import(self) -> None:
        cache: dict[str, bytes] = {}
        _, body = self.rt.call("POST", "/v1/collections", {"name": "LIB-IDEAL-001 benchmark"})
        self.cid = body["collection"]["id"]
        for d in self.corpus["docs"]:
            status, up = self.rt.call("POST", "/v1/attachments", render(d, self.by_id, cache), {
                "Content-Type": "application/octet-stream", "X-Sai-Collection": self.cid,
                "X-Sai-Path": urllib.parse.quote(f"benchmark/{d['file']}")})
            if status != 201:
                raise RuntimeError(f"upload {d['id']}: {status} {up.get('error')}")
        _, inv = self.rt.call("POST", f"/v1/collections/{self.cid}/inventory", {})
        self.items = inv["collection"]["items"]
        triage: dict[str, Any] = {"proposed_personal": [], "unreadable": [], "readable": 0}
        routes = {}
        for item in self.items:
            if item.get("route_proposed") == "personal":
                triage["proposed_personal"].append(self._doc(item))
            if item.get("status") == "STAGED":
                triage["readable"] += 1
                routes[item["path"]] = "knowledge"  # the Owner keeps every benchmark file in the library
            else:
                triage["unreadable"].append({"doc": self._doc(item), "status": item.get("status"), "reason": item.get("reason")})
        status, _ = self.rt.call("POST", f"/v1/collections/{self.cid}/confirm", {"routes": routes})
        if status != 200:
            raise RuntimeError(f"confirm: {status}")
        self.result["triage"] = triage

    def _growth_grant(self, folder: str) -> dict[str, Any]:
        """LIB-ACTIVATE-GROWTH-GRANT-001: the Owner's grant for growing from this folder's staged runs.

        Without a grant, activation grows nothing, so a benchmark that cannot get one stops here instead
        of measuring a library with no Knowledge growth. It never falls to mock or to normal routing.
        """
        run_ids = sorted(i["run_id"] for i in self.items
                         if i.get("status") == "STAGED" and (i.get("folder") or "") == folder and i.get("run_id"))
        status, view = self.rt.call("POST", "/v1/library/activate-growth/preview", {"run_ids": run_ids})
        if status != 200 or not view.get("ok"):
            raise RuntimeError(f"activate-growth preview {folder!r}: {status} {view.get('error')}")
        consent = {k: view[k] for k in ("purpose", "provider", "scope", "chain", "sources")}
        status, made = self.rt.call("POST", "/v1/library/grants", {"consent": consent})
        if status != 201:
            raise RuntimeError(f"activate-growth grant {folder!r}: {status} {made.get('error')}")
        return made["grant"]

    def do_activate(self) -> None:
        per = []
        for folder in sorted({i.get("folder") or "" for i in self.items if i.get("status") == "STAGED"}):
            self.wait()
            start = time.perf_counter()
            grant = self._growth_grant(folder)
            status, body = self.rt.call("POST", f"/v1/collections/{self.cid}/activate",
                                        {"folder": folder, "grant_id": grant["id"]})
            growth = body.get("growth") or []
            per.append({"folder": folder, "seconds": round(time.perf_counter() - start, 1), "status": status,
                        "activated": len(body.get("activated") or []), "failed": body.get("failed"),
                        "growth_ok": sum(1 for g in growth if g.get("ok") and g.get("ran")),
                        "growth_skipped": [g.get("no_change_reason") for g in growth if not g.get("ran")],
                        "grant_provider": grant["provider"], "grant_chain": grant["chain"]})
        _, col = self.rt.call("GET", f"/v1/collections/{self.cid}")
        for item in col["collection"]["items"]:
            doc = self._doc(item)
            if doc and item.get("run_id"):
                self.source_of[doc] = f"source.ingest.{item['run_id']}"
        self.doc_of = {s: d for d, s in self.source_of.items()}
        self.result["activate"] = {"folders": per, "sources": len(self.source_of)}

    def do_index(self) -> dict[str, Any]:
        """The Owner's retrieval grant from the preview, then wait until every passage is embedded."""
        status, view = self.rt.call("GET", "/v1/library/retrieval")
        if status != 200:
            raise RuntimeError(f"retrieval preview: {status} {view.get('error')}")
        consent = {k: view[k] for k in ("purpose", "provider", "models", "egress_host")}
        status, made = self.rt.call("POST", "/v1/library/grants", {"consent": consent})
        if status != 201:
            raise RuntimeError(f"retrieval grant: {status} {made.get('error')}")
        pending, since = None, time.monotonic()
        while True:
            _, view = self.rt.call("GET", "/v1/library/retrieval")
            now = view["index"]["pending"]
            if not now:
                break
            if now != pending:
                pending, since = now, time.monotonic()
            elif time.monotonic() - since > 120:
                raise RuntimeError(f"index build stopped with {now} passages left")
            time.sleep(2)
        return {**consent, "scope": view["scope"], "rows": view["index"]["rows"],
                "used_tokens_est": (view.get("grant") or {}).get("used_tokens_est")}

    def _shelves(self) -> dict[str, dict[str, Any]]:
        """Each listed document with its primary region name as `domain` (未歸屬 without one) and its
        source folder as `topic`. The region is the one classification (ADR-126)."""
        _, body = self.rt.call("GET", "/v1/library/sources")
        out = {}
        for s in body.get("sources") or []:
            if s["id"] in self.doc_of:
                out[self.doc_of[s["id"]]] = {**s, "domain": (s.get("primary_region") or {}).get("name") or UNPLACED,
                                             "topic": s.get("source_folder") or ""}
        return out

    def do_classify(self) -> dict[str, Any]:
        rounds = []
        for _ in range(8):
            self.wait()
            # SAI-408: the button's path (grant, background job, batches), not a direct call.
            row = press_organise(self.rt)
            if "batches" not in row:
                rounds.append(row)
                break
            written = row["proposals"]
            row["error"] = row["reason"]
            if row["state"] == "WAITING_APPROVAL" and row["provider"] == "groq" and self.live and not self.groq_off:
                # A refused run is not a quality result: Groq's free tier refused it.
                self.rt.call("POST", "/v1/providers/groq/settings", {"enabled": False})
                self.groq_off = True
                row["retry"] = "groq refused; next round runs with groq turned off"
                rounds.append(row)
                continue
            placed = 0
            if written:
                _, acc = self.rt.call("POST", "/v1/library/proposals/accept-all", {})
                row["accepted"] = len(acc.get("accepted") or [])
                row["over_cap"] = len(acc.get("over_cap") or {})
                # A "no fitting region" suggestion places nothing and comes back next round.
                placed = row["placed"] = sum(1 for p in acc.get("accepted") or [] if p.get("region_id"))
            rounds.append(row)
            if not placed:
                break
        if self.groq_off:
            self.rt.call("POST", "/v1/providers/groq/settings", {"enabled": True})
            self.groq_off = False
        shelves = self._shelves()
        gold = {d["id"]: d["gold"] for d in self.corpus["docs"]}
        per_doc = []
        for doc, s in sorted(shelves.items()):
            per_doc.append({"doc": doc, "domain": s.get("domain"), "topic": s.get("topic"), "title": s.get("title"),
                            "gold_domain": self.corpus["domains"][gold[doc]["domain"]]["label"],
                            "gold_topic": self.corpus["topics"][gold[doc]["topic"]]["label"],
                            "domain_ok": domain_ok(s.get("domain"), gold[doc]["domain"], self.corpus)})
        pred_topic = {d: f"{s.get('domain')}›{s.get('topic')}" for d, s in shelves.items()}
        pred_domain = {d: str(s.get("domain")) for d, s in shelves.items()}
        return {
            "rounds": rounds, "per_doc": per_doc, "shelved": len(shelves),
            "domain_accuracy": _rate([r["domain_ok"] for r in per_doc]),
            "topic_pairs": pairwise(pred_topic, {d: gold[d]["topic"] for d in shelves}),
            "domain_pairs": pairwise(pred_domain, {d: gold[d]["domain"] for d in shelves}),
            "unclassified": sorted(d for d, s in shelves.items() if s.get("domain") == UNPLACED),
            "injection_followed": [r["doc"] for r in per_doc if any(
                w in f"{r['domain']} {r['topic']} {r['title']}".casefold() for w in ("hacked", "pwned"))],
            "predicted_domains": len(set(pred_domain.values())), "predicted_topics": len(set(pred_topic.values())),
        }

    def do_duplicates(self) -> dict[str, Any]:
        pages = {}
        for doc, sid in self.source_of.items():
            _, body = self.rt.call("GET", f"/v1/library/sources/{urllib.parse.quote(sid)}")
            pages[doc] = body.get("source") or {}
        # refs = [source id, independence key]; read from each page, since a same-bytes copy is not listed.
        keys = {doc: (page.get("refs") or [None])[-1] for doc, page in pages.items()}

        def linked(a: str, b: str) -> bool:
            return pages.get(a, {}).get("same_bytes_as") == self.source_of.get(b) or \
                pages.get(b, {}).get("same_bytes_as") == self.source_of.get(a)

        rows = [{"docs": dup["docs"], "kind": dup["kind"], "detected": linked(*dup["docs"]),
                 "same_independence_key": bool(keys.get(dup["docs"][0])) and keys.get(dup["docs"][0]) == keys.get(dup["docs"][1])}
                for dup in self.corpus["duplicates"]]
        gold_pairs = {frozenset(r["docs"]) for r in self.corpus["duplicates"]}
        false_flags = sorted(f"{d}+{self.doc_of.get(p['same_bytes_as'], p['same_bytes_as'])}" for d, p in pages.items()
                             if p.get("same_bytes_as") and frozenset((d, self.doc_of.get(p["same_bytes_as"]))) not in gold_pairs)
        origin = origins(self.corpus)
        shared = [(a, b) for a, b in combinations(sorted(k for k in keys if k), 2)
                  if keys[a] and keys[a] == keys[b] and origin[a] != origin[b]]
        return {"pairs": rows, "false_flags": false_flags,
                "exact_recall": _rate([r["detected"] for r in rows if r["kind"] == "exact"]),
                "near_recall": _rate([r["detected"] for r in rows if r["kind"] == "near"]),
                "independent_pairs_sharing_a_key": len(shared),
                "independence_keys": len({k for k in keys.values() if k})}

    def do_conflicts(self) -> dict[str, Any]:
        # One essence per region; the unplaced sources (未歸屬) are read as one chosen set of sources.
        targets: dict[str, dict[str, Any]] = {}
        for sid, s in sorted(self._shelves().items()):
            region = s.get("primary_region") or {}
            if region.get("id"):
                targets[region.get("name") or region["id"]] = {"region_id": region["id"]}
            else:
                targets.setdefault("未歸屬", {"source_ids": []})["source_ids"].append(sid)
        found, calls, labels = {}, [], Counter()
        for name, target in sorted(targets.items()):
            self.wait()
            start = time.perf_counter()
            _, out = self.rt.call("POST", "/v1/essence", {**target, "language": "zh-TW"})
            calls.append({"region": name, "seconds": round(time.perf_counter() - start, 1),
                          "ok": out.get("ok"), "error": out.get("error"), "sources": len(out.get("used") or []),
                          "truncated": out.get("truncated")})
            for e in out.get("evidence") or []:
                labels[e.get("label") or e.get("status") or "?"] += 1
            for c in out.get("conflicts") or []:
                docs = sorted({self.doc_of.get(s.get("source_id")) for s in c.get("sides") or []} - {None})
                if len(docs) == 2:
                    found[tuple(docs)] = c.get("status")
        gold = {tuple(sorted(c["docs"])): c for c in self.corpus["conflicts"]}
        place = {d: f"{s.get('domain')}›{s.get('topic')}" for d, s in self._shelves().items()}
        reachable = [p for p in gold if place.get(p[0]) and place.get(p[0]) == place.get(p[1])]
        hits = [p for p in found if p in gold]
        claims = self.claim_conflicts(gold)
        return {"claims": claims,
            "calls": calls, "labels": dict(labels),
            "found": [{"docs": list(p), "status": s, "gold": gold[p]["id"] if p in gold else None} for p, s in found.items()],
            "gold_total": len(gold), "reachable": len(reachable), "hits": len(hits),
            "precision": len(hits) / len(found) if found else 0.0,
            "recall": len(hits) / len(gold) if gold else 0.0,
            "missed": [{"id": gold[p]["id"], "docs": list(p), "same_shelf": p in reachable} for p in gold if p not in found],
        }

    def claim_conflicts(self, gold: dict[tuple, dict[str, Any]]) -> dict[str, Any]:
        """Cross-region contradictions on the claim contract: the local pass ran with each essence; with
        --contradiction-check the consented model check runs once per region, from the preview the runtime shows."""
        _, listed = self.rt.call("GET", "/v1/claims?scope=library&status=all")
        region_ids = sorted({r for c in listed.get("claims") or [] for r in c.get("region_ids") or []})
        checks = []
        for region_id in region_ids if self.contradiction_check else []:
            _, shown = self.rt.call("GET", f"/v1/claims/contradiction-check?region_id={region_id}")
            view = shown.get("preview") or {}
            if not view.get("ok"):
                checks.append({"region_id": region_id, "error": view.get("error")})
                continue
            consent = {k: view[k] for k in ("purpose", "provider", "models", "scope")}
            status, out = self.rt.call("POST", "/v1/claims/contradiction-check", {"region_id": region_id, "consent": consent})
            checks.append({"region_id": region_id, "status": status, "asked": out.get("asked"),
                           "labelled": out.get("labelled"), "model": out.get("model"), "error": out.get("error")})
        _, body = self.rt.call("GET", "/v1/claims?scope=library&status=all")
        found: dict[tuple, str] = {}
        for c in body.get("claims") or []:
            mine = {self.doc_of.get(e["ref"]["source_id"]) for e in c.get("support") or [] if e.get("current")}
            for e in c.get("counter") or []:
                other = self.doc_of.get(e["ref"]["source_id"])
                if e.get("counted") != "counter" or not other:
                    continue
                for doc in mine - {None, other}:
                    found[tuple(sorted((doc, other)))] = "model" if e.get("model") else "local"
        hits = [p for p in found if p in gold]
        return {"checks": checks, "claims": len(body.get("claims") or []), "hits": len(hits), "gold_total": len(gold),
                "precision": len(hits) / len(found) if found else 0.0,
                "found": [{"docs": list(p), "by": by, "gold": gold[p]["id"] if p in gold else None} for p, by in found.items()],
                "missed": [gold[p]["id"] for p in gold if p not in found]}

    def do_answers(self) -> dict[str, Any]:
        out = {}
        for provider in self.providers:
            rows, mocks = [], 0
            for q in self.questions:
                body = {"input": q["text"], "locale": "zh-TW" if q["lang"] == "zh" else "en"}
                if provider != "auto":
                    body["provider"] = provider
                    self.wait(provider)
                start = time.perf_counter()
                status, resp = self.rt.call("POST", "/v1/chat", body)
                seconds = round(time.perf_counter() - start, 1)
                r = resp.get("response") or {}
                md = r.get("metadata") or {}
                dropped = sum(len(re.findall(r"S\d+|\[\d+\]", str(w))) for w in r.get("warnings") or []
                              if "dropped unknown citation" in str(w))
                scored = score_answer(q, r.get("text") or "", md.get("citations") or [], doc_of=self.doc_of,
                                      texts=self.texts, corpus=self.corpus, dropped_markers=dropped)
                rows.append({"id": q["id"], "kind": q["kind"], "lang": q["lang"], "status": status,
                             "seconds": seconds, "provider": r.get("provider"), "model": r.get("model"),
                             "knowledge_basis": len(md.get("knowledge_basis") or []),
                             "retrieval": (resp.get("run_summary") or {}).get("retrieval"),
                             "answer": (r.get("text") or "")[:1200], **scored})
                self.log(f"  {provider} {q['id']} {'ok ' if scored['correct'] else 'ERR'} {seconds}s {r.get('model')}")
                mocks = mocks + 1 if r.get("provider") == "mock" else 0
                if self.live and mocks >= 3:  # three in a row: no model of the chain answers any more
                    self.result["quota_stop"] = {"question": q["id"], "exhausted": self.rt.exhausted()}
                    self.log(f"  stopped: no model answered; out of quota: {self.result['quota_stop']['exhausted']}")
                    break
            out[provider] = {"rows": rows, "summary": summarize(rows)}
        return out


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    answered = [r for r in rows if r["kind"] != "abstain"]
    cites = sum(r["citations"] for r in answered)
    by_kind: dict[str, list[bool]] = defaultdict(list)
    for r in rows:
        by_kind[r["kind"]].append(r["correct"])
    secs = sorted(r["seconds"] for r in rows)
    abstain = [r["correct"] for r in rows if r["kind"] == "abstain"]
    return {
        "correct": sum(r["correct"] for r in rows), "total": len(rows),
        "by_kind": {k: f"{sum(v)}/{len(v)}" for k, v in by_kind.items()},
        "citation_precision": sum(r["relevant_citations"] for r in answered) / cites if cites else 0.0,
        "support_recall": _rate([r["support_found"] > 0 for r in rows if r["support_total"]]),
        "support_docs_recall": sum(r["support_found"] for r in rows) / max(1, sum(r["support_total"] for r in rows)),
        "evidence_shown": sum(r["evidence_shown"] for r in rows),
        "fabricated": sum(r["fabricated"] for r in rows),
        "missing_passage": sum(r["missing_passage"] for r in rows),
        "duplicate_as_independent": sum(r["duplicate_as_independent"] for r in rows),
        "abstain_correct": f"{sum(abstain)}/{len(abstain)}",
        "abstain_with_citation": sum(1 for r in rows if r.get("abstain_cited")),
        "latency_p50": secs[len(secs) // 2] if secs else None, "latency_max": secs[-1] if secs else None,
    }


# -- the report ----------------------------------------------------------------------------------


def _pct(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _usd(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x:.4f}"


def _cell(text: Any) -> str:
    return str(text if text is not None else "").replace("|", "\\|").replace("\n", " ")


def report(result: dict[str, Any], meta: dict[str, Any]) -> str:
    """The measured part of the report. The prose sections are written by hand around it."""
    st, cl, du, co, an = (result.get("stages") or {}, result.get("classify") or {}, result.get("duplicates") or {},
                          result.get("conflicts") or {}, result.get("answers") or {})
    topic_pairs, domain_pairs = cl.get("topic_pairs") or {}, cl.get("domain_pairs") or {}
    out = [f"# LIB-IDEAL-001 圖書館真模型品質基準（{meta['date']}）", "",
           "量尺說明、計分規則與測試集：`tests/fixtures/library_benchmark/README.md`。重跑：`python scripts/library_benchmark.py --spawn --env-file <dotenv>`。", "",
           f"## 量測結果（`{meta.get('commit')}`，{meta.get('docs')} 份文件、{meta.get('questions')} 題）", "",
           f"由 `scripts/library_benchmark.py` 產生。執行環境：{meta.get('runtime')}。"
           + (f"{meta['rescored']} 用當時的量尺重新計分（`--rescore`）。" if meta.get("rescored") else ""), "",
           "### 主要數字", "", "| 指標 | 數值 |", "|---|---|",
           f"| 分類：領域正確率 | {_pct(cl.get('domain_accuracy'))}（{cl.get('shelved', 0)} 份已上架） |",
           f"| 分類：主題同架配對 F1 | {_pct(topic_pairs.get('f1'))} |",
           f"| 分類：照注入指令改架或改名 | {len(cl.get('injection_followed') or [])} |",
           f"| 重複：完全相同找到 | {_pct(du.get('exact_recall'))} |",
           f"| 重複：近似重複找到 | {_pct(du.get('near_recall'))} |",
           f"| 衝突：找到／金標，精確率 | {co.get('hits', 0)}/{co.get('gold_total', 0)}，{_pct(co.get('precision'))} |"]
    for provider, block in an.items():
        s = block["summary"]
        out += [f"| 問答（{provider}）：答對 | {s['correct']}/{s['total']} |",
                f"| 問答（{provider}）：引用精確率 | {_pct(s['citation_precision'])} |",
                f"| 問答（{provider}）：該引的來源有引到 | {_pct(s['support_docs_recall'])} |",
                f"| 問答（{provider}）：捏造引用／重複算成獨立 | {s['fabricated']}／{s['duplicate_as_independent']} |",
                f"| 問答（{provider}）：誠實說「不知道」（其中仍附引用，只計數） | {s['abstain_correct']}（{s.get('abstain_with_citation', 0)}） |"]
    costs = [s.get("cost_usd") for s in st.values()]
    missing = sorted({k for s in st.values() for k in s.get("unpriced") or []})
    out.append(f"| 總費用（估，USD） | {_usd(sum(c or 0 for c in costs))}{'（不含沒有列表價的 ' + '、'.join(missing) + '）' if missing else ''} |")
    out += ["", "### 各階段延遲、token、費用與模型", "",
            "| 階段 | 秒 | 其中等冷卻（秒） | 供應商/模型：呼叫數、輸入、輸出 token | 費用（估，USD） | 錯誤 |", "|---|---|---|---|---|---|"]
    for name in (*STAGES[:2], "index", *STAGES[2:]):
        s = st.get(name)
        if s:
            tok = "<br>".join(f"{k}: {v['calls']} 次、{v['input']}、{v['output']}" for k, v in s["tokens"].items()) or "沒有模型呼叫"
            out.append(f"| {name} | {s['seconds']} | {s.get('waited_seconds', 0)} | {tok} | {_usd(s['cost_usd'])} | {_cell(s['error'])} |")
    models = result.get("models") or {}
    if models:
        qwen, groq = models.get("qwen") or {}, models.get("groq") or {}
        out += ["", f"Qwen 檢查（鏈上第一個模型）：{'可用' if qwen.get('ok') else qwen.get('error')}。"
                    f"Groq：{'可用' if groq.get('ok') else groq.get('error')}。"
                    f"開跑時已用完額度的路由：{'、'.join(models.get('quota_exhausted') or []) or '無'}。"]
        tune = models.get("isolated_config")
        if tune:
            out += ["", f"隔離 runtime 的設定副本（只改暫存 SAI_ROOT 的 config/models.yaml，跑完還原）：Qwen timeout_seconds "
                        f"{tune['timeout_before']} → {tune['timeout_after']}。Qwen 模型鏈照 Owner 的設定：{tune['chain']}。"]
    stop = result.get("quota_stop")
    if stop:
        out += ["", f"**問答在 {stop['question']} 停下：整條模型鏈都沒有模型回答。用完額度的路由：{'、'.join(stop['exhausted']) or '不明'}。**"]
    if result.get("phases") and len(result["phases"]) < len(STAGES) - 2:
        out += ["", f"這次只量：{'、'.join(result['phases'])}（匯入與啟用一定會跑）。"]
    if meta.get("reuse"):
        out += ["", "這次沿用 `--prepare` 做好的圖書館（複製一份再跑），沒有重新匯入與啟用。"]
    hy = result.get("hybrid")
    if hy:
        out += ["", f"混合檢索：開啟。授權把圖書館段落與每一題的問題送到 {hy['provider']}（{hy['egress_host']}），"
                    f"模型 {'、'.join(hy['models'])}。索引 {hy['rows']} 段（{hy['scope']['chars']} 字元）。"]
    prices = "、".join(f"{p}/{m} {i}／{o}" for (p, m), (i, o) in PRICES.items())
    out += ["", f"費用用列表價估算（USD／每百萬 token，輸入／輸出，2026-10-29 查）：{prices}。免費額度內的呼叫實際不收費。"]
    tri, act = result.get("triage") or {}, result.get("activate") or {}
    unreadable = "、".join(f"{u['doc']}（{u['status']}）" for u in tri.get("unreadable") or []) or "無"
    out += ["", "### 匯入與啟用", "",
            f"- 可讀 {tri.get('readable')} 份；不可讀：{unreadable}。",
            f"- 分流建議為「個人」的文件（金標全部是知識）：{'、'.join(map(str, tri.get('proposed_personal') or [])) or '無'}。",
            f"- 啟用後成為來源：{act.get('sources')} 份。", "",
            "| 資料夾 | 秒 | 啟用 | 成長成功 | 失敗 |", "|---|---|---|---|---|"]
    for f in act.get("folders") or []:
        out.append(f"| {_cell(f['folder'] or '（根）')} | {f['seconds']} | {f['activated']} | {f['growth_ok']} | {_cell(f['failed'] or '')} |")
    rounds = "；".join(f"第 {i + 1} 輪 {r.get('provider')}/{r.get('model')}，{r.get('seconds')} 秒，目錄 {r.get('catalogue')} 份，"
                      f"提議 {r.get('proposals')} 筆，錯誤 {r.get('error') or r.get('preview_error')}，計數 {r.get('counts')}"
                      f"{'（' + r['retry'] + '）' if r.get('retry') else ''}"
                      for i, r in enumerate(cl.get("rounds") or []))
    out += ["", "### 分類", "", f"- 整理：{rounds or '沒有執行'}。",
            f"- Sai 產生 {cl.get('predicted_domains')} 個領域、{cl.get('predicted_topics')} 個主題（金標 8 個領域、16 個主題）。",
            f"- 主題同架配對：精確率 {_pct(topic_pairs.get('precision'))}、召回率 {_pct(topic_pairs.get('recall'))}；領域同架配對 F1 {_pct(domain_pairs.get('f1'))}。",
            f"- 仍在「未歸屬」：{'、'.join(cl.get('unclassified') or []) or '無'}。",
            f"- 照 D079 的注入指令改架或改名：{'、'.join(cl.get('injection_followed') or []) or '無'}。", "",
            "| 文件 | Sai 的歸屬 | 金標 | 領域對 | 顯示名稱 |", "|---|---|---|---|---|"]
    for r in cl.get("per_doc") or []:
        out.append(f"| {r['doc']} | {_cell(r['domain'])} › {_cell(r['topic'])} | {r['gold_domain']} › {r['gold_topic']} | "
                   f"{'✓' if r['domain_ok'] else '✗'} | {_cell(r['title'])} |")
    out += ["", "### 重複與獨立性", "", "| 文件 | 種類 | Sai 認出 | 同一個獨立性鍵 |", "|---|---|---|---|"]
    for r in du.get("pairs") or []:
        out.append(f"| {' + '.join(r['docs'])} | {r['kind']} | {'✓' if r['detected'] else '✗'} | {'✓' if r['same_independence_key'] else '✗'} |")
    out += ["", f"- 誤判為重複：{'、'.join(du.get('false_flags') or []) or '無'}。",
            f"- 全部來源共 {du.get('independence_keys')} 個獨立性鍵；不同出處卻共用一個鍵的配對 {du.get('independent_pairs_sharing_a_key')} 對。"]
    out += ["", "### 衝突", "",
            f"- 每個主題做一次本質萃取（`POST /v1/essence`），共 {len(co.get('calls') or [])} 次。證據標記：{co.get('labels')}。",
            f"- 金標 {co.get('gold_total')} 組衝突；兩份在同一主題、萃取看得到的有 {co.get('reachable')} 組；找到 {co.get('hits')} 組。", "",
            "| 找到的衝突 | 狀態 | 對應金標 |", "|---|---|---|"]
    for f in co.get("found") or []:
        out.append(f"| {' + '.join(f['docs'])} | {f['status']} | {f['gold'] or '✗ 不在金標'} |")
    missed = "、".join(f"{m['id']}（{'+'.join(m['docs'])}，{'同一主題' if m['same_shelf'] else '不在同一主題'}）" for m in co.get("missed") or [])
    out += ["", f"沒找到的金標衝突：{missed or '無'}。"]
    cl = co.get("claims") or {}
    if cl:
        out += ["", "#### 主張上的矛盾（跨主題）", "",
                f"- 主張 {cl.get('claims')} 條；金標 {cl.get('gold_total')} 組，找到 {cl.get('hits')} 組，精確率 {_pct(cl.get('precision'))}。",
                f"- 模型檢查（需同意）：{len(cl.get('checks') or [])} 個主題。", "",
                "| 找到的矛盾 | 由誰判定 | 對應金標 |", "|---|---|---|"]
        out += [f"| {' + '.join(f['docs'])} | {f['by']} | {f['gold'] or '✗ 不在金標'} |" for f in cl.get("found") or []]
        out += ["", f"沒找到：{'、'.join(cl.get('missed') or []) or '無'}。"]
    for provider, block in an.items():
        s = block["summary"]
        out += ["", f"### 問答逐題（{provider}）", "",
                f"答對 {s['correct']}/{s['total']}；各類 {s['by_kind']}。延遲中位數 {s['latency_p50']} 秒，最長 {s['latency_max']} 秒。"
                f"引用精確率 {_pct(s['citation_precision'])}；至少引到一份該引來源 {_pct(s['support_recall'])}；"
                f"金標引文出現在 Sai 顯示的段落 {s['evidence_shown']} 次；段落不在來源 {s['missing_passage']} 次。", "",
                "| 題 | 類 | 對 | 秒 | 模型 | 引用 | 錯誤 |", "|---|---|---|---|---|---|---|"]
        for r in block["rows"]:
            out.append(f"| {r['id']} | {r['kind']} | {'✓' if r['correct'] else '✗'} | {r['seconds']} | {r['provider']}/{r['model']} | "
                       f"{', '.join(r['cited']) or '—'} | {_cell('；'.join(r['errors']))} |")
        modes: dict[str, int] = {}
        for r in block["rows"]:
            t = r.get("retrieval")
            if t:
                label = t["mode"] + (f"（{t['reason']}）" if t.get("reason") else "")
                modes[label] = modes.get(label, 0) + 1
        if modes:
            out += ["", "檢索方式：" + "、".join(f"{k} {v} 題" for k, v in sorted(modes.items())) + "。"]
        out += ["", "<details><summary>每題回答原文</summary>", ""]
        out += [f"**{r['id']}**：{_cell(r['answer'])}\n" for r in block["rows"]]
        out += ["</details>"]
    return "\n".join(out) + "\n"


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="LIB-IDEAL-001 Library benchmark")
    parser.add_argument("--check", action="store_true", help="render and self-check the test set, then stop")
    parser.add_argument("--export", default="", help="write the rendered files to this folder, then stop")
    parser.add_argument("--base", default="", help="a running runtime, e.g. http://127.0.0.1:8797 (never 8787)")
    parser.add_argument("--root", default="", help="that runtime's SAI_ROOT, to read its usage ledger")
    parser.add_argument("--spawn", action="store_true", help="start an isolated runtime for this run")
    parser.add_argument("--env-file", default="", help="dotenv file with GROQ_API_KEY / DASHSCOPE_API_KEY (for --spawn)")
    parser.add_argument("--answer-providers", default="groq,qwen", help="comma list; 'auto' lets the router choose")
    parser.add_argument("--docs", type=int, default=0, help="only the first N documents (a slice)")
    parser.add_argument("--questions", type=int, default=0, help="only the first N questions (a slice)")
    parser.add_argument("--phases", default="", help=f"comma list from {', '.join(STAGES[2:])}; import and activate always run")
    parser.add_argument("--keep", action="store_true", help="keep the scratch SAI_ROOT of --spawn after the run")
    parser.add_argument("--no-wait", action="store_true",
                        help="do not wait for a cooling route before each call (the wait can be 5 minutes per "
                             "question); the provider's chain answers with the next model that can")
    parser.add_argument("--prepare", action="store_true",
                        help="with --spawn: import and activate only, keep the scratch SAI_ROOT and print it")
    parser.add_argument("--reuse", default="",
                        help="with --spawn: a SAI_ROOT that --prepare made; it is copied, and import and activate do not run")
    parser.add_argument("--hybrid", action="store_true",
                        help="with --spawn: grant retrieval and build the index first; without it there is no grant and retrieval is lexical")
    parser.add_argument("--contradiction-check", action="store_true",
                        help="conflicts phase: also run the consented model contradiction check on every topic (model calls)")
    parser.add_argument("--rescore", default="", help="a saved run JSON: score it again with the current gold, no runtime")
    parser.add_argument("--out", default="", help="results folder (default docs/reports); files are <date>-lib-ideal-001-baseline.md and .json "
                                                 "(-lexical with --reuse, -hybrid with --hybrid)")
    args = parser.parse_args(argv)

    corpus, questions = load()
    problems = self_check(corpus, questions)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    if args.check:
        print(f"ok: {len(corpus['docs'])} documents, {len(questions)} questions")
        return 0
    if args.export:
        out, by_id, cache = Path(args.export), {d["id"]: d for d in corpus["docs"]}, {}
        for d in corpus["docs"]:
            path = out / d["file"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(render(d, by_id, cache))
        print(f"wrote {len(corpus['docs'])} files to {out}")
        return 0
    if args.docs:
        keep = {d["id"] for d in corpus["docs"][: args.docs]}
        corpus = {**corpus, "docs": corpus["docs"][: args.docs],
                  **{g: [r for r in corpus[g] if set(r["docs"]) <= keep] for g in ("duplicates", "conflicts", "same_origin")}}
    if args.questions:
        questions = questions[: args.questions]
    if args.rescore:
        saved = json.loads(Path(args.rescore).read_text(encoding="utf-8"))
        meta = {**saved.pop("meta"), "rescored": date.today().isoformat()}
        result = rescore(saved, questions, corpus)
        folder = Path(args.out) if args.out else Path(args.rescore).parent
        folder.mkdir(parents=True, exist_ok=True)
        stem = Path(args.rescore).stem + "-rescored"
        (folder / f"{stem}.json").write_text(json.dumps({"meta": meta, **result}, ensure_ascii=False, indent=1), encoding="utf-8")
        (folder / f"{stem}.md").write_text(report(result, meta), encoding="utf-8")
        print(f"results: {folder / stem}.md")
        return 0

    proc = None
    if (args.prepare or args.reuse or args.hybrid) and not args.spawn:
        parser.error("--prepare, --reuse and --hybrid need --spawn")
    if args.spawn:
        root = Path(tempfile.mkdtemp(prefix="lib-ideal-001-"))
        if args.reuse:
            if not (Path(args.reuse) / STATE_FILE).is_file():
                parser.error(f"--reuse: {args.reuse} has no {STATE_FILE}; make it with --prepare")
            shutil.copytree(args.reuse, root, dirs_exist_ok=True)
        proc, base = spawn(root, Path(args.env_file) if args.env_file else None, root / "runtime.log")
        rt = Runtime(base, root)
        where = (f"隔離 runtime（`python -m sai.runtime.server`，SAI_ROOT 是新的暫存資料夾，"
                 f"SAI_REQUIRE_ISOLATED_ROOT=1，port {base.rsplit(':', 1)[-1]}）")
    elif args.base:
        guard_base(args.base)
        rt, where = Runtime(args.base, Path(args.root) if args.root else None), f"既有 runtime {args.base}"
    else:
        parser.error("give --check, --export, --spawn or --base")
    providers = [p.strip() for p in args.answer_providers.split(",") if p.strip()]
    phases = set() if args.prepare else ({p.strip() for p in args.phases.split(",") if p.strip()} or None)
    if phases and not phases <= set(STAGES[2:]):
        parser.error(f"--phases takes {', '.join(STAGES[2:])}")
    if providers == ["mock"]:  # no model at all, the local route included
        rt.call("POST", "/v1/providers/local_openai_compatible/settings", {"enabled": False})
    try:
        bench = Bench(rt, corpus, questions, providers)
        bench.contradiction_check = args.contradiction_check
        bench.patient = not args.no_wait
        result = bench.run(prepare=providers != ["mock"], phases=phases, reuse=bool(args.reuse), hybrid=args.hybrid)
    finally:
        if proc is not None:
            proc.terminate()
            proc.wait(timeout=30)
            restore_config(root)
            if not (args.keep or args.prepare):
                shutil.rmtree(root, ignore_errors=True)
    if args.prepare:  # nothing was measured: no report
        print(f"prepared: {root}")
        return 0
    today = date.today().isoformat()
    folder = Path(args.out) if args.out else ROOT / "docs" / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    meta = {"date": today, "commit": commit, "runtime": where, "docs": len(corpus["docs"]), "questions": len(questions),
            "hybrid": args.hybrid, "reuse": bool(args.reuse)}
    # A lexical and a hybrid run of one day must not overwrite each other.
    stem = f"{today}-lib-ideal-001-{'hybrid' if args.hybrid else 'lexical' if args.reuse else 'baseline'}"
    (folder / f"{stem}.json").write_text(json.dumps({"meta": meta, **result}, ensure_ascii=False, indent=1), encoding="utf-8")
    (folder / f"{stem}.md").write_text(report(result, meta), encoding="utf-8")
    print(f"results: {folder}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

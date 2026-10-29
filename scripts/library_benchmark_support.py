"""LIB-IDEAL-001: find documents that also answer a benchmark question but are missing from its support list.

    python scripts/library_benchmark_support.py           # list the candidates
    python scripts/library_benchmark_support.py --write   # add them to questions.yaml, then review the diff by hand

A candidate shares a gold topic with a support document (or is its copy or translation) and contains one of the
question's expect strings. Its quote is the sentence that holds the match. Questions about what the library does
not hold (abstain) have no support and are skipped.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from library_benchmark import FIXTURES, _norm, doc_text, equivalents, load, origins  # noqa: E402

# Reviewed by hand on 2026-10-30: the number matches in another sense ("20-litre", "12 到 16 小時").
REJECTED = {
    ("Q04", "D015"), ("Q04", "D017"), ("Q06", "D083"), ("Q08", "D054"), ("Q08", "D084"), ("Q14", "D051"),
    ("Q19", "D031"), ("Q20", "D003"), ("Q20", "D005"), ("Q20", "D091"), ("Q24", "D058"), ("Q30", "D056"),
    ("Q32", "D001"), ("Q32", "D004"), ("Q32", "D005"),
}
SENTENCE = re.compile(r"[^。！？!?\n]+(?:[。！？!?]|\.(?=\s|$))?")


def _hit(alt: str, text: str) -> bool:
    if re.fullmatch(r"[\d.,:%]+", alt):  # a number must not match inside a longer number
        return re.search(rf"(?<![\d.]){re.escape(alt)}(?![\d])", text) is not None
    return alt.casefold() in text.casefold()


def _quote(alt: str, text: str) -> str | None:
    for part in SENTENCE.findall(text):
        part = part.strip(" \t-*#>|")
        if _hit(alt, part) and 4 <= len(part) <= 300:
            return part
    return None


def candidates(corpus: dict[str, Any], questions: list[dict[str, Any]]) -> dict[str, list[dict[str, str]]]:
    by_id = {d["id"]: d for d in corpus["docs"]}
    texts = {d["id"]: doc_text(d, by_id) for d in corpus["docs"]}
    topic = {d["id"]: d["gold"]["topic"] for d in corpus["docs"]}
    eq, origin = equivalents(corpus), origins(corpus)
    out: dict[str, list[dict[str, str]]] = {}
    for q in questions:
        support = [s["doc"] for s in q.get("support") or []]
        if q.get("abstain") or not support:
            continue
        topics = {topic[d] for d in support}
        near = {o for d in support for o in eq[d]} | {d for d in by_id if origin[d] in {origin[s] for s in support}}
        found = []
        for doc in sorted(by_id):
            if doc in support or (q["id"], doc) in REJECTED or by_id[doc]["gold"].get("readable") is False:
                continue
            if topic[doc] not in topics and doc not in near:
                continue
            for group in q.get("expect") or []:
                alt = next((str(a) for a in group if _hit(str(a), texts[doc])), None)
                quote = alt and _quote(alt, texts[doc])
                if quote and _norm(quote) in _norm(texts[doc]):
                    found.append({"doc": doc, "quote": quote})
                    break
        if found:
            out[q["id"]] = found
    return out


def write(found: dict[str, list[dict[str, str]]]) -> None:
    path = FIXTURES / "questions.yaml"
    lines = path.read_text(encoding="utf-8").split("\n")
    for qid, rows in found.items():
        start = lines.index(f"  - id: {qid}")
        at = next(i for i in range(start, len(lines)) if lines[i].startswith("    support:"))
        items = [f"{{doc: {r['doc']}, quote: {json.dumps(r['quote'], ensure_ascii=False)}}}" for r in rows]
        if lines[at].rstrip().endswith("]"):  # flow list on one line
            lines[at] = lines[at].rstrip()[:-1] + ", " + ", ".join(items) + "]"
        else:  # block list: add after its last item
            end = at + 1
            while lines[end].startswith("      - "):
                end += 1
            lines[end:end] = [f"      - {item}" for item in items]
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="add the candidates to questions.yaml")
    args = parser.parse_args()
    corpus, questions = load()
    found = candidates(corpus, questions)
    for qid, rows in found.items():
        for r in rows:
            print(f"{qid} + {r['doc']}: {r['quote']}")
    if args.write and found:
        write(found)
        print(f"added {sum(map(len, found.values()))} support rows to {len(found)} questions; review the diff by hand")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

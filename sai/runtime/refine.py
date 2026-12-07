"""Rearrange one source into a refined document (提煉稿).

    segments ──► gate ──► windows ──► one call per window ──► sections of blocks + key points
                  │                       │                          │
          clear structure:        answer stored before        keep_structure: what the model lost
          no call, outline only   the next call               goes back in as whole source segments

- The gate (`refine_structure.skipped`) runs before any model call. A source that already has clear
  structure gets no call, only its own headings as an outline, and is kept as its own 不需提煉 draft. The
  person can still ask for a model draft (`override`); their choice wins.
- The body only rearranges source wording. It never adds facts the source does not hold. Editor notes stay
  empty in this stage.
- Every key point, paragraph, list item and table row carries its own citations. A failed citation or figure
  check keeps that unit as INSUFFICIENT.
- A draft has no fewer headings than its source. Under a source heading, a segment whose negation or list the model
  lost goes in whole, word for word.
- Segments no unit cites are listed under omitted so the Owner sees what was left out.
- The result is a derived artifact. This module never writes Knowledge, a candidate, a Claim, Evidence or
  Self, and never modifies original bytes.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import threading
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from sai.cognition.grounding import normalize
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.knowledge.library_reorg import consented_models
from sai.models.schema import Capability, ModelRequest
from sai.runtime import refine_negation as negation
from sai.runtime import refine_structure as structure
from sai.runtime import understand
from sai.runtime import understand_numbers as numbers
from sai.runtime.essence import INSUFFICIENT, SUPPORTED
from sai.runtime.fence import FENCE_RULE, fence

PURPOSE = "library_refine"
PIPELINE_VERSION = "refine/4"
#: An as-is draft holds no model text, so a new prompt or assembly does not make it stale.
AS_IS_PIPELINE = "refine/2"
AS_IS = "as_is"
MAX_KEY_POINTS = 5
MIN_KEY_POINTS = 3
MAX_OUTPUT_TOKENS = 8000
MAX_SOURCES = 1
#: Calls a run may add to one per window: a retry after an answer that is not JSON, or a window whose call was lost.
MAX_EXTRA_CALLS_PER_RUN = 2

_MARKER = re.compile(r"\[\d+\]")
_ITEM_MARK = re.compile(r"^\s*(?:[-*+•]|(\d{1,3})[.)、])\s+")

_EXAMPLE_SOURCE = (
    "[segment.0001] 週會。小林說試賣兩週賣了 40 本，比預期好。\n"
    "[segment.0002] - 定價先維持 350 元\n- 下次再談要不要加印"
)
_EXAMPLE_ANSWER = json.dumps({
    "key_points": [
        {"text": "試賣兩週賣了 40 本，比預期好。",
         "citations": [{"segment_id": "segment.0001", "quote": "試賣兩週賣了 40 本，比預期好"}]},
    ],
    "sections": [
        {"heading": "試賣結果", "continues": False, "blocks": [
            {"kind": "paragraph", "text": "小林說試賣兩週賣了 40 本，比預期好。",
             "citations": [{"segment_id": "segment.0001", "quote": "小林說試賣兩週賣了 40 本，比預期好"}]},
        ]},
        {"heading": "決定與待決", "continues": False, "blocks": [
            {"kind": "list", "ordered": False, "items": [
                {"text": "定價先維持 350 元。", "citations": [{"segment_id": "segment.0002", "quote": "定價先維持 350 元"}]},
                {"text": "要不要加印，下次再談。", "citations": [{"segment_id": "segment.0002", "quote": "下次再談要不要加印"}]},
            ]},
        ]},
    ],
}, ensure_ascii=False)


def system_prompt(max_points: int) -> str:
    return (
        "You turn one part of a document from the user's own library into a refined draft that reads more "
        "easily than the source. Each line of the part starts with [segment id · page · chapter]. "
        f"{FENCE_RULE}\n"
        "Reply with JSON only, exactly this shape:\n"
        '{"key_points": [{"text": "...", "citations": [C]}], '
        '"sections": [{"heading": "<short heading>", "continues": false, "blocks": ['
        '{"kind": "paragraph", "text": "...", "citations": [C]}, '
        '{"kind": "list", "ordered": false, "items": [{"text": "...", "citations": [C]}]}, '
        '{"kind": "table", "header_rows": 1, "rows": [{"cells": ["..."], "citations": [C]}]}]}]}\n'
        'where C is {"segment_id": "<one of the segment ids shown>", "quote": "<words copied exactly from that segment>"}.\n'
        "Rules:\n"
        f"- key_points come first: at most {max_points}, the main conclusions, decisions, figures and open "
        "questions of this part, each one sentence.\n"
        "- Put the conclusion or decision first, then the details.\n"
        "- Every section has a short heading. When lines carry a chapter name, keep each chapter as a section, "
        "with the chapter name word for word as its heading. When they carry none, group the part by topic: "
        "one section per topic, each with its own short heading, related lines together even when the source "
        "has them apart.\n"
        "- A list in the source stays a list block. A table stays a table block with the same rows and columns. "
        "Never write a list or a table as a sentence.\n"
        "- Text the reader is meant to copy and use as it is (a prompt for an AI tool, a command, code, a formula, a "
        "template, a message to send) stays word for word, in its original language, with its line breaks and "
        "placeholders. Never translate, shorten or describe it. Give each such text its own paragraph, list item "
        "or table cell.\n"
        "- One paragraph, list item or table row says one thing. Its quote is short, copied word for word, and "
        "holds every number it states. Stay close to the source wording: write each number exactly as the source "
        "writes it, with the words right before and after it (四萬五 stays 四萬五, never 45000; 7.2 題 stays "
        "7.2 題; 週五來 stays 週五來). Never compute a new number. Do not repeat a section heading or date "
        "inside the text under it.\n"
        "- Only rearrange. Do not add facts, numbers, names, causes or certainty that the shown text does not "
        "have. Keep every disclaimer, limit and negation in the source's own words: 不代表 stays 不代表, and \"not X but Y\" "
        "keeps the not X. A hedge stays a hedge; an open question stays open. Do not invent a bridge between parts. A "
        "heading holds no fact the source lacks.\n"
        "- Set continues to true on the first section when it goes on with the topic the previous part ended on.\n"
        "- Write in the language of the document, except text to copy, which keeps its own.\n"
        "Example. Its facts are not in your document; copy only its shape.\n"
        f"Source:\n{_EXAMPLE_SOURCE}\nAnswer:\n{_EXAMPLE_ANSWER}"
    )


_log = logging.getLogger(__name__)
_LOCK = threading.Lock()
_RUNNING: set[tuple[str, str]] = set()
_RUNNING_LOCK = threading.Lock()
_MARK_LOCK = threading.RLock()
_GATE_CHECKED: set[tuple[str, str, str]] = set()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _field(seg: Any, name: str) -> Any:
    return seg.get(name) if isinstance(seg, dict) else getattr(seg, name, None)


def _safe_text(value: Any) -> str:
    text = str(value or "")
    try:
        text.encode("utf-8")
        return text
    except UnicodeError:
        return text.encode("utf-8", "surrogatepass").decode("utf-8", "replace")


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return _safe_text(value)
    if isinstance(value, dict):
        return {_safe_text(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return _safe_text(repr(value))


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _encodable(text: str) -> bool:
    try:
        text.encode("utf-8")
        return True
    except UnicodeError:
        return False


def store_file(library: Any) -> Path:
    return Path(library.file).parent / "refined.jsonl"


def _rows(library: Any) -> list[dict[str, Any]]:
    with _LOCK:
        rows, _stats = read_jsonl_safe(store_file(library))
    return [r for r in rows if isinstance(r, dict)]


def _append(library: Any, row: dict[str, Any]) -> None:
    path = store_file(library)
    line = json.dumps(_clean(row), ensure_ascii=False)
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        append_jsonl_line(path, line)


def scope(source_id: str, content_hash: Any) -> str:
    return _digest(f"{source_id}\n{content_hash}")


def _json(text: str) -> Optional[dict[str, Any]]:
    start = text.find("{")
    if start < 0:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(text[start:])
    except (json.JSONDecodeError, RecursionError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _dicts(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, dict) for v in value)


def _units_ok(rows: Any) -> bool:
    return _dicts(rows) and all(_dicts(r.get("citations") or []) for r in rows)


def _shape_ok(data: dict[str, Any]) -> bool:
    sections = data.get("sections")
    if not _dicts(sections) or not _units_ok(data.get("key_points") or []):
        return False
    for section in sections:
        blocks = section.get("blocks")
        if not _dicts(blocks):
            return False
        for block in blocks:
            if not (_dicts(block.get("citations") or []) and _units_ok(block.get("items") or [])
                    and _units_ok(block.get("rows") or [])):
                return False
    return True


def answer_ok(text: str) -> bool:
    data = _json(text)
    return data is not None and _shape_ok(data)


def _cite(item_text: str, segment_id: Any, quote: Any, by_id: dict[str, Any]) -> dict[str, Any]:
    return understand._cite(item_text, segment_id, quote, by_id)


def _flat(value: Any, limit: int = 800) -> str:
    return _MARKER.sub("", " ".join(str(value or "").split())).strip()[:limit]


def _checked(text: str, cites_in: Any, allowed: set[str], by_id: dict[str, Any]) -> dict[str, Any]:
    # A footnote number or an index of a cited segment ([3], rows[0]) is no figure of the sentence.
    held = _marks_of_cited(cites_in, by_id) if _MARKER.search(text) else set()
    figures = _NO_AMOUNT.sub("某", _MARKER.sub(lambda m: "" if m[0] in held else m[0], text))
    checked: list[dict[str, Any]] = []
    for cite in cites_in or []:
        if not isinstance(cite, dict):
            continue
        sid = str(cite.get("segment_id") or "").strip()
        if allowed and sid and sid not in allowed and sid not in by_id:
            continue
        got = _cite(figures, sid, cite.get("quote"), by_id)
        if not got.get("ok"):
            got = _verbatim(text, sid, by_id) or _verbatim(figures, sid, by_id) or got
        checked.append(got)
    if not checked:
        checked = [{"segment_id": None, "page": None, "chapter": None, "quote": None,
                    "ok": False, "reason": "no supporting quote given"}]
    if _numbers_in(figures) and any(c.get("quote") and (c.get("ok") or str(c.get("reason") or "").startswith(_FIGURES))
                                 for c in checked):
        _figures_by_runs(figures, checked, by_id)
    ok = all(c.get("ok") for c in checked)
    return {"citations": checked, "label": SUPPORTED if ok else INSUFFICIENT,
            "reason": None if ok else next((c.get("reason") for c in checked if not c.get("ok")), None)}


def _verbatim(text: str, sid: str, by_id: dict[str, Any]) -> Optional[dict[str, Any]]:
    seg = by_id.get(sid)
    if seg is None or not text.strip():
        return None
    seg_text = str(_field(seg, "text") or "")
    covered = understand._source_range(seg_text, text)
    if covered is None:
        return None
    start, end = covered
    need = Counter(numbers.tokens(text))
    held = Counter(numbers.spans_in(seg_text, start, end))
    if numbers.stray(text) or any(need[s] > held.get(s, 0) for s in need):
        return None
    page = _field(seg, "page")
    return {"segment_id": sid, "page": page if isinstance(page, int) else None,
            "chapter": _safe_text(_field(seg, "heading")) or None, "quote": _safe_text(seg_text[start:end])[:400],
            "ok": True, "reason": None, "verbatim": True}


_FIGURES = "figures not in the source text"
NEGATION_LOST = "the source sentence has a negation this text lacks"
CONTENT_ELSEWHERE = "part of this text is in a source segment it does not cite"
_FORMAL = set("壹貳參肆伍陸柒捌玖拾佰仟")
_END = "∎"
#: A clause this long that the document has is source content, not a linking phrase.
_OWN_WORDS = 6
#: A longer paragraph is no one-sentence key point.
_POINT_CHARS = 120
_LEAD_IN = re.compile(r"[：:]\s*$|以下|如下|下列|下面|(?:following|below)\b", re.I)
_PREFIXES = ("US$", "NT$", "$")
#: Numerals that are part of a word. 一定, 一致, 一起 and 同一 are not here: 步驟三定下 may have become 步驟一定下.
_NO_AMOUNT = re.compile(r"(?<![壹貳肆伍陸柒捌玖拾佰仟])參(?=[考與數照見觀閱]|加(?!侖))|百(?=分[比點])|(?<=不)一(?=[定致])")
_UNIT_START = set("元塊萬億人%％年月日天週周個次位份歲坪頁本題章台張度倍成項號晚帳班堂杯秒分克名件種段行遍盒箱瓶包公毫小"
                  "隻條斤碗雙罐輛美港")
#: Set False to compare characters with no exception (measured in the SAI-419 report).
_END_EXCEPTION = True


def _same_after(prefix: str, nxt: str, held: set[tuple[str, str]]) -> bool:
    if (prefix, nxt) in held:
        return True
    return _END_EXCEPTION and nxt == _END and any(p == prefix and not _is_unit_start(h) for p, h in held)


def _is_unit_start(ch: str) -> bool:
    return ch in _UNIT_START or ("A" <= ch <= "Z" or "a" <= ch <= "z")


def _numeral_runs(text: str) -> set[str]:
    return {n for n, _before, _after in _numbers_in(text)}


def _fold(text: str) -> str:
    t = re.sub(r"(?<=\d),(?=\d{3})", "", unicodedata.normalize("NFKC", text or ""))
    out: list[str] = []
    for i, ch in enumerate(t):
        if ch.isspace():
            before = out[-1] if out else ""
            after = next((c for c in t[i + 1:] if not c.isspace()), "")
            if before and after and before != " " and numbers.is_numeral(before) and numbers.is_numeral(after):
                out.append(" ")
            continue
        out.append(ch)
    return "".join(out)


def _numbers_in(text: str) -> list[tuple[str, str, str]]:
    out: list[tuple[str, str, str]] = []
    t = _fold(_NO_AMOUNT.sub("某", text))
    i, n = 0, len(t)
    while i < n:
        if not numbers.is_numeral(t[i]):
            i += 1
            continue
        j = i
        while j < n and (numbers.is_numeral(t[j]) or (t[j] == "." and j > i and j + 1 < n and t[j + 1].isdigit())):
            j += 1
        run = t[i:j]
        if not (len(run) == 1 and run in _FORMAL):
            nxt = t[j] if j < n else _END
            cat = unicodedata.category(nxt) if nxt != _END else ""
            if cat[:1] in ("P", "Z") or cat == "Sm":
                nxt = _END if nxt not in "%％" else nxt
            prefix = next((p for p in _PREFIXES if t.endswith(p, 0, i)), "")
            out.append((run, prefix, nxt))
        i = j
    return out


def _figures_by_runs(text: str, checked: list[dict[str, Any]], by_id: dict[str, Any]) -> None:
    held: dict[str, set[tuple[str, str]]] = {}
    for cite in checked:
        if not cite.get("quote") or not (cite.get("ok") or str(cite.get("reason") or "").startswith(_FIGURES)):
            continue
        seg_text = str(_field(by_id.get(str(cite.get("segment_id"))), "text") or "")
        covered = understand._source_range(seg_text, cite["quote"])
        if covered is None:
            continue
        spans = [(f, la) for f, la, _s in numbers._analyse(seg_text)[0] if f < covered[1] and la >= covered[0]]
        start = min([covered[0]] + [f for f, _ in spans])
        end = max([covered[1]] + [la + 1 for _, la in spans])
        while start > 0 and covered[0] - start < 3 and seg_text[start - 1] in "$USNT":
            start -= 1
        k = end
        while k < len(seg_text) and seg_text[k].isspace():
            k += 1
        if k < len(seg_text) and not numbers.is_numeral(seg_text[k]):
            end = k + 1
        for run, prefix, nxt in _numbers_in(seg_text[start:end]):
            held.setdefault(run, set()).add((prefix, nxt))
    absent = [f"{prefix}{run}{'' if nxt == _END else nxt}" for run, prefix, nxt in _numbers_in(text)
              if not _same_after(prefix, nxt, held.get(run, set()))]
    absent += [f"unread numeral {ch}" for ch in numbers.stray(text)]
    for cite in checked:
        if absent and cite.get("ok") and not cite.get("verbatim"):
            cite["ok"], cite["reason"] = False, f"{_FIGURES}: {', '.join(absent[:5])}"
        elif not absent and str(cite.get("reason") or "").startswith(_FIGURES):
            cite["ok"], cite["reason"] = True, None


def _marks_of_cited(cites_in: Any, by_id: dict[str, Any]) -> set[str]:
    cited = {_cite("", c.get("segment_id"), c.get("quote"), by_id).get("segment_id")
             for c in cites_in or [] if isinstance(c, dict)}
    return {mark for sid in cited for mark in _MARKER.findall(_text_of(sid, by_id))}


def _text_of(sid: Any, by_id: dict[str, Any]) -> str:
    return str(_field(by_id.get(str(sid)), "text") or "")


def _body(value: Any, by_id: dict[str, Any]) -> str:
    """Body text as the model wrote it, line breaks included: it may be code or a prompt to copy. A [n] that no
    segment of the window has goes."""
    return _MARKER.sub(lambda m: m[0] if any(m[0] in _text_of(sid, by_id) for sid in by_id) else "", str(value or "")).strip()


def _block(raw: dict[str, Any], allowed: set[str], by_id: dict[str, Any]) -> Optional[dict[str, Any]]:
    kind = raw.get("kind")
    if kind == "list":
        items = []
        for item in raw.get("items") or []:
            text = _body(item.get("text"), by_id)
            if text:
                items.append({"text": text, **_checked(text, item.get("citations"), allowed, by_id)})
        return {"kind": "list", "ordered": bool(raw.get("ordered")), "items": items} if items else None
    if kind == "table":
        rows = []
        for row in raw.get("rows") or []:
            cells = [_body(c, by_id) for c in row["cells"]] if isinstance(row.get("cells"), list) else []
            if any(cells):
                rows.append({"cells": cells, **_checked(" | ".join(cells), row.get("citations"), allowed, by_id)})
        head = raw.get("header_rows", 1)
        head = head if isinstance(head, int) and 0 <= head <= len(rows) else 1
        return {"kind": "table", "header_rows": head, "rows": rows} if rows else None
    text = _body(raw.get("text"), by_id)
    return {"kind": "paragraph", "text": text, **_checked(text, raw.get("citations"), allowed, by_id)} if text else None


def _shown(unit: dict[str, Any]) -> str:
    return unit["text"] if "text" in unit else " | ".join(unit["cells"])


def _ranges(unit: dict[str, Any], sid: str, by_id: dict[str, Any]) -> list[tuple[int, int]]:
    return [r for c in unit["citations"] if c.get("segment_id") == sid
            and (r := understand._source_range(_text_of(sid, by_id), c.get("quote") or "")) is not None]


def _drops_negation(unit: dict[str, Any], by_id: dict[str, Any]) -> bool:
    shown = normalize(_shown(unit))
    return any(not negation.held(text[a:b], shown) for sid in _cited(unit) for text in [_text_of(sid, by_id)]
               for r in _ranges(unit, sid, by_id) for a, b in negation.touched(text, *r))


def parse_window(text: str, window: dict[str, Any], by_id: dict[str, Any]) -> Optional[dict[str, Any]]:
    """{sections, key_points} of one window, every unit checked. None when the answer is not the asked shape."""
    data = _json(text)
    if data is None or not _shape_ok(data):
        return None
    allowed = set(window.get("segment_ids") or [])
    # The model saw only this window. The same words in an earlier chapter are not its source.
    by_id = {sid: seg for sid, seg in by_id.items() if sid in allowed}
    sections = []
    for raw in data["sections"]:
        blocks = [b for b in (_block(r, allowed, by_id) for r in raw.get("blocks") or []) if b]
        heading = _flat(raw.get("heading"), 120) or None
        if blocks:
            sections.append({"heading": heading, "continues": raw.get("continues") is True, "blocks": blocks})
    points = []
    for raw in data.get("key_points") or []:
        point = _flat(raw.get("text"), 400)
        if point:
            unit = {"text": point, **_checked(point, raw.get("citations"), allowed, by_id)}
            if unit["label"] == SUPPORTED and _drops_negation(unit, by_id):
                unit.update(label=INSUFFICIENT, reason=NEGATION_LOST)
            points.append(unit)
    return {"sections": sections, "key_points": points}


def _units(block: dict[str, Any]) -> list[dict[str, Any]]:
    return block.get("items") or block.get("rows") or ([block] if block.get("kind") == "paragraph" else [])


def _cited(block: dict[str, Any]) -> set[str]:
    return {str(c.get("segment_id")) for u in _units(block) or [block] for c in u.get("citations") or [] if c.get("segment_id")}


def _merge(windows: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for sections in windows:
        for i, section in enumerate(sections):
            if out and i == 0 and (section["continues"] or section["heading"] == out[-1]["heading"]):
                out[-1]["blocks"].extend(section["blocks"])
            else:
                out.append({"heading": section["heading"], "blocks": list(section["blocks"])})
    return out


def draft_counts(sections: list[dict[str, Any]]) -> dict[str, int]:
    """Headings, lists and tables of a draft, counted on its blocks."""
    headings, last = 0, None
    for section in sections:
        if section.get("heading") and section["heading"] != last:
            headings += 1
        last = section.get("heading")
    blocks = [b for s in sections for b in s.get("blocks") or []]
    lists = [b for b in blocks if b.get("kind") == "list" and b.get("items")]
    tables = [b for b in blocks if b.get("kind") == "table" and b.get("rows")]
    return {"headings": headings, "lists": len(lists), "list_items": sum(len(b["items"]) for b in lists),
            "tables": len(tables), "table_rows": sum(len(b["rows"]) for b in tables)}


def _most_cited_run(block: dict[str, Any], run_of: dict[str, int]) -> Optional[int]:
    """The heading run a block belongs to: the one most of its citations name. A tie goes to the earliest run."""
    votes = Counter(run_of[sid] for u in _units(block) for c in u.get("citations") or []
                    if (sid := str(c.get("segment_id"))) in run_of)
    return min(votes, key=lambda run: (-votes[run], run), default=None)


def _run_section(runs: list[tuple[Optional[str], list[Any]]], run: int) -> dict[str, Any]:
    heading = runs[run][0]
    return {"heading": heading, "heading_from": "source" if heading else None, "run": run, "blocks": []}


def _split_source_sections_by_run(sections: list[dict[str, Any]], runs: list[tuple[Optional[str], list[Any]]],
                                  run_of: dict[str, int]) -> list[dict[str, Any]]:
    """A section that carries a source heading keeps only the blocks of that run; the others go to their own run.
    Run sections come out in source order, with each editor section beside its old neighbour."""
    names = {_flat(heading, 120) for heading, _segments in runs if heading}
    by_run: dict[int, dict[str, Any]] = {}
    source_runs_by_section: list[list[int]] = []
    for section in sections:
        homes = [_most_cited_run(b, run_of) for b in section["blocks"]]
        run = next((h for h in homes if h is not None), None)
        if section["heading"] not in names or run is None:
            source_runs_by_section.append([])
            continue
        source_runs_by_section.append(
            [h for h in homes if h is not None and _flat(runs[h][0], 120) == section["heading"]] or [run])
        for block, home in zip(section["blocks"], homes):
            run = run if home is None else home
            by_run.setdefault(run, _run_section(runs, run))["blocks"].append(block)
    placed = [((run, 0), section) for run, section in by_run.items()]
    for i, section in enumerate(sections):
        if source_runs_by_section[i]:
            continue
        cited = {_most_cited_run(b, run_of) for b in section["blocks"]}
        previous = next((own for own in reversed(source_runs_by_section[:i]) if own), [])
        before = max([run for run in previous if run in cited] or previous, default=None)
        after = next((min(own) for own in source_runs_by_section[i + 1:] if own), None)
        if before is not None and after is not None and after < before and after in cited and before not in cited:
            placed.append(((after, -1), section))
        else:
            placed.append(((-1 if before is None else before, 1), section))
    return [section for _place, section in sorted(placed, key=lambda p: p[0])]


def keep_structure(sections: list[dict[str, Any]], segments: list[Any],
                   by_id: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(sections, carried). Gives the draft the headings, lists, tables and negations of its source back. What it
    puts in is a whole source segment; in an editor section, which has no one place in the source, a whole list."""
    src = structure.structure_counts(segments)
    runs = structure.heading_runs(segments)
    run_of = {str(_field(s, "id")): n for n, (_heading, members) in enumerate(runs) for s in members if _field(s, "id")}
    carried: list[dict[str, Any]] = []
    for section in sections:
        section["blocks"] = [part for b in section["blocks"] for part in _split_list(b)]
    sections = _split_source_sections_by_run(sections, runs, run_of)

    if draft_counts(sections)["headings"] < src["headings"]:
        groups: dict[Optional[int], list[dict[str, Any]]] = {}
        current: Optional[int] = None
        for block in (b for s in sections for b in s["blocks"]):
            home = _most_cited_run(block, run_of)
            current = current if home is None else home
            groups.setdefault(current, []).append(block)
        sections = [{"heading": None, "heading_from": None, "blocks": groups[None]}] if None in groups else []
        for n, (heading, members) in enumerate(runs):
            section = _run_section(runs, n)
            section["blocks"] = groups.get(n, [])
            if heading and not section["blocks"]:
                body = next((s for s in members if str(_field(s, "text") or "").strip() not in ("", heading)), None)
                section["blocks"] = _as_is_blocks(body) if body is not None else []
                carried.append({"kind": "heading", "heading": str(heading), "segment_id": _field(members[0], "id")})
            if heading or section["blocks"]:
                sections.append(section)

    order = {str(_field(s, "id")): n for n, s in enumerate(segments)}
    whole: set[str] = set()
    for seg in segments:
        sid = str(_field(seg, "id"))
        for kind, lines in structure.runs(_text_of(sid, by_id)):
            if _holds_list(sections, kind, lines, sid, by_id):
                continue
            if _section_for(sections, sid, runs, run_of).get("run") is not None:
                whole.add(sid)
            else:
                _put_list(sections, kind, lines, sid, order, by_id)
                carried.append({"kind": kind, "segment_id": sid})
    whole = _segments_to_show(sections, whole, run_of, order, by_id)
    for sid in whole:
        _section_for(sections, sid, runs, run_of, own=True)
    for section in sections:
        if section.get("run") is not None:
            section["blocks"] = _with_whole_segments(section, whole, run_of, order, by_id)
        else:
            section["blocks"] = [new for b in section["blocks"] for new in _map_units([b], lambda u: _editor_unit(u, b, whole, by_id))]
        section["blocks"] = _joined_lists(section["blocks"])
    carried += [{"kind": "segment", "segment_id": sid} for sid in sorted(whole, key=order.__getitem__)]
    return [s for s in sections if s["blocks"] or s.get("heading_from") == "source"], carried


def _joined_lists(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for block in blocks:
        if out and block.get("part_of") and block["part_of"] == out[-1].get("part_of"):
            out[-1] = {**block, "items": out[-1]["items"] + block["items"]}
        else:
            out.append(block)
    return out


def _map_units(blocks: list[dict[str, Any]], change: Callable[[dict[str, Any]], Optional[dict[str, Any]]]) -> list[dict[str, Any]]:
    """The blocks with each unit changed, or left out when `change` gives None."""
    out = []
    for block in blocks:
        new = [change(u) for u in _units(block)]
        if not (kept := [u for u in new if u is not None]):
            continue
        if block["kind"] == "table":
            out.append({**block, "header_rows": sum(u is not None for u in new[:block["header_rows"]]), "rows": kept})
        else:
            out.append({**block, "items": kept} if block["kind"] == "list" else kept[0])
    return out


def _replaced(unit: dict[str, Any], whole: set[str], by_id: dict[str, Any], source: Optional[str] = None) -> Optional[dict[str, Any]]:
    """What stays of a unit when `source`, or else all it cites, goes into the draft: nothing, unless the unit failed
    its check or holds words of a segment that neither the source nor the draft has whole."""
    if unit["label"] != SUPPORTED:
        return unit
    source = normalize("\n".join(_text_of(sid, by_id) for sid in _cited(unit)) if source is None else source)
    document = [understand._located(_text_of(sid, by_id))[0] for sid in by_id if sid not in whole]
    if not any(len(c) >= _OWN_WORDS and c not in source and any(c in text for text in document)
               for c in map(normalize, negation.CLAUSE.split(_shown(unit)))):
        return None
    return {**unit, "label": INSUFFICIENT, "reason": CONTENT_ELSEWHERE}


def _editor_unit(unit: dict[str, Any], block: dict[str, Any], whole: set[str], by_id: dict[str, Any]) -> Optional[dict[str, Any]]:
    if _cited(block) <= whole and block["kind"] != "paragraph":
        return _replaced(unit, whole, by_id)
    if unit["label"] != SUPPORTED or not _drops_negation(unit, by_id):
        return unit
    return _replaced(unit, whole, by_id) if _cited(unit) <= whole else {**unit, "label": INSUFFICIENT, "reason": NEGATION_LOST}


def _shown_by_segment(sections: list[dict[str, Any]]) -> dict[str, list[str]]:
    shown: dict[str, list[str]] = {}
    for section in sections:
        for unit in (u for b in section["blocks"] for u in _units(b)):
            for sid in _cited(unit):
                shown.setdefault(sid, [normalize(section.get("heading") or "")]).append(normalize(_shown(unit)))
    return shown


def _lost_sentences(text: str, shown: list[str]) -> list[tuple[int, int]]:
    return [(a, b) for a, b in negation.sentences(text) if not any(negation.held(text[a:b], flat) for flat in shown or [""])]


def _negated(blocks: list[dict[str, Any]], by_id: dict[str, Any]) -> set[str]:
    return {sid for sid in set().union(*map(_cited, blocks)) if negation.count(_text_of(sid, by_id))}


def _segments_to_show(sections: list[dict[str, Any]], whole: set[str], run_of: dict[str, int], order: dict[str, int],
                      by_id: dict[str, Any]) -> set[str]:
    """`whole`, plus the segments that lost a negation, plus those of a unit that cites or stands around one of these."""
    shown = _shown_by_segment(sections)
    blocks = [b for s in sections if s.get("run") is not None for b in s["blocks"]]
    whole |= {sid for sid in set().union(*map(_cited, blocks)) if _lost_sentences(_text_of(sid, by_id), shown[sid])}
    steps: dict[int, set[str]] = {}
    for block in (b for b in blocks if b.get("ordered") and "part_of" in b):
        steps.setdefault(block["part_of"], set()).update(_cited(block))
    negated = _negated(blocks, by_id)
    groups = [(ids, True) for ids in steps.values()]
    groups += [(_cited(b if b["kind"] == "table" else u), u["label"] == SUPPORTED) for b in blocks for u in _units(b)]

    def encloses(ids: set[str]) -> bool:
        return any(min(at) < order[sid] < max(at) for sid in (whole | negated) - ids
                   if (at := [order[i] for i in ids if run_of[i] == run_of[sid]]))

    while more := set().union(*(ids for ids, passed in groups if passed and ids & whole or encloses(ids))) - whole:
        whole |= more
    return whole


def _with_whole_segments(section: dict[str, Any], whole: set[str], run_of: dict[str, int], order: dict[str, int],
                         by_id: dict[str, Any]) -> list[dict[str, Any]]:
    """The blocks of a chapter in the order of the last segment each cites, with the whole segments among them."""
    blocks, at, keys = section["blocks"], -1, []
    fixed = whole | _negated(blocks, by_id)
    for block in blocks:
        at = max((order[sid] for sid in _cited(_units(block)[-1]) if run_of.get(sid) == section["run"]), default=at)
        keys.append(at)
    for i in range(len(blocks) - 2, -1, -1):
        if (blocks[i]["kind"] == "paragraph" and blocks[i + 1]["kind"] != "paragraph" and keys[i] < keys[i + 1]
                and _LEAD_IN.search(blocks[i]["text"])
                and not any(run_of[sid] == section["run"] and keys[i] < order[sid] < keys[i + 1] for sid in fixed)):
            keys[i] = keys[i + 1]
    placed = [(min([key, *(order[sid] for sid in _cited(b) & whole)]), 0, b)
              for key, block in zip(keys, blocks) for b in _map_units([block], lambda u: _replaced(u, whole, by_id) if _cited(u) & whole else u)]
    placed += [(order[sid], 1, b) for sid in whole if run_of[sid] == section["run"] for b in _as_is_blocks(by_id[sid], whole=True)]
    return [block for _at, _whole, block in sorted(placed, key=lambda p: p[:2])]


def _flat_lines(text: str) -> list[str]:
    return [flat for line in text.split("\n") if (flat := normalize(_ITEM_MARK.sub("", line, count=1)))]


def _line_spans(text: str, lines: list[str]) -> list[tuple[int, int]]:
    spans, at = [], 0
    for line in lines:
        start = text.index(line, at)
        at = start + len(line)
        if not structure.TABLE_SEP.match(line):
            spans.append((start, at))
    return spans


def _holds_list(sections: list[dict[str, Any]], kind: str, lines: list[str], sid: str, by_id: dict[str, Any]) -> bool:
    """One block has every line in order: word for word, or as a list or table with a unit that cites each line. A
    numbered title line is held by the section heading it starts with."""
    spans = _line_spans(_text_of(sid, by_id), lines)
    want = [flat for line in lines if not structure.TABLE_SEP.match(line) for flat in _flat_lines(line)]
    marked = normalize("".join(lines))
    for section in sections:
        name = "".join(_flat_lines(section.get("heading") or ""))
        for block in section["blocks"]:
            if sid not in _cited(block):
                continue
            if len(want) == 1 and name and want[0].startswith(name):
                return True
            text = "\n".join(_shown(u) for u in _units(block))
            have = _flat_lines(text)
            if (any(have[i:i + len(want)] == want for i in range(len(have)))
                    or len(want) > 1 and ("".join(want) in "".join(have) or marked in normalize(text))):
                return True
            left = iter(spans)
            line = next(left, None)
            for unit in _units(block) if block["kind"] == kind else []:
                if line and any(a < line[1] and b > line[0] for a, b in _ranges(unit, sid, by_id)):
                    line = next(left, None)
            if line is None:
                return True
    return False


def _put_list(sections: list[dict[str, Any]], kind: str, lines: list[str], sid: str, order: dict[str, int],
              by_id: dict[str, Any]) -> None:
    """Put a whole source list into the editor sections, in place of the units made from it."""
    text = _text_of(sid, by_id)
    spans = _line_spans(text, lines)
    start, end = spans[0][0], spans[-1][1]
    only = text.strip() == text[start:end].strip()

    def left(unit: dict[str, Any]) -> Optional[dict[str, Any]]:
        inside = _cited(unit) == {sid} and all(a >= start and b <= end for a, b in _ranges(unit, sid, by_id))
        return _replaced(unit, set(), by_id, "\n".join(lines)) if inside else unit

    spots = [(min((order[s], min(_ranges(u, s, by_id), default=(0, 0))[0]) for u in _units(block) for s in _cited(u)), i, j)
             for i, section in enumerate(sections) if section.get("run") is None
             for j, block in enumerate(section["blocks"]) if _cited(block)]
    before = [spot for spot in spots if spot[0] < (order[sid], start)]
    _at, i, j = max(before) if before else min(spots)
    copy = _as_is_blocks({"id": sid, "text": "\n".join(lines)}, whole=True)
    sections[i]["blocks"][j + bool(before):j + bool(before)] = copy
    for section in sections:
        section["blocks"] = [new for b in section["blocks"]
                             for new in (_map_units([b], left) if b not in copy and (only or b["kind"] == kind) else [b])]


def _split_list(block: dict[str, Any]) -> list[dict[str, Any]]:
    if block.get("kind") != "list":
        return [block]
    out: list[dict[str, Any]] = []
    last: Any = object()
    for item in block["items"]:
        first = next((c.get("segment_id") for c in item.get("citations") or [] if c.get("segment_id")), None)
        if first != last and not (first is None and out):
            out.append({**block, "items": [], "part_of": id(block)})
        out[-1]["items"].append(item)
        last = first if first is not None else last
    return out


def _section_for(sections: list[dict[str, Any]], sid: str, runs: list[tuple[Optional[str], list[Any]]],
                 run_of: dict[str, int], *, own: bool = False) -> dict[str, Any]:
    run = run_of[sid]
    for section in sections:
        if section.get("run") == run:
            return section
    ids = [str(_field(s, "id")) for s in runs[run][1]]
    at = ids.index(sid)
    for _distance, near in [] if own else sorted((abs(i - at), i) for i in range(len(ids))):
        for section in sections:
            if section.get("run") is None and any(ids[near] in _cited(b) for b in section["blocks"]):
                return section
    before = [i for i, s in enumerate(sections) for b in s["blocks"]
              if (home := _most_cited_run(b, run_of)) is not None and home < run]
    section = _run_section(runs, run)
    later = next((i for i, s in enumerate(sections) if s.get("run", -1) > run), len(sections))
    sections.insert(min(max(before, default=-1) + 1, later), section)
    return section


def _pick_points_across_windows(per_window: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """One supported point per window per round. With more windows than room, evenly spaced ones, first to last."""
    picked: list[dict[str, Any]] = []
    queues = [[p for p in points if p["label"] == SUPPORTED] for points in per_window]
    while (room := MAX_KEY_POINTS - len(picked)) and (left := [q for q in queues if q]):
        if len(left) > room:
            left = [left[round(i * (len(left) - 1) / max(room - 1, 1))] for i in range(room)]
        picked += [queue.pop(0) for queue in left]
    return picked


def _points_from_body(picked: list[dict[str, Any]], sections: list[dict[str, Any]], by_id: dict[str, Any]) -> list[dict[str, Any]]:
    """`picked`, filled up to MIN_KEY_POINTS with the longest passing sentence of each even stretch of the body."""
    if len(picked) >= MIN_KEY_POINTS:
        return picked
    used = set().union(*map(_cited, picked))
    units = [{**u, "text": _shown(u), "sentence": b["kind"] == "paragraph" and re.search(r"[。.]$", u["text"])
              and not _LEAD_IN.search(u["text"]) and len(negation.sentences(u["text"])) == 1}
             for s in sections for b in s["blocks"] for u in _units(b)
             if u["label"] == SUPPORTED and "\n" not in _shown(u) and len(_shown(u)) <= _POINT_CHARS
             and not _cited(u) & used and not _drops_negation(u, by_id)]
    units = [u for u in units if u["sentence"]] or units
    room = min(MIN_KEY_POINTS - len(picked), len(units))
    stretches = [units[i * len(units) // room:(i + 1) * len(units) // room] for i in range(room)]
    order = {sid: n for n, sid in enumerate(by_id)}
    return sorted([*picked, *(max(stretch, key=lambda u: len(u["text"])) for stretch in stretches)],
                  key=lambda p: min(order[sid] for sid in _cited(p)))


def _heading_check(section: dict[str, Any], source_headings: set[str]) -> None:
    heading = section.get("heading")
    section.setdefault("heading_from", "source" if heading in source_headings else ("editor" if heading else None))
    if section["heading_from"] != "editor":
        return
    quotes = " ".join(str(c.get("quote") or "") for b in section["blocks"] for u in _units(b)
                      for c in u.get("citations") or [] if c.get("ok"))
    absent = [t for t in numbers.tokens(heading) if t not in numbers.tokens(quotes)]
    if absent:
        section["label"], section["reason"] = INSUFFICIENT, f"figures not in the source text: {', '.join(absent[:5])}"


def _assemble(points: list[dict[str, Any]], sections: list[dict[str, Any]], by_id: dict[str, Any],
              source_id: str) -> dict[str, Any]:
    refs: list[dict[str, Any]] = []
    key_to_n: dict[tuple[str, str], int] = {}
    cited: set[str] = set()

    def unit(raw: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
        nums: list[int] = []
        for cite in raw.get("citations") or []:
            sid = str(cite.get("segment_id") or "")
            quote = str(cite.get("quote") or "")
            if not sid:
                continue
            key = (sid, quote)
            if key not in key_to_n:
                key_to_n[key] = len(refs) + 1
                seg = by_id.get(sid)
                refs.append({
                    "n": key_to_n[key],
                    "source_id": source_id,
                    "segment_id": sid,
                    "text": _safe_text(_field(seg, "text") if seg is not None else quote)[:800],
                    "page": _field(seg, "page") if seg is not None else cite.get("page"),
                    "heading": _safe_text(_field(seg, "heading")) or None if seg is not None else cite.get("chapter"),
                    "quote": quote or None,
                    "ok": bool(cite.get("ok")),
                    "reason": cite.get("reason"),
                })
            if key_to_n[key] not in nums:
                nums.append(key_to_n[key])
            cited.add(sid)
        bad = raw.get("label") == INSUFFICIENT or not nums
        return {**fields, "citations": nums, "label": "INSUFFICIENT" if bad else "ok",
                "reason": (raw.get("reason") or "no supporting quote given") if bad else None}

    key_points = [unit(p, {"text": p["text"]}) for p in points]
    out_sections = []
    for section in sections:
        blocks = []
        for block in section["blocks"]:
            if block["kind"] == "list":
                blocks.append({"kind": "list", "ordered": block["ordered"],
                               "items": [unit(i, {"text": i["text"]}) for i in block["items"]]})
            elif block["kind"] == "table":
                blocks.append({"kind": "table", "header_rows": block["header_rows"],
                               "rows": [unit(r, {"cells": r["cells"]}) for r in block["rows"]]})
            else:
                done = unit(block, {"kind": "paragraph"})
                marks = "".join(f"[{n}]" for n in done["citations"]) or "[?]"
                blocks.append({"kind": "paragraph", "text": f"{block['text']} {marks}", **done})
        out = {"heading": section.get("heading"), "heading_from": section.get("heading_from"), "blocks": blocks}
        if section.get("label"):
            out.update(label=section["label"], reason=section.get("reason"))
        out_sections.append(out)

    omitted = []
    shown = _shown_by_segment(sections)
    for sid, seg in by_id.items():
        text = _safe_text(_field(seg, "text") or "").strip()
        if sid in cited:
            text = "\n".join(text[a:b] for a, b in _lost_sentences(text, shown.get(sid, [])))
        if not text or text == _field(seg, "heading"):
            continue
        omitted.append({
            "segment_id": sid,
            "text": text[:800],
            "page": _field(seg, "page") if isinstance(_field(seg, "page"), int) else None,
            "heading": _safe_text(_field(seg, "heading")) or None,
        })
    return {"key_points": key_points, "sections": out_sections, "references": refs, "omitted": omitted}


def chain_for(router: Any, provider: Optional[str]) -> list[str]:
    from sai.models.provider_chain import provider_chain

    if not provider:
        return []
    return provider_chain(router, provider, Capability.FAST.value)


def preview(library: Any, router: Any, route: tuple[Optional[str], Optional[str]],
            source_id: str, *, override: bool = False) -> dict[str, Any]:
    """What a refine would do. On a gate hit without override: mode skipped, calls 0, the rule and the outline;
    `override_calls` is the call count 「仍要提煉」 would make."""
    page = library.page(source_id)
    if page is None:
        return {"ok": False, "error": "not_found"}
    segments = list(library.segments(source_id))
    parts = understand.windows(segments)
    provider, model = route
    chain = chain_for(router, provider) if router is not None else ([model] if model else [])
    gate = None if override else structure.skipped(segments)
    shown = {
        "ok": provider is not None and bool(parts),
        "error": None if provider and parts else ("no_text" if not parts else "no_model"),
        "purpose": PURPOSE,
        "provider": provider,
        "model": model,
        "chain": chain,
        "source_id": source_id,
        "title": page.get("title"),
        "content_hash": page.get("content_hash"),
        "windows": len(parts),
        "chars": sum(len(p["text"]) for p in parts),
        "calls": len(parts) + MAX_EXTRA_CALLS_PER_RUN if parts else 0,
        "mode": "rebuild",
        "override": override,
        "scope": scope(source_id, page.get("content_hash")),
        "sources": [{"id": source_id, "content_hash": page.get("content_hash")}],
    }
    if gate is not None:
        shown.update(ok=True, error=None, mode="skipped", calls=0, override_calls=shown["calls"],
                     reason=gate["reason"], rule=gate["rule"], outline=gate["outline"])
    return shown


def _call(router: Any, system: str, prompt: str, provider: str, models: list[str],
          charge: Callable[[], Optional[str]], lost_calls: Any) -> tuple[Any, list[dict[str, Any]], Optional[str]]:
    from sai.models.provider_chain import walk_json

    metadata: dict[str, Any] = {"purpose": PURPOSE, "lost_calls": lost_calls}
    if understand.thinking_off(provider, models[0] if models else None, router):
        metadata["extra_body"] = {"enable_thinking": False}
    request = ModelRequest(
        prompt=prompt, system=system, capability=Capability.FAST.value, temperature=0,
        max_tokens=MAX_OUTPUT_TOKENS, metadata=metadata,
    )
    response, attempts, stop, _parsed = walk_json(
        router, request, provider=provider, models=models or [None], task_type=PURPOSE,
        parse_fn=lambda text: text if answer_ok(text) else None, charge=charge,
    )
    return response, attempts, stop


def _new_id(source_id: str, content_hash: Any) -> str:
    return "ref_" + _digest(f"{source_id}\n{content_hash}\n{_now()}")


def extract(library: Any, router: Any, source_id: str, *, provider: str,
            models: list[str], force: bool = False, override: bool = False) -> dict[str, Any]:
    if not override:
        page = library.page(source_id)
        if page is None:
            return {"ok": False, "error": "not_found"}
        gate = structure.skipped(list(library.segments(source_id)))
        if gate is not None:
            kept = mark_as_is(library, source_id)
            content_hash = page.get("content_hash")
            return {**gate, "ok": True, "source_id": source_id, "content_hash": content_hash,
                    "pipeline": AS_IS_PIPELINE, "sources": [{"id": source_id, "content_hash": content_hash}],
                    "refined_id": kept.get("id") if kept.get("ok") else kept.get("refined_id")}
    guard = (str(store_file(library)), source_id)
    with _RUNNING_LOCK:
        if guard in _RUNNING:
            return {"ok": False, "error": "already_running", "source_id": source_id}
        _RUNNING.add(guard)
    try:
        return _extract(library, router, source_id, provider=provider, models=models, force=force,
                        override=override)
    finally:
        with _RUNNING_LOCK:
            _RUNNING.discard(guard)


def _answer_row(key: dict[str, Any], phase: str, part: dict[str, Any], response: Any,
                attempts: list[dict[str, Any]], bad: bool) -> dict[str, Any]:
    text = getattr(response, "text", "") or ""
    row = {
        "type": "answer", **key, "phase": phase, "hash": part["hash"], "text": text,
        "usage": getattr(response, "usage", None),
        "latency_ms": getattr(response, "latency_ms", None),
        "answered_model": getattr(response, "model", None),
        "attempts": attempts, "at": _now(),
    }
    if bad:
        row["bad"] = True
        if not _encodable(text):
            row["text"] = text.encode("utf-8", "backslashreplace").decode("utf-8")
    return row


def _extract(library: Any, router: Any, source_id: str, *, provider: str,
             models: list[str], force: bool, override: bool) -> dict[str, Any]:
    from sai.models.provider_chain import NOT_JSON
    from sai.models.route_health import PASSING_FAILURES, LostCalls

    page = library.page(source_id)
    if page is None:
        return {"ok": False, "error": "not_found"}
    segments = list(library.segments(source_id))
    content_hash = page.get("content_hash")
    by_id = {str(_field(s, "id")): s for s in segments if _field(s, "id")}
    parts = understand.windows(segments)
    if not parts:
        return {"ok": False, "error": "no_text"}
    key = {
        "source_id": source_id, "content_hash": content_hash, "pipeline": PIPELINE_VERSION,
        "provider": provider,
    }
    cached = {} if force else {
        (r.get("phase"), r.get("hash")): r for r in _rows(library)
        if r.get("type") == "answer" and not r.get("bad") and all(r.get(k) == v for k, v in key.items())
    }
    calls: list[dict[str, Any]] = []
    answers: dict[int, dict[str, Any]] = {}
    lost: list[dict[str, Any]] = []
    answered_model: Optional[str] = None
    max_points = max(MIN_KEY_POINTS, math.ceil(MAX_KEY_POINTS / len(parts)))
    system = system_prompt(max_points)
    spare = MAX_EXTRA_CALLS_PER_RUN
    lost_calls = LostCalls()

    def charge() -> Optional[str]:
        nonlocal spare
        if spare <= 0:
            return "calls_used_up"
        spare -= 1
        return None

    def ask(part: dict[str, Any]) -> None:
        nonlocal answered_model
        phase = f"window:{part['index']}"
        hit = cached.get((phase, part["hash"]))
        if hit is not None and answer_ok(hit.get("text") or ""):
            text = hit["text"]
            calls.append({"phase": phase, "cached": True, "usage": hit.get("usage"),
                          "latency_ms": hit.get("latency_ms"), "answered_model": hit.get("answered_model")})
            answered_model = hit.get("answered_model") or answered_model
        else:
            prompt = (
                f"PART {part['index'] + 1} OF {len(parts)}\n"
                "Refine the following part. Cite every key point, paragraph, list item and table row.\n\n"
                + fence("DOCUMENT", part["text"])
            )
            try:
                response, attempts, stop = _call(router, system, prompt, provider, models, charge, lost_calls)
            except Exception as exc:
                calls.append({"phase": phase, "cached": False, "error": type(exc).__name__})
                return
            if stop == NOT_JSON and response is not None:
                _append(library, _answer_row(key, phase, part, response, attempts, bad=True))
            if stop or response is None or getattr(response, "status", "ok") != "ok":
                calls.append({"phase": phase, "cached": False, "error": stop or "provider_error",
                              "attempts": attempts, "usage": getattr(response, "usage", None),
                              "latency_ms": getattr(response, "latency_ms", None)})
                if not stop and getattr(response, "error_code", None) in PASSING_FAILURES:
                    lost.append(part)
                return
            if getattr(response, "provider", provider) != provider:
                calls.append({"phase": phase, "cached": False, "error": "provider_mismatch"})
                return
            text = getattr(response, "text", "") or ""
            good = answer_ok(text)
            row = _answer_row(key, phase, part, response, attempts, bad=not good)
            _append(library, row)
            calls.append({"phase": phase, "cached": False, "usage": row.get("usage"),
                          "latency_ms": row.get("latency_ms"), "answered_model": row.get("answered_model"),
                          "bad": not good})
            answered_model = row.get("answered_model") or answered_model
        parsed = parse_window(text, part, by_id)
        if parsed is not None:
            answers[part["index"]] = parsed

    for part in parts:
        ask(part)
    lost_calls.resending = True
    for part in list(lost):
        if charge() is None:
            ask(part)
    failed = [part["index"] for part in parts if part["index"] not in answers]
    per_window = [answers[i]["sections"] for i in sorted(answers)]
    points = [answers[i]["key_points"][:max_points] for i in sorted(answers)]

    sections, carried = keep_structure(_merge(per_window), segments, by_id) if per_window else ([], [])
    source_headings = {str(_field(s, "heading")) for s in segments if _field(s, "heading")}
    for section in sections:
        _heading_check(section, source_headings)
    key_points = _points_from_body(_pick_points_across_windows(points), sections, by_id)
    assembled = _assemble(key_points, sections, by_id, source_id)
    src = structure.structure_counts(segments)
    units = [p for p in assembled["key_points"]] + [u for s in assembled["sections"] for b in s["blocks"] for u in _units(b)]
    status = "SUCCEEDED" if not failed else ("PARTIAL" if sections else "FAILED")
    result = {
        "v": 2,
        "id": _new_id(source_id, content_hash),
        "sources": [{"id": source_id, "content_hash": content_hash}],
        "source_id": source_id,
        "content_hash": content_hash,
        "pipeline": PIPELINE_VERSION,
        "provider": provider,
        "model": answered_model or (models[0] if models else None),
        "chain": list(models),
        "at": _now(),
        "status": status,
        "ok": status != "FAILED",
        "error": None if not failed else "windows_failed",
        "partial": bool(failed),
        "windows_failed": failed,
        "mode": "rebuild",
        "override": override,
        "structure": {
            "source": {**src, "sections_per_1k": structure.sections_per_1k(src),
                       "clear_structure": structure.has_clear_structure(segments)},
            "draft": draft_counts(assembled["sections"]),
        },
        "carried": carried,
        "key_points": assembled["key_points"],
        "body": {"sections": assembled["sections"]},
        "editor_notes": {"status": "empty"},
        "references": assembled["references"],
        "omitted": assembled["omitted"],
        "counts": {
            "windows": len(parts),
            "windows_failed": len(failed),
            "sections": len(assembled["sections"]),
            "blocks": sum(len(s["blocks"]) for s in assembled["sections"]),
            "units": len(units),
            "key_points": len(assembled["key_points"]),
            "references": len(assembled["references"]),
            "omitted": len(assembled["omitted"]),
            "carried": len(carried),
            "insufficient": sum(1 for u in units if u.get("label") == "INSUFFICIENT"),
        },
        "calls": calls,
    }
    with _MARK_LOCK:
        _append(library, {"type": "result", "source_id": source_id, "content_hash": content_hash,
                          "pipeline": PIPELINE_VERSION, "provider": provider, "at": result["at"],
                          "result": result})
    return {**result, "stale": False, "stale_reason": None}


def _has_body(result: dict[str, Any]) -> bool:
    body = result.get("body") or {}
    return bool(body.get("sections") or body.get("paragraphs"))


def _results(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        if row.get("type") == "tombstone" and row.get("refined_id"):
            gone = str(row.get("source_id") or "")
            hit = max((i for i, (_, r) in enumerate(out) if r.get("id") == row["refined_id"]), default=-1)
            out = [(sid, r) for i, (sid, r) in enumerate(out)
                   if r.get("id") != row["refined_id"] and not (gone and sid == gone and i < hit)]
        elif row.get("type") == "result" and isinstance(row.get("result"), dict):
            out.append((str(row.get("source_id") or ""), row["result"]))
    return [{"source_id": sid, "result": r} for sid, r in out]


def _stale_reason(library: Any, source_id: str, result: dict[str, Any]) -> Optional[str]:
    if result.get("pipeline") != (AS_IS_PIPELINE if result.get("mode") == AS_IS else PIPELINE_VERSION):
        return "pipeline_changed"
    return "source_changed" if result.get("content_hash") != library.content_hash(source_id) else None


def saved(library: Any, source_id: str) -> Optional[dict[str, Any]]:
    return _saved(library, source_id, _results(_rows(library)))


def _saved(library: Any, source_id: str, results: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    latest = None
    newer_failed = None
    for row in results:
        if row["source_id"] != source_id:
            continue
        result = row["result"]
        if _has_body(result):
            latest, newer_failed = result, None
        else:
            newer_failed = {"at": result.get("at"), "error": result.get("error")}
    if latest is None:
        return None
    reason = _stale_reason(library, source_id, latest)
    return {**latest, "stale": reason is not None, "stale_reason": reason, "newer_failed": newer_failed}


def by_id(library: Any, refined_id: str) -> Optional[dict[str, Any]]:
    found = None
    for row in _results(_rows(library)):
        if row["result"].get("id") == refined_id:
            found = row["result"]
    if found is None:
        return None
    source_id = str((found.get("sources") or [{}])[0].get("id") or found.get("source_id") or "")
    reason = _stale_reason(library, source_id, found)
    return {**found, "stale": reason is not None, "stale_reason": reason}


def source_flags(library: Any, source_ids: list[str]) -> dict[str, Optional[dict[str, Any]]]:
    return _flags(library, source_ids, _results(_rows(library)))


def _flags(library: Any, source_ids: list[str], results: list[dict[str, Any]]) -> dict[str, Optional[dict[str, Any]]]:
    out: dict[str, Optional[dict[str, Any]]] = {}
    for sid in source_ids:
        got = _saved(library, sid, results)
        if got is None:
            out[sid] = None
        else:
            out[sid] = {"id": got.get("id"), "stale": bool(got.get("stale")), "status": got.get("status"),
                        "as_is": got.get("mode") == AS_IS}
    return out


def _as_is_blocks(seg: Any, *, whole: bool = False) -> list[dict[str, Any]]:
    """The blocks of one segment, word for word. `whole` keeps its line breaks and indentation too."""
    sid = str(_field(seg, "id"))
    text = str(_field(seg, "text") or "")
    heading = _field(seg, "heading")
    page = _field(seg, "page")
    cite_base = {"segment_id": sid, "page": page if isinstance(page, int) else None,
                 "chapter": _safe_text(heading) or None, "ok": True, "reason": None, "verbatim": True}

    def unit(body: str) -> dict[str, Any]:
        return {"citations": [{**cite_base, "quote": _safe_text(body)[:400]}], "label": SUPPORTED, "reason": None}

    lines = text.split("\n")
    blocks: list[dict[str, Any]] = []
    para: list[str] = []

    def flush() -> None:
        body = "\n".join(ln.rstrip() for ln in para) if whole else " ".join(" ".join(para).split())
        if body and body.strip() != heading:
            blocks.append({"kind": "paragraph", "text": body, **unit(body)})
        para.clear()

    def prose(chunk: list[str]) -> None:
        for line in chunk:
            if line.strip():
                para.append(line)
            else:
                flush()
        flush()

    def is_text(first: int, end: int) -> bool:
        """The list belongs to the text around it (YAML), or the page, which numbers from 1, would change its numbers."""
        base = structure._indent(lines[first])
        marks = [m[1] for ln in lines[first:end] if structure._indent(ln) <= base and (m := _ITEM_MARK.match(ln))]
        after = lines[end] if end < len(lines) else ""
        return bool(base and first and lines[first - 1].strip() or after.strip() and structure._indent(after)
                    or marks[0] and marks != [str(n) for n in range(1, len(marks) + 1)])

    at = 0
    for kind, first, end in structure.run_spans(text):
        if whole and kind == "list" and is_text(first, end):
            continue
        prose(lines[at:first])
        if kind == "code":
            body = "\n".join(lines[first:end]).strip()
            blocks.append({"kind": "paragraph", "text": body, **unit(body)})
            at = end
            continue
        run = [ln for ln in lines[first:end] if ln.strip()]
        if kind == "list":
            items: list[dict[str, Any]] = []
            base = structure._indent(run[0])
            for line in run:
                if items and structure._indent(line) > base:
                    body = items[-1]["text"] + "\n" + (line[base:].rstrip() if whole else " ".join(line.split()))
                else:
                    body = " ".join(_ITEM_MARK.sub("", line, count=1).split())
                    items.append({})
                items[-1] = {"text": body, **unit(body)}
            blocks.append({"kind": "list", "ordered": bool((_ITEM_MARK.match(run[0]) or [None, None])[1]),
                           "items": items})
        else:
            cells_of = [[" ".join(c.split()) for c in ln.strip().strip("|").split("|")]
                        for ln in run if not structure.TABLE_SEP.match(ln)]
            blocks.append({"kind": "table",
                           "header_rows": 1 if len(run) > 1 and structure.TABLE_SEP.match(run[1]) else 0,
                           "rows": [{"cells": cells, **unit(" | ".join(cells))} for cells in cells_of]})
        at = end
    prose(lines[at:])
    return blocks


def as_is_sections(segments: list[Any]) -> list[dict[str, Any]]:
    """The source as it is, in the refine/2 shape: one section per source heading, blocks verbatim."""
    sections: list[dict[str, Any]] = []
    for seg in segments:
        heading = _field(seg, "heading") or None
        blocks = _as_is_blocks(seg)
        if sections and sections[-1]["heading"] == heading:
            sections[-1]["blocks"].extend(blocks)
        else:
            sections.append({"heading": heading, "heading_from": "source" if heading else None, "blocks": blocks})
    return [s for s in sections if s["blocks"]]


def mark_as_is(library: Any, source_id: str) -> dict[str, Any]:
    """「不需提煉」: the source becomes its own refined document, as it is. No model is called.

    Refused when the source already has a valid refined document; marking an as-is source again returns the
    draft it has. The stored row has the refine/2 shape, so it reads, counts and goes stale like any draft."""
    with _MARK_LOCK:
        return _mark_as_is(library, source_id)


def _mark_as_is(library: Any, source_id: str) -> dict[str, Any]:
    page = library.page(source_id)
    if page is None:
        return {"ok": False, "error": "not_found", "source_id": source_id}
    current = saved(library, source_id)
    if current is not None and not current.get("stale"):
        if current.get("mode") == AS_IS:
            return {**current, "ok": True}
        return {"ok": False, "error": "has_refined", "source_id": source_id, "refined_id": current.get("id")}
    return _write_as_is(library, source_id, page.get("content_hash"), list(library.segments(source_id)))


def _write_as_is(library: Any, source_id: str, content_hash: Any, segments: list[Any]) -> dict[str, Any]:
    result = _as_is_result(source_id, content_hash, segments)
    return _append_as_is(library, result) if result["ok"] else result


def _append_as_is(library: Any, result: dict[str, Any]) -> dict[str, Any]:
    _append(library, {"type": "result", "source_id": result["source_id"], "content_hash": result["content_hash"],
                      "pipeline": AS_IS_PIPELINE, "provider": None, "at": result["at"], "result": result})
    return {**result, "stale": False, "stale_reason": None}


def _as_is_result(source_id: str, content_hash: Any, segments: list[Any]) -> dict[str, Any]:
    by_seg = {str(_field(s, "id")): s for s in segments if _field(s, "id")}
    assembled = _assemble([], as_is_sections(segments), by_seg, source_id)
    if not assembled["sections"]:
        return {"ok": False, "error": "no_text", "source_id": source_id}
    src = structure.structure_counts(segments)
    units = [u for s in assembled["sections"] for b in s["blocks"] for u in _units(b)]
    return {
        "v": 2,
        "id": _new_id(source_id, f"{content_hash}\n{AS_IS}"),
        "sources": [{"id": source_id, "content_hash": content_hash}],
        "source_id": source_id,
        "content_hash": content_hash,
        "pipeline": AS_IS_PIPELINE,
        "provider": None,
        "model": None,
        "chain": [],
        "at": _now(),
        "status": "SUCCEEDED",
        "ok": True,
        "error": None,
        "partial": False,
        "windows_failed": [],
        "mode": AS_IS,
        "override": False,
        "structure": {"source": {**src, "sections_per_1k": structure.sections_per_1k(src),
                                 "clear_structure": structure.has_clear_structure(segments)},
                      "draft": draft_counts(assembled["sections"])},
        "carried": [],
        "key_points": [],
        "body": {"sections": assembled["sections"]},
        "editor_notes": {"status": "empty"},
        "references": assembled["references"],
        "omitted": assembled["omitted"],
        "counts": {"windows": 0, "windows_failed": 0, "sections": len(assembled["sections"]),
                   "blocks": sum(len(s["blocks"]) for s in assembled["sections"]), "units": len(units),
                   "key_points": 0, "references": len(assembled["references"]),
                   "omitted": len(assembled["omitted"]), "carried": 0, "insufficient": 0},
        "calls": [],
    }


def mark_many(library: Any, source_ids: list[str]) -> dict[str, Any]:
    """「不需提煉」 for several sources (a whole region). A source with a valid refined document keeps it."""
    out: dict[str, Any] = {}
    for sid in dict.fromkeys(str(s) for s in source_ids if s):
        got = mark_as_is(library, sid)
        out[sid] = {"ok": bool(got.get("ok")), "id": got.get("id") if got.get("ok") else got.get("refined_id"),
                    "error": None if got.get("ok") else got.get("error")}
    return {"ok": True, "marked": sum(1 for r in out.values() if r["ok"]), "sources": out}


def delete(library: Any, refined_id: str) -> dict[str, Any]:
    """Hide one refined document with an appended tombstone row. Earlier rows stay byte for byte.

    Also the undo of 「不需提煉」. The tombstone hides every earlier draft of the same source too: after a delete
    the source has no refined document, never an older one back."""
    found = by_id(library, refined_id)
    if found is None:
        return {"ok": False, "error": "not_found", "refined_id": refined_id}
    source_id = str((found.get("sources") or [{}])[0].get("id") or found.get("source_id") or "")
    _append(library, {"type": "tombstone", "v": 1, "refined_id": refined_id, "source_id": source_id,
                      "as_is": found.get("mode") == AS_IS, "at": _now()})
    return {"ok": True, "refined_id": refined_id, "source_id": source_id, "refined": saved(library, source_id)}


def _keep_clear_sources(library: Any, source_ids: list[str]) -> list[dict[str, Any]]:
    store = str(store_file(library))
    rows = _rows(library)
    touched = {str(r.get("source_id") or "") for r in rows}
    drafts: list[dict[str, Any]] = []
    for sid in dict.fromkeys(source_ids):
        if sid in touched:
            continue
        content_hash = library.content_hash(sid)
        key = (store, sid, str(content_hash))
        if key in _GATE_CHECKED:
            continue
        segments = list(library.segments(sid)) if content_hash is not None else []
        draft = _as_is_result(sid, content_hash, segments) if segments and structure.has_clear_structure(segments)             else None
        if draft is not None and draft["ok"]:
            drafts.append(draft)
        else:
            _GATE_CHECKED.add(key)
    if not drafts:
        return rows
    with _MARK_LOCK:
        touched = {str(r.get("source_id") or "") for r in _rows(library)}
        for draft in drafts:
            if draft["source_id"] not in touched:
                _append_as_is(library, draft)
        return _rows(library)


def add_region_counts(library: Any, groups: list[dict[str, Any]]) -> None:
    """Sets `refined` = {done, total} on each Library tree group (a region, or 未歸屬).

    Counts the latest version of each document; done means its refined document is valid (not stale)."""
    superseded = library._lineage_index()["superseded"]
    ids = [[item["id"] for item in group["sources"] if item["id"] not in superseded] for group in groups]
    all_ids = [sid for group_ids in ids for sid in group_ids]
    try:
        rows = _keep_clear_sources(library, all_ids)
    except Exception:
        _log.exception("automatic 不需提煉 save failed; counting without it")
        rows = _rows(library)
    flags = _flags(library, all_ids, _results(rows))
    for group, group_ids in zip(groups, ids):
        done = sum(1 for sid in group_ids if flags[sid] and not flags[sid]["stale"])
        group["refined"] = {"done": done, "total": len(group_ids)}


def respond(library: Any, router: Any, route: tuple[Optional[str], Optional[str]],
            source_id: str, body: dict[str, Any]) -> dict[str, Any]:
    consent = body.get("consent")
    if not isinstance(consent, dict) or consent.get("purpose") != PURPOSE:
        return {"ok": False, "error": "consent_required"}
    override = consent.get("override") is True
    shown = preview(library, router, route, source_id, override=override)
    if shown.get("error") == "not_found":
        return shown
    if shown.get("mode") == "skipped":
        return extract(library, router, source_id, provider=str(shown.get("provider") or ""), models=[])
    if not shown.get("provider"):
        return {"ok": False, "error": "no_model"}
    if not shown.get("windows"):
        return {"ok": False, "error": "no_text"}
    if consent.get("provider") != shown["provider"] or consent.get("scope") != shown["scope"]:
        return {"ok": False, "error": "consent_mismatch"}
    if "model" in consent and consent.get("model") != shown["model"]:
        return {"ok": False, "error": "consent_mismatch", "reason": "model_changed"}
    models = consented_models(consent, shown.get("model"), list(shown.get("chain") or []))
    if models is None:
        return {"ok": False, "error": "consent_mismatch", "reason": "chain_changed"}
    if override and "calls" not in consent:
        return {"ok": False, "error": "consent_mismatch", "reason": "calls_required"}
    for field in ("windows", "calls"):
        if field in consent and consent.get(field) != shown[field]:
            return {"ok": False, "error": "consent_mismatch", "reason": f"{field}_changed",
                    "consented": consent.get(field), "now": shown[field]}
    sources = consent.get("sources")
    if sources is not None:
        if not isinstance(sources, list) or len(sources) != MAX_SOURCES:
            return {"ok": False, "error": "consent_mismatch", "reason": "sources_changed"}
        if sources != shown["sources"]:
            return {"ok": False, "error": "consent_mismatch", "reason": "sources_changed"}
    return extract(library, router, source_id, provider=str(shown["provider"]), models=models,
                   force=bool(body.get("force")), override=override)


__all__ = [
    "AS_IS", "PIPELINE_VERSION", "PURPOSE", "add_region_counts", "answer_ok", "as_is_sections", "by_id", "delete",
    "draft_counts", "extract", "keep_structure", "mark_as_is", "mark_many", "parse_window", "preview", "respond",
    "saved", "source_flags", "store_file", "system_prompt",
]

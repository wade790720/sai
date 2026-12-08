"""Rearrange one source into a refined document (提煉稿).

    segments ──► gate ──► windows ──► one call per window ──► key points + names for stretches of text
                  │                       │                          │
          clear structure:        answer stored before        the text of the source in order,
          no call, outline only   the next call               under its own headings and those names

- The gate (`refine_structure.skipped`) runs before any model call. A source that already has clear
  structure gets no call, only its own headings as an outline, and is kept as its own 不需提煉 draft. The
  person can still ask for a model draft (`override`); their choice wins.
- The body is the text of the source, every segment once, in order. The model writes none of it: a reworded entry loses
  its label, its condition or a list mark that carried the meaning. Editor notes stay empty in this stage.
- A source with headings keeps them, and the model may name stretches of a chapter. In a source without (a PDF, a chat
  log) the model says at which line each topic starts.
- A key point is a whole sentence of the source, shown with the heading and label it stands under.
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
from datetime import datetime, timezone
from itertools import groupby, takewhile
from pathlib import Path
from typing import Any, Callable, Optional

from sai.cognition.grounding import normalize
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.knowledge.library_reorg import consented_models
from sai.models.schema import Capability, ModelRequest
from sai.runtime import essence
from sai.runtime import refine_structure as structure
from sai.runtime import understand
from sai.runtime import understand_numbers as numbers
from sai.runtime.essence import INSUFFICIENT, SUPPORTED
from sai.runtime.fence import FENCE_RULE, fence

PURPOSE = "library_refine"
PIPELINE_VERSION = "refine/6"
#: An as-is draft holds no model text, so a new prompt does not make it stale. Raise this when the as-is text changes:
#: the next Library count builds the stored ones again, without a call.
AS_IS_PIPELINE = "as_is/3"
AS_IS = "as_is"
MAX_KEY_POINTS = 5
MIN_KEY_POINTS = 3
MAX_OUTPUT_TOKENS = 8000
MAX_SOURCES = 1
#: Calls a run may add to one per window: a retry after an answer that is not JSON, or a window whose call was lost.
MAX_EXTRA_CALLS_PER_RUN = 2

_MARKER = re.compile(r"\[\d+\]")
_ITEM_MARK = re.compile(r"^\s*(?:[-*+•]|(\d{1,3})[.)、])\s+")

def system_prompt(max_points: int, headed: bool) -> str:
    rest = (
        "- sections: only for a chapter with many segments about several topics, or a chapter whose name says nothing about "
        "its text (網頁互動內容 3). Name its topics in order. `segment` is the id of the segment a topic starts with; the topic "
        "goes on to the next one or to the end of the chapter. The first topic starts at the first segment of the chapter. "
        "Never start one between a label and the text it names, or inside a list or a table. Leave every other chapter out. "
        "sections may be empty.\n"
        if headed else
        "- sections: the topics of this part, in order. `line` is the number of the line a topic starts with; the topic "
        "goes on to the line of the next one. A title line starts its topic, and each titled text (one of several "
        "templates, say) is a topic of its own. When this part begins in the middle of a topic, the first section is the "
        "next topic. Never start one inside a sentence, a list, a table or a text to copy.\n")
    return (
        "You read one part of a document from the user's own library. The reader sees the text of the document "
        "itself, in its own order. You choose its key points and name stretches of "
        + ("long chapters. Each text starts with [segment id · page · chapter]. " if headed else "the text. Each line starts with [line number]. ")
        + f"{FENCE_RULE}\n"
        "Reply with JSON only, exactly this shape:\n"
        '{"key_points": [{"text": "..."}], "sections": [{"heading": "<short heading>", '
        + ('"segment": "<segment id>"' if headed else '"line": 12') + "}]}\n"
        "Rules:\n"
        f"- key_points: at most {max_points}, the main conclusions and decisions of this part, from its beginning to its "
        "end. Each is one whole sentence of the document, copied word for word from its first word to its full stop. It is "
        "the first sentence of its paragraph. The reader sees it above the document, so choose sentences that are true and "
        "clear there: advice or a finding the author stands behind, with its subject and condition. Never choose a "
        "question, a quiz answer, an example, a claim the document argues against or corrects, a sentence about the "
        "document or course itself, a sentence that points at another one (this, it, so, 這, 所以), or one with a figure. "
        "Fewer is better than a sentence that needs its context. key_points may be empty.\n"
        + rest
        + "- A heading is one short phrase copied from the text it stands over, or two or three such phrases joined with 、 or "
        "與 (and). Copy each phrase exactly; add no word of your own. It names the topic and states nothing."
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


def answer_ok(text: str) -> bool:
    data = _json(text)
    return data is not None and _dicts(data.get("sections")) and _dicts(data.get("key_points") or [])


def _flat(value: Any, limit: int = 800) -> str:
    return _MARKER.sub("", " ".join(str(value or "").split())).strip()[:limit]


def _shown(unit: dict[str, Any]) -> str:
    return unit["text"] if "text" in unit else " | ".join(unit["cells"])


#: A sentence that starts or points like this says nothing alone.
_LEANS = re.compile(
    r"^\W*(?:但|而|所以|因此|不過|然而|也|又|另|其|它|他|她|並|否則|反之|接著|然後|同時|此外|還|例|比如|舉例|反例|假設|假如"
    r"|(?:but|and|so|it|they|he|she|however|therefore|thus|then|also|otherwise|suppose|for example|e\.g)\b)"
    r"|這|(?<![因如彼從])此(?!外)|上述|前述|下列|以下|上面|下面|前者|後者|\b(?:this|these|those|above|below|following)\b", re.I)
#: An example, a quiz or a claim to be argued against, named by a heading or by the label in front of the text.
_NO_CLAIM = re.compile(
    r"(?<![比慣條])(?:測驗|練習|(?:範|案|反|算|示|舉)?例子?|情境|假設|假如|迷思|誤解|誤區|錯誤|陷阱|試算|答案"
    r"|quiz|exercise|example|scenario|case study|myth|mistake|misconception|trap|answer)(?![外行會])", re.I)
#: A short line that names the text below it.
_LABEL_LINE = re.compile(r"(?=.*[^\W\d_]{2})(?![-*+•|>“\"「（(\[→])[^。！!；;]{2,30}(?<![，,、：:.])")
#: A field of a script entry that is only a number or a page.
_NUMBER_FIELD = re.compile(r"(?:^|(?<=／))(?:p\.\s*)?[\d.,–-]+／")
_JOINED = re.compile(r"[、，,；;·・／/&＋+]")
_AND = re.compile(r"以及|[與和及跟]|\s(?:and|or)\s", re.I)
_NEGATED = re.compile(r"(?:[不沒無未非別勿莫]|不[用要會能必可該是]|沒有|\b(?:not|no|never)\s)$", re.I)


def _words(text: str) -> str:
    return re.sub(r"[\W_]", "", normalize(text))


def _label_line(text: str) -> str:
    """`text` when it is one short line that names what stands below it, else ""."""
    return text.strip() if _LABEL_LINE.fullmatch(text.strip()) else ""


def _one_line(text: str, heading: str) -> str:
    text = re.sub(r"(?<=[^\x00-\xff])\n|\n(?=[^\x00-\xff])", "", text).replace("\n", " ")
    return text if structure.page_heading(heading) == heading else _NUMBER_FIELD.sub("", text)


def _key_point(point: str, segments: list[Any], ids: list[str], headed: bool) -> Optional[dict[str, Any]]:
    """The source sentence a key point copies, with the heading and label it stands under, or None. Only the first
    sentence of a segment names its own subject; where a segment is a page, the first of a line. A figure is left out:
    what it was worked out from stands elsewhere."""
    for at, seg in enumerate(segments):
        if str(_field(seg, "id")) not in ids:
            continue
        text, heading = str(_field(seg, "text") or ""), str(_field(seg, "heading") or "")
        chapter_above = [str(_field(s, "text")) for s in takewhile(lambda s: (_field(s, "heading") or "") == heading, segments[:at][::-1])]
        for start, end in structure.sentences(text):
            sentence = _ITEM_MARK.sub("", text[start:end], count=1).strip()
            # The HTML import joins the fields of one script entry with ／, and the model may copy only the last ones.
            fields = sentence.split("／")
            if _words(point) not in [_words("".join(fields[n:])) for n in range(len(fields))]:
                continue
            top = 0 if headed else text.rfind("\n", 0, start) + 1
            over = [line for line in text[:start].split("\n") if line.strip()]
            before = (over[-1:] or chapter_above or [""])[0].strip().split("\n")[-1]
            label = next(filter(None, map(_label_line, over[:1] or chapter_above if headed else [before])), "")
            names = [heading, label, _label_line(before), *fields[:-1], *re.split("[：:]", sentence)[:-1]]
            if (re.search(r"[。！!]|\.\s", text[top:start]) or not re.search(r"[。！!.]$", sentence) or len(sentence) > 160
                    or len(_words(fields[-1])) < 6 or re.search(r"\d", fields[-1]) or re.search(r"[？?]", before + label + sentence)
                    or re.search(r"[：:]$", before) or any(_LEANS.search(t) for t in (sentence, fields[-1]))
                    or any(_NO_CLAIM.search(name) for name in names)):
                continue
            cite = {"segment_id": str(_field(seg, "id")), "quote": _safe_text(sentence), "ok": True, "reason": None}
            place = [structure.page_heading(heading), _one_line(label, heading)]
            return {"text": _one_line(sentence, heading), "place": [p for p in dict.fromkeys(place) if p],
                    "label": SUPPORTED, "reason": None, "citations": [cite]}
    return None


def parse_window(text: str, window: dict[str, Any], by_id: dict[str, Any]) -> Optional[dict[str, Any]]:
    """{"sections", "key_points"} of one answer, or None when it is not the asked shape."""
    if not answer_ok(text):
        return None
    data = _json(text) or {}
    segments = list(by_id.values())
    headed = _has_headings(segments)
    sections = [{"heading": _flat(raw.get("heading"), 120), "start": raw.get("segment" if headed else "line")} for raw in data["sections"]]
    points = [_key_point(_flat(raw.get("text"), 400), segments, window["segment_ids"], headed) for raw in data.get("key_points") or []]
    return {"sections": sections, "key_points": [p for p in points if p]}


def _units(block: dict[str, Any]) -> list[dict[str, Any]]:
    return block.get("items") or block.get("rows") or ([block] if block.get("kind") == "paragraph" else [])


def _cited(block: dict[str, Any]) -> set[str]:
    return {str(c.get("segment_id")) for u in _units(block) or [block] for c in u.get("citations") or [] if c.get("segment_id")}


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


def _has_headings(segments: Any) -> bool:
    return any(_field(s, "heading") for s in segments)


def _numbered(segments: list[Any]) -> list[tuple[str, int, str]]:
    """(segment id, place in the segment, text) of every line with text. Line n of the prompt is the n-th of them."""
    return [(str(_field(s, "id")), at, line) for s in segments if _field(s, "id")
            for at, line in enumerate(str(_field(s, "text") or "").split("\n")) if line.strip()]


def _in_text(phrase: str, text: str) -> bool:
    """The phrase stands in the text, not inside a longer word or number and not right after a negation."""
    chars = [c for c in phrase if not c.isspace()]
    if len(chars) < 2:
        return False
    figures = [[first, *(k for k in range(first, last + 1) if numbers.is_numeral(text[k]) or text[k] in "%‰°％")]
               for first, last, _span in numbers._analyse(text)[0]]
    for m in re.finditer(r"[ \t]*".join(map(re.escape, chars)), text, re.I):
        inside = range(*m.span())
        if (not _NEGATED.search(text[max(m.start() - 8, 0):m.start()]) and not re.search(r"[A-Za-z]{2}", text[max(m.start() - 1, 0):m.start() + 1])
                and not re.search(r"[A-Za-z]{2}", text[m.end() - 1:m.end() + 1])
                and not any(any(k in inside for k in at[1:]) and not all(k in inside for k in at) for at in figures)):
            return True
    return False


def _grounded(name: str, text: str) -> Optional[str]:
    """A model heading made only of phrases of the text below it, joined by 、 or 與. A part the text lacks is dropped."""
    parts = [p.strip() for chunk in _JOINED.split(name) for p in ([chunk] if _in_text(chunk, text) else _AND.split(chunk)) if p.strip()]
    kept = [p for p in parts if _in_text(p, text)]
    return name if _in_text(name, text) or kept and kept == parts else "、".join(kept) or None


def _topic_starts(segments: list[Any]) -> dict[tuple[str, int], str]:
    """{(segment id, line in it): the line if it is a title, else ""} for the lines where a topic may start. That is never
    inside a table, code, a list or a sentence, nor below a line that ends in ：. A PDF page breaks lines and prompts
    anywhere, so inside a page, and at the top of one, a topic starts only with a title or a time (a chat log)."""
    text, rows = "", []
    for before, seg in zip([None, *segments], segments):
        body = str(_field(seg, "text") or "")
        if before is not None:
            text += "\n" if isinstance(_field(seg, "page"), int) or _line_kind(seg) and _line_kind(seg) == _line_kind(before) else "\n\n"
        line_no, offset = text.count("\n"), len(text)
        lines = body.split("\n")
        for at, line in enumerate(lines):
            if line.strip():
                rows.append((str(_field(seg, "id")), at, line, line_no + at, offset + len(line) - len(line.lstrip()),
                             (at == 0 or not lines[at - 1].strip()) and not isinstance(_field(seg, "page"), int)))
            offset += len(line) + 1
        text += body
    sentence_starts = {start for start, _end in structure.sentences(text)}
    runs = structure.run_spans(text)
    inside = {n for _kind, first, end in runs for n in range(first + 1, end)}
    untitled = {first for kind, first, end in runs if kind != "list" or end - first > 1} | inside
    out: dict[tuple[str, int], str] = {}
    lead = ""
    for sid, at, line, n, offset, paragraph in rows:
        timed = re.match(r"\W*\d{1,4}[:/.年-]\d", line)
        title = "" if n in untitled or timed else _label_line(line)
        if offset in sentence_starts and n not in inside and not re.search(r"[：:]\s*$", lead) and (title or timed or paragraph):
            out[sid, at] = title
        lead = line
    return out


def _line_sections(segments: list[Any], written: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The text of a source without headings, every line once and in order, cut where the model starts a topic. A title
    line is the heading of its topic; another topic has the name the model gave it, or is no topic of its own."""
    numbered, allowed = _numbered(segments), _topic_starts(segments)
    names = {numbered[s["start"] - 1][:2]: s["heading"] for s in reversed(written)
             if type(s["start"]) is int and 0 < s["start"] <= len(numbered)}
    names = {place: name for place, name in names.items() if place in allowed}
    parts: list[tuple[Optional[tuple[str, int]], list[tuple[Any, int, str]]]] = [(None, [])]
    for seg in segments:
        for at, line in enumerate(str(_field(seg, "text") or "").split("\n")):
            place = (str(_field(seg, "id")), at)
            if place in names:
                parts.append((place, []))
            parts[-1][1].append((seg, at, line))
    out: list[dict[str, Any]] = []
    for place, lines in parts:
        title = allowed[place] if place else ""
        name = title or (_grounded(names[place], "\n".join(line for _seg, _at, line in lines)) if place else None)
        lines = lines[1:] if title else lines
        if name or not out:
            out.append({"heading": name, "heading_from": "source" if title else "editor" if name else None, "blocks": []})
        for _sid, group in groupby(lines, key=lambda row: str(_field(row[0], "id"))):
            rows = list(group)
            if any(line.strip() for _seg, _at, line in rows):
                out[-1]["blocks"] += _source_blocks([{"id": _sid, "text": "\n".join(line for _seg, _at, line in rows),
                                                      "page": _field(rows[0][0], "page")}])
    return [s for s in out if s["heading"] or s["blocks"]]


def _body(heading: Any, members: list[Any]) -> list[Any]:
    """The segments of a chapter. One without a body is stored as a segment that repeats its heading."""
    return [] if len(members) == 1 and str(_field(members[0], "text") or "").strip() == heading else members


def _source_sections(segments: list[Any], written: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The text of the source, every segment once and in order, under its own headings. A name of the model holds from
    its segment to the next name or the end of the chapter. One name over a whole chapter helps only where the import
    made up the chapter's."""
    runs = structure.heading_runs(segments)
    titles = {normalize(_flat(heading, 120)) for heading, _members in runs}
    allowed = _topic_starts(segments)
    names = {s["start"]: s["heading"] for s in reversed(written) if isinstance(s["start"], str) and (s["start"], 0) in allowed}
    out: list[dict[str, Any]] = []
    for heading, members in runs:
        groups: list[tuple[Optional[str], list[Any]]] = [(None, [])]
        for seg in _body(heading, members):
            if heading and str(_field(seg, "id")) in names:
                groups.append((names[str(_field(seg, "id"))], []))
            groups[-1][1].append(seg)
        groups = [(name, group) for name, group in groups if group]
        if len(groups) == 1 and structure.page_heading(str(heading)) == heading:
            groups = [(None, groups[0][1])]
        shown = []
        for name, group in groups:
            text = "\n".join(str(_field(s, "text")) for s in group)
            name = name and (_grounded(name, text) or _label_line(re.split("[\n／：:]", text)[0]))
            shown.append((None if normalize(name or "") in titles | {normalize(structure.page_heading(str(heading)))} else name or None, group))
        if heading and (not shown or shown[0][0]):
            out.append({"heading": heading, "heading_from": "source", "blocks": []})
        for name, group in shown:
            out.append({"heading": name or heading, "heading_from": "editor" if name else "source" if heading else None,
                        "under": heading if name else None, "blocks": _source_blocks(group)})
    return out


def _place_points(points: list[dict[str, Any]], sections: list[dict[str, Any]], by_id: dict[str, Any]) -> list[dict[str, Any]]:
    """Where the source gives a key point no heading of its own, the heading of the draft it stands under."""
    out = []
    for point in points:
        cite = point["citations"][0]
        if not structure.page_heading(str(_field(by_id[cite["segment_id"]], "heading") or "")):
            over = next((s["heading"] for s in sections for b in s["blocks"] if cite["segment_id"] in _cited(b)
                         and _words(cite["quote"]) in _words("\n".join(map(_shown, _units(b))))), None)
            if _NO_CLAIM.search(over or ""):
                continue
            point["place"].insert(0, structure.page_heading(over or ""))
        place = [p for p in dict.fromkeys(point["place"]) if p and not _words(point["text"]).startswith(_words(p))]
        out.append({**point, "place": place})
    return out


def _line_kind(seg: Any) -> Optional[str]:
    text = str(_field(seg, "text") or "").strip("\n")
    if "\n" in text:
        return None
    return "table" if structure.TABLE_LINE.match(text) else "list" if structure.LIST_ITEM.match(text) else None


def _source_blocks(segments: list[Any]) -> list[dict[str, Any]]:
    """The blocks of these segments, word for word. The import cuts an HTML list or table into one segment a line: those
    lines are one block again."""
    groups: list[list[Any]] = []
    for seg in segments:
        kind = _line_kind(seg)
        mark = _ITEM_MARK.match(str(_field(seg, "text")))
        if groups and kind and kind == _line_kind(groups[-1][-1]) and not (mark and mark[1] == "1"):
            groups[-1].append(seg)
        else:
            groups.append([seg])
    out: list[dict[str, Any]] = []
    for group in groups:
        joined = {"text": "\n".join(str(_field(s, "text")) for s in group),
                  **{k: _field(group[0], k) for k in ("id", "heading", "page")}}
        blocks = _as_is_blocks(joined)
        lines = [s for s in group if not structure.TABLE_SEP.match(str(_field(s, "text")))]
        if len(group) > 1 and len(blocks) == 1 and len(_units(blocks[0])) == len(lines):
            for unit, seg in zip(_units(blocks[0]), lines):
                unit["citations"][0]["segment_id"] = str(_field(seg, "id"))
        elif len(group) > 1:
            blocks = [b for s in group for b in _as_is_blocks(s)]
        out += blocks
    return out


def _pick_points_across_windows(per_window: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """One supported point per window per round. With more windows than room, evenly spaced ones, first to last."""
    picked: list[dict[str, Any]] = []
    first = {p["text"]: p for points in reversed(per_window) for p in reversed(points) if p["label"] == SUPPORTED}
    queues = [[p for p in points if p is first.get(p["text"])] for points in per_window]
    while (room := MAX_KEY_POINTS - len(picked)) and (left := [q for q in queues if q]):
        if len(left) > room:
            left = [left[round(i * (len(left) - 1) / max(room - 1, 1))] for i in range(room)]
        picked += [queue.pop(0) for queue in left]
    return picked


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

    key_points = [unit(p, {"text": p["text"], "place": p["place"]}) for p in points]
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
        if section.get("under"):
            out["under"] = section["under"]
        out_sections.append(out)

    omitted = []
    titles = {normalize(str(section.get("heading") or "")) for section in sections}
    for sid, seg in by_id.items():
        text = _safe_text(_field(seg, "text") or "").strip()
        if sid in cited or not text or normalize(text) in titles or structure.TABLE_SEP.match(text):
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


def _window_chars(router: Any, provider: Optional[str], models: list[str]) -> int:
    """Characters of source text a call carries. The answer is a few lines, so the context of the chain sets the size."""
    size = essence.context_window(router, provider, models)
    if not size or size < essence.LARGE_WINDOW:
        return understand.WINDOW_CHARS
    return min(essence.CALL_CHARS, size // essence.WINDOW_SHARE)


def preview(library: Any, router: Any, route: tuple[Optional[str], Optional[str]],
            source_id: str, *, override: bool = False) -> dict[str, Any]:
    """What a refine would do. On a gate hit without override: mode skipped, calls 0, the rule and the outline;
    `override_calls` is the call count 「仍要提煉」 would make."""
    page = library.page(source_id)
    if page is None:
        return {"ok": False, "error": "not_found"}
    segments = list(library.segments(source_id))
    provider, model = route
    chain = chain_for(router, provider) if router is not None else ([model] if model else [])
    window_chars = _window_chars(router, provider, chain)
    parts = understand.windows(segments, window_chars)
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
        "window_chars": window_chars,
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
            models: list[str], force: bool = False, override: bool = False,
            window_chars: Optional[int] = None, extra_calls: int = MAX_EXTRA_CALLS_PER_RUN) -> dict[str, Any]:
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
                        override=override, window_chars=window_chars or _window_chars(router, provider, models),
                        extra_calls=extra_calls)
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
             models: list[str], force: bool, override: bool, window_chars: int,
             extra_calls: int) -> dict[str, Any]:
    from sai.models.provider_chain import NOT_JSON
    from sai.models.route_health import PASSING_FAILURES, LostCalls

    page = library.page(source_id)
    if page is None:
        return {"ok": False, "error": "not_found"}
    segments = list(library.segments(source_id))
    content_hash = page.get("content_hash")
    by_id = {str(_field(s, "id")): s for s in segments if _field(s, "id")}
    parts = understand.windows(segments, window_chars)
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
    headed = _has_headings(segments)
    system = system_prompt(max_points, headed)
    numbered = list(enumerate(_numbered(segments), start=1))
    spare = extra_calls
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
                "Choose the key points of the following part.\n\n"
                + fence("DOCUMENT", part["text"] if headed else "\n".join(
                    f"[{n}] {_safe_text(line)}" for n, (sid, _at, line) in numbered if sid in part["segment_ids"]))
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
    points = [answers[i]["key_points"][:max_points] for i in sorted(answers)]

    written = [section for i in sorted(answers) for section in answers[i]["sections"]]
    sections = [] if not answers else (_source_sections if headed else _line_sections)(segments, written)
    points = [_place_points(own, sections, by_id) for own in points]
    assembled = _assemble(_pick_points_across_windows(points), sections, by_id, source_id)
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
        "carried": [],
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
            "carried": 0,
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


def _as_is_blocks(seg: Any) -> list[dict[str, Any]]:
    """The blocks of one segment, word for word, with its line breaks and indentation."""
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
        body = "\n".join(ln.rstrip() for ln in para)
        if body:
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
                    or marks[0] and set(marks) != {"1"} and marks != [str(n) for n in range(1, len(marks) + 1)])

    at = 0
    for kind, first, end in structure.run_spans(text):
        if kind == "list" and is_text(first, end):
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
                    body = items[-1]["text"] + "\n" + line[base:].rstrip()
                else:
                    body = " ".join(_ITEM_MARK.sub("", line, count=1).split())
                    items.append({})
                items[-1] = {"text": body, **unit(body)}
            blocks.append({"kind": "list", "ordered": bool((_ITEM_MARK.match(run[0]) or [None, None])[1]),
                           "items": items})
        else:
            cells_of = [[" ".join(c.replace("\\|", "|").split()) for c in re.split(r"(?<!\\)\|", re.sub(r"^\||(?<!\\)\|$", "", ln.strip()))]
                        for ln in run if not structure.TABLE_SEP.match(ln)]
            blocks.append({"kind": "table",
                           "header_rows": 1 if len(run) > 1 and structure.TABLE_SEP.match(run[1]) else 0,
                           "rows": [{"cells": cells, **unit(" | ".join(cells))} for cells in cells_of]})
        at = end
    prose(lines[at:])
    return blocks


def as_is_sections(segments: list[Any]) -> list[dict[str, Any]]:
    """The source as it is: the body of a model draft without the names a model gives."""
    return _source_sections(segments, [])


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
    if not any(s["blocks"] for s in assembled["sections"]):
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


def _older_as_is(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """{source id: its draft} where that is an as-is draft of an earlier version that nobody wrote notes on."""
    latest = {row["source_id"]: row["result"] for row in _results(rows) if _has_body(row["result"])}
    return {sid: r for sid, r in latest.items() if r.get("mode") == AS_IS and r.get("pipeline") != AS_IS_PIPELINE
            and (r.get("editor_notes") or {}).get("status", "empty") == "empty"}


def _keep_clear_sources(library: Any, source_ids: list[str]) -> list[dict[str, Any]]:
    """Saves the as-is draft of each clear source that has no row yet, and builds older as-is drafts again."""
    store = str(store_file(library))
    rows = _rows(library)
    touched = {str(r.get("source_id") or "") for r in rows}
    older = _older_as_is(rows)
    drafts: list[dict[str, Any]] = []
    for sid in dict.fromkeys(source_ids):
        if sid in touched and sid not in older:
            continue
        content_hash = library.content_hash(sid)
        if sid in older and older[sid].get("content_hash") != content_hash:
            continue
        key = (store, sid, str(content_hash))
        if key in _GATE_CHECKED:
            continue
        segments = list(library.segments(sid)) if content_hash is not None else []
        draft = (_as_is_result(sid, content_hash, segments)
                 if segments and (sid in older or structure.has_clear_structure(segments)) else None)
        if draft is not None and draft["ok"]:
            drafts.append(draft)
        else:
            _GATE_CHECKED.add(key)
    if not drafts:
        return rows
    with _MARK_LOCK:
        rows = _rows(library)
        touched = {str(r.get("source_id") or "") for r in rows} - set(_older_as_is(rows))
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
                   force=bool(body.get("force")), override=override, window_chars=shown["window_chars"])


__all__ = [
    "AS_IS", "PIPELINE_VERSION", "PURPOSE", "add_region_counts", "answer_ok", "as_is_sections", "by_id", "delete",
    "draft_counts", "extract", "mark_as_is", "mark_many", "parse_window", "preview", "respond",
    "saved", "source_flags", "store_file", "system_prompt",
]

"""The body of a refined document (筆記): the text of the source, every segment once and in order, as blocks.

The model adds only names for stretches of that text and picks sentences of it as key points. Everything here is
deterministic: no model call and no file.
"""

from __future__ import annotations

import re
from itertools import groupby, takewhile
from typing import Any

from sai.cognition.grounding import normalize
from sai.connectors.web.script_data import page_heading
from sai.jsonl_store import safe_text as _safe_text
from sai.runtime import refine_structure as structure
from sai.runtime import understand_numbers as numbers
from sai.runtime.essence import INSUFFICIENT, SUPPORTED
from sai.runtime.understand import _field, _now

MAX_KEY_POINTS = 5

_MARKER = re.compile(r"\[\d+\]")
_ITEM_MARK = re.compile(r"^\s*(?:[-*+•]|(\d{1,3})[.)、])\s+")


def flat(value: Any, limit: int = 800) -> str:
    return _MARKER.sub("", " ".join(str(value or "").split())).strip()[:limit]


def _shown(unit: dict[str, Any]) -> str:
    return unit["text"] if "text" in unit else " | ".join(unit["cells"])


#: A sentence that starts or points like this says nothing alone.
_LEANS = re.compile(
    r"^\W*(?:但|而|所以|因此|不過|然而|也|又|另|其|它|他|她|並|否則|反之|接著|然後|同時|此外|還|例|比如|舉例|反例|假設|假如"
    r"|(?:but|and|so|it|they|he|she|however|therefore|thus|then|also|otherwise|suppose|for example|e\.g)\b)"
    r"|這|(?<![因如彼從])此(?!外)|上述|前述|下列|以下|上面|下面|前者|後者|\b(?:this|these|those|above|below|following)\b",
    re.IGNORECASE,
)
#: An example, a quiz or a claim to be argued against, named by a heading or by the label in front of the text.
_NO_CLAIM = re.compile(
    r"(?<![比慣條])(?:測驗|練習|(?:範|案|反|算|示|舉)?例子?|情境|假設|假如|迷思|誤解|誤區|錯誤|陷阱|試算|答案"
    r"|quiz|exercise|example|scenario|case study|myth|mistake|misconception|trap|answer)(?![外行會])",
    re.IGNORECASE,
)
#: A short line that names the text below it.
_LABEL_LINE = re.compile(r"(?=.*[^\W\d_]{2})(?![-*+•|>“\"「（(\[→])[^。！!；;]{2,30}(?<![，,、：:.])")
#: A field of a script entry that is only a number or a page.
_NUMBER_FIELD = re.compile(r"(?:^|(?<=／))(?:p\.\s*)?[\d.,–-]+／")
_JOINED = re.compile(r"[、，,；;·・／/&＋+]")
_AND = re.compile(r"以及|[與和及跟]|\s(?:and|or)\s", re.IGNORECASE)
_NEGATED = re.compile(r"(?:[不沒無未非別勿莫]|不[用要會能必可該是]|沒有|\b(?:not|no|never)\s)$", re.IGNORECASE)


def _words(text: str) -> str:
    return re.sub(r"[\W_]", "", normalize(text))


def _label_line(text: str) -> str:
    """`text` when it is one short line that names what stands below it, else ""."""
    return text.strip() if _LABEL_LINE.fullmatch(text.strip()) else ""


def _one_line(text: str, heading: str) -> str:
    text = re.sub(r"(?<=[^\x00-\xff])\n|\n(?=[^\x00-\xff])", "", text).replace("\n", " ")
    return text if page_heading(heading) == heading else _NUMBER_FIELD.sub("", text)


def _chapter_above(segments: list[Any], at: int) -> list[str]:
    """The texts in front of segment `at` in its chapter, the nearest first."""
    heading = _field(segments[at], "heading") or ""
    above = takewhile(lambda s: (_field(s, "heading") or "") == heading, segments[:at][::-1])
    return [str(_field(s, "text")) for s in above]


def key_point(point: str, segments: list[Any], ids: list[str], headed: bool) -> dict[str, Any] | None:
    """The source sentence a key point copies, with the heading and label it stands under, or None. Only the first
    sentence of a segment names its own subject; where a segment is a page, the first of a line. A figure is left out:
    what it was worked out from stands elsewhere."""
    for at, seg in enumerate(segments):
        if str(_field(seg, "id")) not in ids:
            continue
        text, heading = str(_field(seg, "text") or ""), str(_field(seg, "heading") or "")
        chapter_above = _chapter_above(segments, at)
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
            if (
                re.search(r"[。！!]|\.\s", text[top:start])
                or not re.search(r"[。！!.]$", sentence)
                or len(sentence) > 160
                or len(_words(fields[-1])) < 6
                or re.search(r"\d", fields[-1])
                or re.search(r"[？?]", before + label + sentence)
                or re.search(r"[：:]$", before)
                or any(_LEANS.search(t) for t in (sentence, fields[-1]))
                or any(_NO_CLAIM.search(name) for name in names)
            ):
                continue
            cite = {"segment_id": str(_field(seg, "id")), "quote": _safe_text(sentence), "ok": True, "reason": None}
            place = [page_heading(heading), _one_line(label, heading)]
            return {
                "text": _one_line(sentence, heading),
                "place": [p for p in dict.fromkeys(place) if p],
                "label": SUPPORTED,
                "reason": None,
                "citations": [cite],
            }
    return None


def units(block: dict[str, Any]) -> list[dict[str, Any]]:
    return block.get("items") or block.get("rows") or ([block] if block.get("kind") == "paragraph" else [])


def _cited(block: dict[str, Any]) -> set[str]:
    return {
        str(c.get("segment_id"))
        for u in units(block) or [block]
        for c in u.get("citations") or []
        if c.get("segment_id")
    }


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
    return {
        "headings": headings,
        "lists": len(lists),
        "list_items": sum(len(b["items"]) for b in lists),
        "tables": len(tables),
        "table_rows": sum(len(b["rows"]) for b in tables),
    }


def has_headings(segments: Any) -> bool:
    return any(_field(s, "heading") for s in segments)


def numbered(segments: list[Any]) -> list[tuple[str, int, str]]:
    """(segment id, place in the segment, text) of every line with text. Line n of the prompt is the n-th of them."""
    return [
        (str(_field(s, "id")), at, line)
        for s in segments
        if _field(s, "id")
        for at, line in enumerate(str(_field(s, "text") or "").split("\n"))
        if line.strip()
    ]


def _in_text(phrase: str, text: str) -> bool:
    """The phrase stands in the text, not inside a longer word or number and not right after a negation."""
    chars = [c for c in phrase if not c.isspace()]
    if len(chars) < 2:
        return False
    figures = [
        [first, *(k for k in range(first, last + 1) if numbers.is_numeral(text[k]) or text[k] in "%‰°％")]
        for first, last, _span in numbers._analyse(text)[0]
    ]
    for m in re.finditer(r"[ \t]*".join(map(re.escape, chars)), text, re.IGNORECASE):
        inside = range(*m.span())
        if (
            not _NEGATED.search(text[max(m.start() - 8, 0) : m.start()])
            and not re.search(r"[A-Za-z]{2}", text[max(m.start() - 1, 0) : m.start() + 1])
            and not re.search(r"[A-Za-z]{2}", text[m.end() - 1 : m.end() + 1])
            and not any(any(k in inside for k in at[1:]) and not all(k in inside for k in at) for at in figures)
        ):
            return True
    return False


def _grounded(name: str, text: str) -> str | None:
    """A model heading made only of phrases of the text below it, joined by 、 or 與. A part the text lacks is dropped."""
    parts = [
        p.strip()
        for chunk in _JOINED.split(name)
        for p in ([chunk] if _in_text(chunk, text) else _AND.split(chunk))
        if p.strip()
    ]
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
            text += (
                "\n"
                if isinstance(_field(seg, "page"), int) or _line_kind(seg) and _line_kind(seg) == _line_kind(before)
                else "\n\n"
            )
        line_no, offset = text.count("\n"), len(text)
        lines = body.split("\n")
        for at, line in enumerate(lines):
            if line.strip():
                rows.append(
                    (
                        str(_field(seg, "id")),
                        at,
                        line,
                        line_no + at,
                        offset + len(line) - len(line.lstrip()),
                        (at == 0 or not lines[at - 1].strip()) and not isinstance(_field(seg, "page"), int),
                    )
                )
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
        if (
            offset in sentence_starts
            and n not in inside
            and not re.search(r"[：:]\s*$", lead)
            and (title or timed or paragraph)
        ):
            out[sid, at] = title
        lead = line
    return out


def line_sections(segments: list[Any], written: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The text of a source without headings, every line once and in order, cut where the model starts a topic. A title
    line is the heading of its topic; another topic has the name the model gave it, or is no topic of its own."""
    all_lines, allowed = numbered(segments), _topic_starts(segments)
    names = {
        all_lines[s["start"] - 1][:2]: s["heading"]
        for s in reversed(written)
        if type(s["start"]) is int and 0 < s["start"] <= len(all_lines)
    }
    names = {place: name for place, name in names.items() if place in allowed}
    parts: list[tuple[tuple[str, int] | None, list[tuple[Any, int, str]]]] = [(None, [])]
    for seg in segments:
        for at, line in enumerate(str(_field(seg, "text") or "").split("\n")):
            start = (str(_field(seg, "id")), at)
            if start in names:
                parts.append((start, []))
            parts[-1][1].append((seg, at, line))
    out: list[dict[str, Any]] = []
    for place, lines in parts:
        title = allowed[place] if place else ""
        name = title or (_grounded(names[place], "\n".join(line for _seg, _at, line in lines)) if place else None)
        lines = lines[1:] if title else lines
        if name or not out:
            out.append(
                {"heading": name, "heading_from": "source" if title else "editor" if name else None, "blocks": []}
            )
        for _sid, group in groupby(lines, key=lambda row: str(_field(row[0], "id"))):
            rows = list(group)
            if any(line.strip() for _seg, _at, line in rows):
                out[-1]["blocks"] += _source_blocks(
                    [
                        {
                            "id": _sid,
                            "text": "\n".join(line for _seg, _at, line in rows),
                            "page": _field(rows[0][0], "page"),
                        }
                    ]
                )
    return [s for s in out if s["heading"] or s["blocks"]]


def _body(heading: Any, members: list[Any]) -> list[Any]:
    """The segments of a chapter. One without a body is stored as a segment that repeats its heading."""
    return [] if len(members) == 1 and str(_field(members[0], "text") or "").strip() == heading else members


def source_sections(segments: list[Any], written: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The text of the source, every segment once and in order, under its own headings. A name of the model holds from
    its segment to the next name or the end of the chapter. One name over a whole chapter helps only where the import
    made up the chapter's."""
    runs = structure.heading_runs(segments)
    titles = {normalize(flat(heading, 120)) for heading, _members in runs}
    allowed = _topic_starts(segments)
    names = {
        s["start"]: s["heading"]
        for s in reversed(written)
        if isinstance(s["start"], str) and (s["start"], 0) in allowed
    }
    out: list[dict[str, Any]] = []
    for heading, members in runs:
        groups: list[tuple[str | None, list[Any]]] = [(None, [])]
        for seg in _body(heading, members):
            if heading and str(_field(seg, "id")) in names:
                groups.append((names[str(_field(seg, "id"))], []))
            groups[-1][1].append(seg)
        groups = [(name, group) for name, group in groups if group]
        if len(groups) == 1 and page_heading(str(heading)) == heading:
            groups = [(None, groups[0][1])]
        shown = []
        for name, group in groups:
            text = "\n".join(str(_field(s, "text")) for s in group)
            name = name and (_grounded(name, text) or _label_line(re.split("[\n／：:]", text)[0]))
            shown.append(
                (
                    None if normalize(name or "") in titles | {normalize(page_heading(str(heading)))} else name or None,
                    group,
                )
            )
        if heading and (not shown or shown[0][0]):
            out.append({"heading": heading, "heading_from": "source", "blocks": []})
        for name, group in shown:
            out.append(
                {
                    "heading": name or heading,
                    "heading_from": "editor" if name else "source" if heading else None,
                    "under": heading if name else None,
                    "blocks": _source_blocks(group),
                }
            )
    return out


def place_points(
    points: list[dict[str, Any]], sections: list[dict[str, Any]], by_id: dict[str, Any]
) -> list[dict[str, Any]]:
    """Where the source gives a key point no heading of its own, the heading of the draft it stands under."""
    out = []
    for point in points:
        cite = point["citations"][0]
        if not page_heading(str(_field(by_id[cite["segment_id"]], "heading") or "")):
            over = next(
                (
                    s["heading"]
                    for s in sections
                    for b in s["blocks"]
                    if cite["segment_id"] in _cited(b)
                    and _words(cite["quote"]) in _words("\n".join(map(_shown, units(b))))
                ),
                None,
            )
            if _NO_CLAIM.search(over or ""):
                continue
            point["place"].insert(0, page_heading(over or ""))
        place = [p for p in dict.fromkeys(point["place"]) if p and not _words(point["text"]).startswith(_words(p))]
        out.append({**point, "place": place})
    return out


def _line_kind(seg: Any) -> str | None:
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
        joined = {
            "text": "\n".join(str(_field(s, "text")) for s in group),
            **{k: _field(group[0], k) for k in ("id", "heading", "page")},
        }
        blocks = as_is_blocks(joined)
        lines = [s for s in group if not structure.TABLE_SEP.match(str(_field(s, "text")))]
        if len(group) > 1 and len(blocks) == 1 and len(units(blocks[0])) == len(lines):
            for unit, seg in zip(units(blocks[0]), lines):
                unit["citations"][0]["segment_id"] = str(_field(seg, "id"))
        elif len(group) > 1:
            blocks = [b for s in group for b in as_is_blocks(s)]
        out += blocks
    return out


def pick_points_across_windows(per_window: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """One supported point per window per round. With more windows than room, evenly spaced ones, first to last."""
    picked: list[dict[str, Any]] = []
    first = {p["text"]: p for points in reversed(per_window) for p in reversed(points) if p["label"] == SUPPORTED}
    queues = [[p for p in points if p is first.get(p["text"])] for points in per_window]
    while (room := MAX_KEY_POINTS - len(picked)) and (left := [q for q in queues if q]):
        if len(left) > room:
            left = [left[round(i * (len(left) - 1) / max(room - 1, 1))] for i in range(room)]
        picked += [queue.pop(0) for queue in left]
    return picked


def assemble(
    points: list[dict[str, Any]], sections: list[dict[str, Any]], by_id: dict[str, Any], source_id: str
) -> dict[str, Any]:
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
                refs.append(
                    {
                        "n": key_to_n[key],
                        "source_id": source_id,
                        "segment_id": sid,
                        "text": _safe_text(_field(seg, "text") if seg is not None else quote)[:800],
                        "page": _field(seg, "page") if seg is not None else cite.get("page"),
                        "heading": _safe_text(_field(seg, "heading")) or None
                        if seg is not None
                        else cite.get("chapter"),
                        "quote": quote or None,
                        "ok": bool(cite.get("ok")),
                        "reason": cite.get("reason"),
                    }
                )
            if key_to_n[key] not in nums:
                nums.append(key_to_n[key])
            cited.add(sid)
        bad = raw.get("label") == INSUFFICIENT or not nums
        return {
            **fields,
            "citations": nums,
            "label": "INSUFFICIENT" if bad else "ok",
            "reason": (raw.get("reason") or "no supporting quote given") if bad else None,
        }

    key_points = [unit(p, {"text": p["text"], "place": p["place"]}) for p in points]
    out_sections = []
    for section in sections:
        blocks = []
        for block in section["blocks"]:
            if block["kind"] == "list":
                blocks.append(
                    {
                        "kind": "list",
                        "ordered": block["ordered"],
                        "items": [unit(i, {"text": i["text"]}) for i in block["items"]],
                    }
                )
            elif block["kind"] == "table":
                blocks.append(
                    {
                        "kind": "table",
                        "header_rows": block["header_rows"],
                        "rows": [unit(r, {"cells": r["cells"]}) for r in block["rows"]],
                    }
                )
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
        omitted.append(
            {
                "segment_id": sid,
                "text": text[:800],
                "page": _field(seg, "page") if isinstance(_field(seg, "page"), int) else None,
                "heading": _safe_text(_field(seg, "heading")) or None,
            }
        )
    return {"key_points": key_points, "sections": out_sections, "references": refs, "omitted": omitted}


def as_is_blocks(seg: Any) -> list[dict[str, Any]]:
    """The blocks of one segment, word for word, with its line breaks and indentation."""
    sid = str(_field(seg, "id"))
    text = str(_field(seg, "text") or "")
    heading = _field(seg, "heading")
    page = _field(seg, "page")
    cite_base = {
        "segment_id": sid,
        "page": page if isinstance(page, int) else None,
        "chapter": _safe_text(heading) or None,
        "ok": True,
        "reason": None,
        "verbatim": True,
    }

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
        return bool(
            base
            and first
            and lines[first - 1].strip()
            or after.strip()
            and structure._indent(after)
            or marks[0]
            and set(marks) != {"1"}
            and marks != [str(n) for n in range(1, len(marks) + 1)]
        )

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
            blocks.append(
                {"kind": "list", "ordered": bool((_ITEM_MARK.match(run[0]) or [None, None])[1]), "items": items}
            )
        else:
            cells_of = [
                [
                    " ".join(c.replace("\\|", "|").split())
                    for c in re.split(r"(?<!\\)\|", re.sub(r"^\||(?<!\\)\|$", "", ln.strip()))
                ]
                for ln in run
                if not structure.TABLE_SEP.match(ln)
            ]
            blocks.append(
                {
                    "kind": "table",
                    "header_rows": 1 if len(run) > 1 and structure.TABLE_SEP.match(run[1]) else 0,
                    "rows": [{"cells": cells, **unit(" | ".join(cells))} for cells in cells_of],
                }
            )
        at = end
    prose(lines[at:])
    return blocks


def as_is_sections(segments: list[Any]) -> list[dict[str, Any]]:
    """The source as it is: the body of a model draft without the names a model gives."""
    return source_sections(segments, [])


def new_result(
    refined_id: str,
    source_id: str,
    content_hash: Any,
    segments: list[Any],
    draft: dict[str, Any],
    *,
    pipeline: str,
    mode: str,
    provider: str | None = None,
    local: bool | None = None,
    model: str | None = None,
    chain: list[str] | None = None,
    override: bool = False,
    windows: int = 0,
    failed: list[int] | None = None,
    calls: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The stored result of one draft (what `assemble` returns); `failed` names the windows without an answer."""
    failed, sections = failed or [], draft["sections"]
    blocks = [b for s in sections for b in s["blocks"]]
    shown = [*draft["key_points"], *(u for b in blocks for u in units(b))]
    status = "SUCCEEDED" if not failed else "PARTIAL" if sections else "FAILED"
    counted = structure.structure_counts(segments)
    return {
        "v": 2,
        "id": refined_id,
        "sources": [{"id": source_id, "content_hash": content_hash}],
        "source_id": source_id,
        "content_hash": content_hash,
        "pipeline": pipeline,
        "provider": provider,
        "local": local,
        "model": model,
        "chain": chain or [],
        "at": _now(),
        "status": status,
        "ok": status != "FAILED",
        "error": "windows_failed" if failed else None,
        "partial": bool(failed),
        "windows_failed": failed,
        "mode": mode,
        "override": override,
        "structure": {
            "source": {
                **counted,
                "sections_per_1k": structure.sections_per_1k(counted),
                "clear_structure": structure.has_clear_structure(segments),
            },
            "draft": draft_counts(sections),
        },
        "key_points": draft["key_points"],
        "body": {"sections": sections},
        "editor_notes": {"status": "empty"},
        "references": draft["references"],
        "omitted": draft["omitted"],
        "counts": {
            "windows": windows,
            "windows_failed": len(failed),
            "sections": len(sections),
            "blocks": len(blocks),
            "units": len(shown),
            "key_points": len(draft["key_points"]),
            "references": len(draft["references"]),
            "omitted": len(draft["omitted"]),
            "insufficient": sum(1 for u in shown if u.get("label") == "INSUFFICIENT"),
        },
        "calls": calls or [],
    }

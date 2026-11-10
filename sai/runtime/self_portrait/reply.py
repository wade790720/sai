"""Checking the model's reply and merging it into the latest version. Deterministic; no model."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from typing import Any, Optional

from sai.runtime.self_portrait.inputs import Checker, Inputs
from sai.runtime.self_portrait.schema import (
    ARTICLE_CHARS,
    AUTHOR_SAI,
    AUTHOR_USER,
    CONFIRMED,
    CONVERSATION,
    GUESS,
    HEADING_CHARS,
    LOCALES,
    MAX_SECTIONS,
    MAX_SENTENCES,
    SELF_PAGE,
    SENTENCE_CHARS,
    TITLE_CHARS,
    Cite,
    PortraitVersion,
    Proposal,
    Section,
    Sentence,
    clip,
    locale_of,
    new_id,
    sha,
)


@dataclass
class Draft:
    title: str
    #: (section id or None, heading, sentences, propose)
    sections: list[tuple[Optional[str], str, list[Sentence], bool]]


class ReplyShapeError(ValueError):
    """The reply is JSON, but a field has the wrong type."""


_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S)
_CODE = r"[cgmps]\d+"
#: An input code in brackets of any width, alone or listed: [c1], [c1, m2], （c1、p3）, 【m2】, (g1; s2).
_MARKER = re.compile(rf"[\[(（【]\s*{_CODE}(?:\s*[,，、;；/]\s*{_CODE})*\s*[\])）】]")


def strip_markers(text: str) -> str:
    return " ".join(_MARKER.sub("", text).split())


def _parse_json(text: str) -> Optional[dict[str, Any]]:
    m = _FENCE.match(text or "")
    try:
        data = json.loads(m.group(1) if m else (text or ""))
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _list(value: Any, what: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ReplyShapeError(f"{what} is not a list")
    return value


def _codes(value: Any, what: str) -> list[str]:
    items = _list(value, what)
    if not all(isinstance(x, str) for x in items):
        raise ReplyShapeError(f"{what} holds a value that is not a code")
    return [x.strip("[]【】()（） ") for x in items]


def _text(value: Any, what: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ReplyShapeError(f"{what} is not text")
    return value


def check_reply(text: str, inputs: Inputs) -> tuple[Optional[Draft], int]:
    """(draft, dropped sentences). None: not JSON of the asked shape. Codes not shown in this prompt are dropped,
    and a sentence left with no cite is dropped. A sentence that cites the person's page gets the 「你寫到」 lead here.
    Raises ReplyShapeError when a field has the wrong type."""
    data = _parse_json(text)
    if data is None or not isinstance(data.get("sections"), list):
        return None, 0
    you_wrote = LOCALES[locale_of(inputs.locale)]["you_wrote"]
    guesses = {c for k, c in inputs.codes.items() if k.startswith("g")}
    dropped = 0
    total = 0
    seen: set[str] = set()
    sections: list[tuple[Optional[str], str, list[Sentence], bool]] = []
    for raw in data["sections"]:
        if not isinstance(raw, dict):
            raise ReplyShapeError("a section is not an object")
        sid = raw.get("id") if isinstance(raw.get("id"), str) else None
        heading = clip(_text(raw.get("heading"), "heading"), HEADING_CHARS)
        propose = raw.get("propose") is True
        sentences: list[Sentence] = []
        for code in _codes(raw.get("keep"), "keep"):
            kept = inputs.previous.get(code)
            # A kept sentence is copied as it was, cites and label included.
            if kept is not None and kept[1].id not in seen and len(sentences) < MAX_SENTENCES:
                seen.add(kept[1].id)
                sentences.append(kept[1])
        for item in _list(raw.get("sentences"), "sentences"):
            if not isinstance(item, dict) or not isinstance(item.get("text"), str):
                dropped += 1
                continue
            cites = tuple(dict.fromkeys(inputs.codes[c] for c in _codes(item.get("cites"), "cites")
                                        if c in inputs.codes))
            body = strip_markers(item["text"])
            if not cites or not body or len(body) > SENTENCE_CHARS or len(sentences) >= MAX_SENTENCES:
                dropped += 1
                continue
            if any(c.kind == "page" for c in cites) and not body.startswith(you_wrote):
                body = f"{you_wrote}：{body}" if inputs.locale == "zh-TW" else f"{you_wrote}: {body}"
            basis = (SELF_PAGE if any(c.kind == "page" for c in cites) else
                     GUESS if guesses & set(cites) else
                     CONVERSATION if any(c.kind == "msg" for c in cites) else CONFIRMED)
            sentences.append(Sentence(new_id("sen"), body, cites, basis))
        within: list[Sentence] = []
        for s in sentences:
            if total + len(s.text) > ARTICLE_CHARS:
                dropped += 1
                continue
            total += len(s.text)
            within.append(s)
        if not within:
            continue
        if len(sections) >= MAX_SECTIONS:
            dropped += len(within)
            continue
        sections.append((sid, heading, within, propose))
    return Draft(clip(_text(data.get("title"), "title"), TITLE_CHARS), sections), dropped


def proposal_key(text: str, cites: tuple[Cite, ...], inputs: Inputs) -> str:
    """The proposal's text and what its inputs say now: an edited item or a new page version is a new key."""
    return sha({"text": text, "inputs": sorted(inputs.identities.get(c, c.key) for c in cites)})


@dataclass
class Merged:
    sections: tuple[Section, ...]
    #: Sentences that found no place.
    lost: int
    #: Sai's sections and the proposals this run made. Neither: the run has nothing to write.
    sai: list[Section]
    proposals: dict[str, Proposal]


def merge(latest: Optional[PortraitVersion], draft: Draft, inputs: Inputs, checker: Checker) -> Merged:
    """Run against the latest version at write time, not the one the prompt saw: a section the person changed in
    the meantime stays theirs. A proposal from an earlier run stays only while its cites stand."""
    current = list(latest.sections) if latest else []
    by_id = {s.id: s for s in current}
    sai: list[Section] = []
    proposals: dict[str, Proposal] = {}
    lost = 0
    used_ids: set[str] = set()
    version_no = (latest.version + 1) if latest else 1
    for sid, heading, sentences, propose in draft.sections:
        now = by_id.get(sid) if sid else None
        if now is not None and now.author == AUTHOR_USER:
            # Only an explicit proposal for a section the person wrote; anything else for it is dropped.
            if propose and sid in inputs.locked:
                text = (" " if inputs.locale == "en" else "").join(s.text for s in sentences)
                cites = tuple(dict.fromkeys(c for s in sentences for c in s.cites))
                key = proposal_key(text, cites, inputs)
                if key != now.dismissed_key and text != now.text:
                    proposals[sid] = Proposal(heading or now.heading, text, key, version_no, cites)
            else:
                lost += len(sentences)
            continue
        if sid in inputs.locked:  # proposed for a section that is no longer the person's: ignore
            lost += len(sentences)
            continue
        keep_id = sid if (sid in inputs.sai_ids and now is not None and sid not in used_ids) else None
        new_id_ = keep_id or new_id("sec")
        used_ids.add(new_id_)
        rev = 1
        if keep_id:
            same = now.heading == heading and [s.id for s in now.sentences] == [s.id for s in sentences]
            rev = now.rev if same else now.rev + 1
        sai.append(Section(new_id_, heading, AUTHOR_SAI, rev, tuple(sentences)))

    def earlier(s: Section) -> Optional[Proposal]:
        return s.proposal if checker.stands(s.proposal) else None

    # The person's sections keep their place; Sai's new sections fill the rest in the model's order.
    mine = {i: replace(s, proposal=proposals.get(s.id) or earlier(s)) for i, s in enumerate(current)
            if s.author == AUTHOR_USER}
    # A run that only proposed keeps Sai's current sections; it must never write an article without them.
    sai_left = list(sai) or [s for s in current if s.author == AUTHOR_SAI]
    final: list[Section] = []
    for pos in range(len(sai_left) + len(mine)):
        if pos in mine:
            final.append(mine.pop(pos))
        elif sai_left:
            final.append(sai_left.pop(0))
        else:
            final.append(mine.pop(min(mine)))
    return Merged(tuple(final), lost, sai, proposals)

"""SOURCE_GROUNDED admission (KNOWLEDGE-TRUST-002).

A source in the turn, a citation, or Sai's own answer is not grounding. An
item keeps SOURCE_GROUNDED only when it names an acquired material, quotes a
passage that is in it, and every figure in the claim is in the quote, because
a real but irrelevant quote would otherwise carry a fabricated number.

The check does not judge truth. The material's authority travels unchanged,
and the caller downgrades a failure to ASSISTANT_INFERENCE.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Any

#: How much source text one growth pass may be shown, across all materials.
MATERIAL_BUDGET_CHARS = 12_000
MIN_QUOTE_CHARS = 4
NON_GROUNDING_KINDS = frozenset({"vision_description"})
MAX_QUOTE_CHARS = 400

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


@dataclass(frozen=True)
class SourceMaterial:
    """What a source actually contained, as shown to the extractor."""

    id: str
    ref: str
    title: str
    authority: str
    kind: str
    text: str
    #: RUNTIME-CHAT-003B: the PDF page this material is; all pages share one
    #: file-level ref. None without pages, or on a returned support whose
    #: quote is on several pages.
    page: int | None = None
    #: RUNTIME-CHAT-003E: the immutable snapshot this text came from, kept by a
    #: durable Candidate so its provenance stays resolvable. Attachments only.
    snapshot: dict[str, Any] | None = None
    #: SAI-518: the segments joined in `text`, as {id, start}. A quote must lie inside
    #: one of them: across two, the figure of one line supports a claim about the next.
    segments: tuple[dict[str, Any], ...] = ()

    def parts(self) -> list[str]:
        starts = [0, *(s["start"] for s in self.segments[1:])]
        return [self.text[a:b] for a, b in zip(starts, [*starts[1:], None])]

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "ref": self.ref, "title": self.title, "authority": self.authority,
                "kind": self.kind, "text": self.text, "page": self.page, "snapshot": self.snapshot,
                "segments": list(self.segments)}

    @staticmethod
    def from_dict(d: dict[str, Any]) -> SourceMaterial:
        page = d.get("page")
        return SourceMaterial(id=str(d.get("id")), ref=str(d.get("ref")), title=str(d.get("title") or ""),
                              authority=str(d.get("authority") or "UNKNOWN"), kind=str(d.get("kind") or ""),
                              text=str(d.get("text") or ""), page=int(page) if isinstance(page, int) else None,
                              snapshot=dict(d["snapshot"]) if isinstance(d.get("snapshot"), dict) else None,
                              segments=tuple(d.get("segments") or ()))


def normalize(text: str) -> str:
    """Width/case folded, with whitespace, punctuation and symbols removed."""
    folded = unicodedata.normalize("NFKC", text or "").casefold()
    return "".join(ch for ch in folded if not unicodedata.category(ch)[0] in ("Z", "P", "S", "C"))


# R-001: a cue earlier in the same sentence makes the quote someone's claim, a
# myth, a question or a condition, not what the source asserts.
# shortcut: a fixed en/zh cue list checked before the quote only; a cue inside or
# after the quote ("..., but trials found no benefit") is missed.
_FRAMING = re.compile(
    r"\b(?:claims?|claimed|alleges?|alleged|myths?|rumou?rs?|whether|if|insists?|insisted|supposedly|"
    r"purportedly)\b|宣稱|聲稱|號稱|據說|傳言|謠言|迷思|是否|如果|假如|假設",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"[.!?;。！？；\n]")


def framing(text: str) -> bool:
    """Whether a text reports a claim, a myth, a question or a condition, by the same cue list."""
    return bool(_FRAMING.search(text) or "?" in text or "？" in text)


def flatten(text: str) -> tuple[str, list[int]]:
    """`text` normalized, and where each kept character stands in it."""
    folded = {ch: normalize(ch) for ch in set(text or "")}
    kept = [(c, i) for i, ch in enumerate(text or "") for c in folded[ch]]
    return "".join(c for c, _i in kept), [i for _c, i in kept]


_flat = lru_cache(maxsize=4)(flatten)  # many quotes of one long source are looked up in a row


def find_quote(
    text: str, quote: str, flat_of: Callable[[str], tuple[str, list[int]]] = _flat
) -> tuple[int, int] | None:
    """(start, end) of the first `quote` in `text`, matched as check_support does: width, case, spaces and punctuation
    do not count. The default `flat_of` keeps the last few texts."""
    at = text.find(quote) if quote else -1
    if at >= 0:
        return at, at + len(quote)
    wanted = normalize(quote)
    flat, raw_at = flat_of(text) if wanted else ("", [])
    at = flat.find(wanted) if flat else -1
    return (raw_at[at], raw_at[at + len(wanted) - 1] + 1) if at >= 0 else None


def _framed(text: str, nq: str) -> bool:
    flat, raw_at = _flat(text)
    starts = [m.start() for m in re.finditer(re.escape(nq), flat)]
    if not starts:
        return False
    for s in starts:
        before = text[:raw_at[s]]
        tail = before[max((m.end() for m in _SENTENCE_END.finditer(before)), default=0):]
        if not _FRAMING.search(tail):
            return False
    return True


def figures(text: str) -> set[str]:
    return {m.group(0).replace(",", "") for m in _NUMBER.finditer(unicodedata.normalize("NFKC", text or ""))}


def check_support(
    claim: str,
    source_id: Any,
    quote: Any,
    materials: list[SourceMaterial],
) -> tuple[SourceMaterial | None, str | None]:
    """(the supporting material, None) or (None, why it is not supported).

    RUNTIME-CHAT-003B: naming one page's material (M2) searches that page only.
    Naming the file ref searches every page, and the returned material keeps a
    page only when the quote is on exactly one of them.
    """
    if not materials:
        return None, "no source material was acquired for this pass"
    wanted = str(source_id or "").strip().strip("[]")
    named = [m for m in materials if wanted and wanted == m.id] or \
        [m for m in materials if wanted and wanted == m.ref]
    if not named:
        return None, f"names no acquired source ({wanted or 'none given'})"
    # RUNTIME-CHAT-003C: quoting a model's image description back is
    # self-corroboration, never support.
    named = [m for m in named if m.kind not in NON_GROUNDING_KINDS]
    if not named:
        return None, "a model's visual description is an interpretation, not a source"
    q = str(quote or "").strip()
    nq = normalize(q)
    if len(nq) < MIN_QUOTE_CHARS or len(q) > MAX_QUOTE_CHARS:
        return None, "no usable supporting quote"
    found = [(m, part) for m in named for part in m.parts() if nq in normalize(part)]
    if not found:
        return None, f"the quote is not in {named[0].id}"
    stated = [m for m, part in found if not _framed(part, nq)]
    if not stated:
        return None, "the quote is framed in the source as a claim, myth, question or condition"
    missing = sorted(figures(claim) - figures(q))
    if missing:
        return None, f"figures not in the quote: {', '.join(missing[:5])}"
    if len({m.page for m in stated}) > 1:
        return replace(stated[0], id="|".join(m.id for m in stated), page=None), None
    return stated[0], None


def segment_id_for_quote(segments: list[Any], quote: Any) -> str | None:
    """The id of the first segment that contains this quote.

    Matching uses the same whitespace and width folding as a support check.
    A quote that is not in any segment returns None.
    """
    q = str(quote or "").strip()
    folded = normalize(q)
    if len(folded) < MIN_QUOTE_CHARS or len(q) > MAX_QUOTE_CHARS:
        return None
    for seg in segments:
        if isinstance(seg, dict):
            sid = str(seg.get("id") or "")
            text = str(seg.get("text") or "")
        else:
            sid = str(getattr(seg, "id", "") or "")
            text = str(getattr(seg, "text", "") or "")
        if sid and folded in normalize(text):
            return sid
    return None


def quote_in_segment(segments: list[Any], quote: Any, segment_id: str | None = None) -> bool:
    """Whether this quote occurs in the corresponding segment.

    A real segment id is searched on its own. An id this pass did not produce
    is ignored, and the quote may sit in any segment. Whitespace and
    punctuation may differ. Nothing fuzzier matches.
    """
    wanted = str(segment_id or "").strip()
    chosen = segments
    if wanted:
        narrowed: list[Any] = []
        for seg in segments:
            sid = str(seg.get("id") if isinstance(seg, dict) else getattr(seg, "id", "") or "")
            if sid == wanted:
                narrowed.append(seg)
        if narrowed:
            chosen = narrowed
    return segment_id_for_quote(chosen, quote) is not None


def bounded_materials(materials: list[SourceMaterial], budget: int = MATERIAL_BUDGET_CHARS) -> list[SourceMaterial]:
    """Share the budget evenly; short materials give their unused share back."""
    if not materials:
        return []
    out: list[SourceMaterial] = []
    remaining = budget
    for i, m in enumerate(materials):
        share = remaining // (len(materials) - i)
        text = m.text[:share]
        remaining -= len(text)
        out.append(replace(m, text=text))
    return out


__all__ = [
    "MATERIAL_BUDGET_CHARS",
    "SourceMaterial",
    "bounded_materials",
    "check_support",
    "figures",
    "find_quote",
    "flatten",
    "framing",
    "normalize",
    "quote_in_segment",
    "segment_id_for_quote",
]

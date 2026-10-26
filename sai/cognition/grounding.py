"""SOURCE_GROUNDED admission (KNOWLEDGE-TRUST-002).

Source presence in a turn is not grounding. Citation presence is not
grounding. Assistant output is not source evidence. A proposed item may keep
origin SOURCE_GROUNDED only when it names the source material it came from
AND quotes a short passage that is really in that material:

  * the quote must occur in the material (normalized: case, width, spaces
    and punctuation ignored — nothing semantic)
  * every figure in the claim (a year, a count, an amount) must occur in the
    quote, because a fabricated number is exactly what a real-but-irrelevant
    quote would otherwise launder

That is a deterministic check against what Sai actually acquired, not a
judgement of truth: the source itself can still be wrong, and its authority
(MODEL_DERIVED transcript, unverified web page…) travels unchanged. Anything
that fails is not dropped by this module — the caller downgrades it to
ASSISTANT_INFERENCE, which may still be a concept but never evidence.

Adapter-neutral: a material is just (id, ref, title, authority, kind, text).
Web pages, transcripts, title-only video metadata, retrieved Workspace
excerpts, and later PDFs, OCR or vision output all arrive the same way, each
with its own authority.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from typing import Any, Optional

#: How much source text one growth pass may be shown, across all materials.
MATERIAL_BUDGET_CHARS = 12_000  # = the Read-Now prompt budget: growth sees what the answer saw
MIN_QUOTE_CHARS = 4
#: Material kinds that may inform growth but can never support SOURCE_GROUNDED.
NON_GROUNDING_KINDS = frozenset({"vision_description"})
MAX_QUOTE_CHARS = 400

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


@dataclass(frozen=True)
class SourceMaterial:
    """What a source actually contained, as shown to the extractor."""

    id: str  # M1, M2… — the handle the extractor must cite
    ref: str  # provider:external_id / source id — what provenance records
    title: str
    authority: str
    kind: str  # web | youtube | youtube_metadata | workspace | file …
    text: str
    #: RUNTIME-CHAT-003B: the PDF page this material IS (all pages share one
    #: file-level ref). None for anything without pages — or, on a returned
    #: support, when the quote is on several pages and no single one is proven.
    page: Optional[int] = None
    #: RUNTIME-CHAT-003E: which immutable snapshot representation this text is
    #: ({attachment_id, snapshot_version, text_hash, representation}) — what a
    #: durable Candidate keeps so its provenance stays resolvable. Attachments only.
    snapshot: Optional[dict[str, Any]] = None

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "ref": self.ref, "title": self.title, "authority": self.authority,
                "kind": self.kind, "text": self.text, "page": self.page, "snapshot": self.snapshot}

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "SourceMaterial":
        page = d.get("page")
        return SourceMaterial(id=str(d.get("id")), ref=str(d.get("ref")), title=str(d.get("title") or ""),
                              authority=str(d.get("authority") or "UNKNOWN"), kind=str(d.get("kind") or ""),
                              text=str(d.get("text") or ""), page=int(page) if isinstance(page, int) else None,
                              snapshot=dict(d["snapshot"]) if isinstance(d.get("snapshot"), dict) else None)


def normalize(text: str) -> str:
    """Width/case folded, with whitespace, punctuation and symbols removed."""
    folded = unicodedata.normalize("NFKC", text or "").casefold()
    return "".join(ch for ch in folded if not unicodedata.category(ch)[0] in ("Z", "P", "S", "C"))


# R-001: words in the same sentence, just before a quote, that make it someone's
# claim, a myth, a question or a condition — not what the source asserts.
# shortcut: a fixed cue list (en/zh), prefix only; a framing cue inside the quote
# itself or after it ("…, but trials found no benefit") is not seen.
_FRAMING = re.compile(
    r"\b(?:claims?|claimed|alleges?|alleged|myths?|rumou?rs?|whether|if|insists?|insisted|supposedly|"
    r"purportedly)\b|宣稱|聲稱|號稱|據說|傳言|謠言|迷思|是否|如果|假如|假設", re.I)
_SENTENCE_END = re.compile(r"[.!?;。！？；\n]")


def _framed(text: str, nq: str) -> bool:
    """Every occurrence of the normalized quote `nq` in `text` follows a framing cue."""
    chars: list[str] = []
    raw_at: list[int] = []  # raw index of each normalized char
    for i, ch in enumerate(text or ""):
        for c in normalize(ch):
            chars.append(c)
            raw_at.append(i)
    flat = "".join(chars)
    starts = [m.start() for m in re.finditer(re.escape(nq), flat)]
    if not starts:
        return False  # per-char folding differs from the whole-text one: no evidence of framing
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
) -> tuple[Optional[SourceMaterial], Optional[str]]:
    """(the supporting material, None) or (None, why it is not supported).

    Page-specific provenance requires page-specific support (RUNTIME-CHAT-003B):
    naming one page's material (M2) searches that page only; naming the file
    ref searches every page, and the returned material keeps a page only when
    the quote is on exactly one of them — otherwise page is None (file-level).
    """
    if not materials:
        return None, "no source material was acquired for this pass"
    wanted = str(source_id or "").strip().strip("[]")
    named = [m for m in materials if wanted and wanted == m.id] or \
        [m for m in materials if wanted and wanted == m.ref]
    if not named:
        return None, f"names no acquired source ({wanted or 'none given'})"
    # RUNTIME-CHAT-003C: a model's description of an image is its own
    # interpretation. Quoting it back is self-corroboration, never support.
    named = [m for m in named if m.kind not in NON_GROUNDING_KINDS]
    if not named:
        return None, "a model's visual description is an interpretation, not a source"
    q = str(quote or "").strip()
    nq = normalize(q)
    if len(nq) < MIN_QUOTE_CHARS or len(q) > MAX_QUOTE_CHARS:
        return None, "no usable supporting quote"
    found = [m for m in named if nq in normalize(m.text)]
    if not found:
        return None, f"the quote is not in {named[0].id}"
    found = [m for m in found if not _framed(m.text, nq)]
    if not found:
        return None, "the quote is framed in the source as a claim, myth, question or condition"
    missing = sorted(figures(claim) - figures(q))
    if missing:
        return None, f"figures not in the quote: {', '.join(missing[:5])}"
    if len({m.page for m in found}) > 1:
        # The same words on several pages: the file supports it, no page does
        # uniquely. Never let the first match stand in for a page.
        return replace(found[0], id="|".join(m.id for m in found), page=None), None
    return found[0], None


def segment_id_for_quote(segments: list[Any], quote: Any) -> Optional[str]:
    """The id of the first segment that contains this quote.

    Matching uses the same whitespace and width folding as a support check.
    A quote that is not in any segment returns None. This function does not
    discard the item.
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


def quote_in_segment(segments: list[Any], quote: Any, segment_id: Optional[str] = None) -> bool:
    """Whether this quote occurs in the corresponding segment.

    A real segment id is searched on its own. An id this pass did not produce
    is ignored, and the quote may sit in any segment. Whitespace and
    punctuation may differ. Nothing fuzzier matches. This does not discard.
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
    "normalize",
    "quote_in_segment",
    "segment_id_for_quote",
]

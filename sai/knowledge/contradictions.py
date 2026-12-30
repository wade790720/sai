"""Contradictions between the Owner's sources, written as counter evidence on the claim contract (ADR-112 §9 item 3).

A pair is a claim and a supporting quote of another claim whose wording shares enough content words with it,
in any region. The quote becomes counter evidence only through ClaimStore.add_evidence with counter_quote_check, and it
counts as a counter only when a model said CONTRADICTED (ADR-137). There is no separate confidence.

- `to_ask` lists the related pairs that name the same times and conditions and that no model has answered, for the
  Owner-started model check (claim_check). No local check leaves a pair out: 票價一百二十元 and 票價 150 元 differ in a way
  the literal rules cannot read. The model's answer on each pair is written, so a checked pair is not sent again.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Sequence
from typing import Any

from sai.knowledge.claim_meaning import ASK, MIN_SHARED, related
from sai.knowledge.claim_models import claim_keys
from sai.knowledge.claims import MAX_QUOTE, SUPPORTED, Claim, ClaimStore, EvidenceView, counter_quote_check
from sai.runtime import support
from sai.runtime import understand_numbers as numbers

_PERIODS = re.compile(
    r"[春夏秋冬](?:天|季)|早上|上午|中午|下午|傍晚|晚上|夜間|夜裡|白天|凌晨|清晨|平日|週末|周末|假日|工作日|"
    r"(?:週|周|星期|禮拜)[一二三四五六日天]|"
    r"\b(?:spring|summer|autumn|fall|winter|morning|afternoon|evening|night|weekdays?|weekends?|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?\b",
    re.IGNORECASE,
)


def differs(a: str, b: str) -> str | None:
    """'time' or 'condition' when the two wordings speak of another period or another condition, else None."""
    ga, gb = support.claim_guard(a), support.claim_guard(b)
    pa, pb = ({m.group(0).lower() for m in _PERIODS.finditer(t)} for t in (a, b))
    if set(ga["times"]) != set(gb["times"]) or pa != pb:
        return "time"
    if set(ga["conditions"]) != set(gb["conditions"]):
        return "condition"
    return None


def _has(claim: Claim, ev: EvidenceView) -> bool:
    return any(
        c.current
        and c.model_label
        and (c.ref.source_id, c.ref.segment_id, c.ref.quote)
        == (ev.ref.source_id, ev.ref.segment_id, ev.ref.quote[:MAX_QUOTE])
        for c in claim.counter
    )


def _related(texts: list[str]) -> dict[tuple[int, int], float]:
    """The related pairs, read as written and again without the numerals: 一百二十元 shares no word with 150 元."""
    out: dict[tuple[int, int], float] = {}
    for reading in (texts, [numbers.without_numerals(text) for text in texts]):
        for n, m, near in related(reading):
            out[n, m] = max(near, out.get((n, m), 0.0))
    return out


def _asked(claims: Sequence[Claim], rows: Iterable[dict[str, Any]]) -> dict[tuple[int, int], float]:
    """The pairs of these rows of an earlier `to_ask`, in the same order."""
    at = {c.id: n for n, c in enumerate(claims)}
    holder = {e.id: n for n, c in enumerate(claims) for e in c.support}
    pairs = ((at.get(claim_id), holder.get(ev.id)) for claim_id, ev in (row["pair"] for row in rows))
    return {(n, m): 0.0 for n, m in pairs if n is not None and m is not None}


def _pairs(
    claims: Sequence[Claim], region_id: str | None = None, rows: Iterable[dict[str, Any]] | None = None
) -> list[tuple[float, Claim, Claim, EvidenceView]]:
    out = []
    found = _related([c.text for c in claims]) if rows is None else _asked(claims, rows)
    for (n, m), near in found.items():
        a, b = claims[n], claims[m]
        if region_id and region_id not in a.region_ids and region_id not in b.region_ids:
            continue
        own = {e.ref.independence_key for e in a.support}
        for ev in b.support:
            if (
                ev.current
                and ev.quote_check.get("label") == SUPPORTED
                and ev.ref.independence_key not in own
                and not _has(a, ev)
            ):
                out.append((near, a, b, ev))
    out.sort(key=lambda row: -row[0])
    return out


def _counter(library: Any, ev: EvidenceView) -> tuple[Any, dict[str, Any]] | None:
    ref = ev.ref.model_copy(update={"origin": "contradiction"})
    check = counter_quote_check(library._text(ref.source_id), ref.quote, source_id=ref.source_id)
    return (ref, check) if check["label"] == SUPPORTED else None


def _add(store: ClaimStore, library: Any, claim_id: str, ev: EvidenceView) -> str | None:
    got = _counter(library, ev)
    if got is None:
        return None
    claim = store.add_evidence(claim_id, "counter", *got)
    return next((c.id for c in claim.counter if c.current and (c.ref.source_id, c.ref.segment_id, c.ref.quote) ==
                 (got[0].source_id, got[0].segment_id, got[0].quote[:MAX_QUOTE])), None)


def _pair_id(claim: Claim, evidence_id: str) -> str:
    text_key, _guard, guard_key = claim_keys(claim.text)
    return hashlib.sha256(f"{claim.id}|{text_key}|{guard_key}|{evidence_id}".encode("utf-8")).hexdigest()[:16]


def to_ask(
    store: ClaimStore,
    region_id: str,
    again: Iterable[dict[str, Any]] | None = None,
    claims: Sequence[Claim] | None = None,
) -> list[dict[str, Any]]:
    """The pairs touching this region that a consented model may judge, in support.model_check's shape. No cap: claim_check
    sends them in batches, as it does the support check. `again` are rows of an earlier call: only their pairs are read.
    `claims` are the askable ones of just now."""
    rows = []
    around: dict[str, str | None] = {}
    read = support.source_texts(store.library)
    for _near, a, b, ev in _pairs(store.askable() if claims is None else claims, region_id, again):
        if differs(a.text, b.text):
            continue
        if ev.id not in around:
            around[ev.id] = support.context_of(store.library, ev.ref, read)
        rows.append(
            {
                "id": _pair_id(a, ev.id),
                "text": a.text,
                "citations": [{"quote": ev.ref.quote, "context": around[ev.id]}],
                "support": {"checks": support.local_checks(a.text, ev.ref.quote, ev.ref.context)},
                "pair": (a.id, ev),
            }
        )
    return rows


def writer(store: ClaimStore, library: Any):
    """Writes one model answer: the quote as counter evidence on the claim, then the model's label on it."""
    def write(row: dict[str, Any], label: str, model: str) -> None:
        claim_id, ev = row["pair"]
        evidence_id = _add(store, library, claim_id, ev)
        if evidence_id:
            store.set_support(evidence_id, label, model, support.SUPPORT_VERSION)
    return write


__all__ = ["ASK", "MIN_SHARED", "differs", "to_ask", "writer"]

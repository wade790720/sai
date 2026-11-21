"""Contradictions between the Owner's sources, written as counter evidence on the claim contract (ADR-112 §9 item 3).

A pair is a claim and a supporting quote of another claim whose wording shares enough content words with it, in
in any region. The quote becomes counter evidence only through ClaimStore.add_evidence with counter_quote_check, and it
counts as a counter only when support.combine says CONTRADICTED. There is no separate confidence.

- `record_local` runs after essence writes claims and calls no model. It writes a pair only when the local checks
  are CONTRADICTED, both wordings name the same times, periods and conditions, and both have the same content
  words, so only a number or a negation sets them apart. Two amounts that may both hold (3 times a week,
  5 times a week) still pass: a known limit, written in claims.yaml.
- `to_ask` lists the related pairs that local checks leave open and that name the same times and conditions, for
  the Owner-started model check (claim_check). The model's answer on each pair is written, so a checked pair is
  not sent again.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Optional

from sai.knowledge.claims import MAX_QUOTE, SUPPORTED, Claim, ClaimStore, EvidenceView, claim_keys, counter_quote_check
from sai.runtime import support

#: Shared content words over the smaller wording's: a pair worth asking a model about.
ASK = 0.3
MIN_SHARED = 2

#: Periods support.claim_guard does not key claims by: seasons, parts of the day, weekdays and weekends.
_PERIODS = re.compile(
    r"[春夏秋冬](?:天|季)|早上|上午|中午|下午|傍晚|晚上|夜間|夜裡|白天|凌晨|清晨|平日|週末|周末|假日|工作日|"
    r"(?:週|周|星期|禮拜)[一二三四五六日天]|"
    r"\b(?:spring|summer|autumn|fall|winter|morning|afternoon|evening|night|weekdays?|weekends?|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?\b", re.I)


def _overlap(ca: set[str], cb: set[str]) -> float:
    shared = len(ca & cb)
    return shared / min(len(ca), len(cb)) if shared >= MIN_SHARED else 0.0


def differs(a: str, b: str) -> Optional[str]:
    """'time' or 'condition' when the two wordings speak of another period or another condition, else None."""
    ga, gb = support.claim_guard(a), support.claim_guard(b)
    pa, pb = ({m.group(0).lower() for m in _PERIODS.finditer(t)} for t in (a, b))
    if set(ga["times"]) != set(gb["times"]) or pa != pb:
        return "time"
    if set(ga["conditions"]) != set(gb["conditions"]):
        return "condition"
    return None


def _has(claim: Claim, ev: EvidenceView) -> bool:
    return any(c.current and (c.ref.source_id, c.ref.segment_id, c.ref.quote) ==
               (ev.ref.source_id, ev.ref.segment_id, ev.ref.quote[:MAX_QUOTE]) for c in claim.counter)


def _pairs(claims: list[Claim], region_id: Optional[str] = None) -> list[tuple[float, Claim, Claim, EvidenceView]]:
    """(overlap, claim, other claim, the other's quote), closest first. A source never counters a claim it supports."""
    out = []
    words = {c.id: support._content(c.text) for c in claims}
    for a in claims:
        own = {e.ref.independence_key for e in a.support}
        for b in claims:
            if a.id == b.id or (region_id and region_id not in a.region_ids and region_id not in b.region_ids):
                continue
            near = _overlap(words[a.id], words[b.id])
            if near < ASK:
                continue
            for ev in b.support:
                if (ev.current and ev.quote_check.get("label") == SUPPORTED and ev.ref.independence_key not in own
                        and not _has(a, ev)):
                    out.append((near, a, b, ev))
    out.sort(key=lambda row: -row[0])
    return out


def _counter(library: Any, ev: EvidenceView) -> Optional[tuple[Any, dict[str, Any]]]:
    """The quote as a counter ref and its counter quote check, or None when the quote is no longer in its source."""
    ref = ev.ref.model_copy(update={"origin": "contradiction"})
    check = counter_quote_check(library._text(ref.source_id), ref.quote, source_id=ref.source_id)
    return (ref, check) if check["label"] == SUPPORTED else None


def _add(store: ClaimStore, library: Any, claim_id: str, ev: EvidenceView) -> Optional[str]:
    """Writes the quote as counter evidence on the claim; returns its evidence id, or None when the quote is no
    longer in its source."""
    got = _counter(library, ev)
    if got is None:
        return None
    claim = store.add_evidence(claim_id, "counter", *got)
    return next((c.id for c in claim.counter if c.current and (c.ref.source_id, c.ref.segment_id, c.ref.quote) ==
                 (got[0].source_id, got[0].segment_id, got[0].quote[:MAX_QUOTE])), None)


def record_local(library: Any) -> dict[str, int]:
    """The local pass over the whole library, written as one op. Returns the rows written and the CONTRADICTED
    pairs it left out, by reason: another time or period, another condition, other content words."""
    store = ClaimStore.for_library(library)
    out = {"written": 0, "time": 0, "condition": 0, "wording": 0}
    items = []
    for _near, a, b, ev in _pairs(store.list()):
        label, _by = support.combine(support.local_checks(a.text, ev.ref.quote, ev.ref.context))
        if label != support.CONTRADICTED:
            continue
        why = differs(a.text, b.text) or (None if support._content(a.text) == support._content(b.text) else "wording")
        if why:
            out[why] += 1
            continue
        got = _counter(library, ev)
        if got:
            items.append((a.id, "counter", *got))
    out["written"] = len(store.add_evidence_many(items)) if items else 0
    return out


def _pair_id(claim: Claim, evidence_id: str) -> str:
    """Binds the claim's current wording too: a correction between preview and consent changes the scope."""
    text_key, _guard, guard_key = claim_keys(claim.text)
    return hashlib.sha256(f"{claim.id}|{text_key}|{guard_key}|{evidence_id}".encode("utf-8")).hexdigest()[:16]


def to_ask(store: ClaimStore, region_id: str) -> list[dict[str, Any]]:
    """The pairs touching this region that a consented model may judge, in support.model_check's shape. A pair whose
    local checks failed firmly is left out: a model cannot raise it. No cap: claim_check sends them in batches, as it
    does the support check."""
    rows = []
    for _near, a, b, ev in _pairs(store.list(), region_id):
        if differs(a.text, b.text):
            continue
        checks = support.local_checks(a.text, ev.ref.quote, ev.ref.context)
        rows.append({"id": _pair_id(a, ev.id), "text": a.text, "citations": [{"quote": ev.ref.quote}],
                     "support": {"checks": checks}, "pair": (a.id, ev)})
    # support.to_ask caps one model call at MAX_MODEL_CLAIMS; ask it row by row so the cap does not cut the plan.
    return [r for r in rows if support.to_ask([r])]


def writer(store: ClaimStore, library: Any):
    """Writes one model answer: the quote as counter evidence on the claim, then the model's label on it."""
    def write(row: dict[str, Any], label: str, model: str) -> None:
        claim_id, ev = row["pair"]
        evidence_id = _add(store, library, claim_id, ev)
        if evidence_id:
            store.set_support(evidence_id, label, model, support.SUPPORT_VERSION)
    return write


__all__ = ["ASK", "differs", "record_local", "to_ask", "writer"]

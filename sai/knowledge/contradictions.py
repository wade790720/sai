"""Contradictions between the Owner's sources, written as counter evidence on the claim contract (ADR-112 §9 item 3).

A pair is a claim and a supporting quote of another claim whose wording shares enough content words with it, in
any topic. The quote becomes counter evidence only through ClaimStore.add_evidence with counter_quote_check, and it
counts as a counter only when support.combine says CONTRADICTED. There is no separate confidence.

- `record_local` runs after essence writes claims and calls no model. It writes a pair only when the two wordings
  are close, the local checks are firmly CONTRADICTED, and both wordings name the same conditions and times: two
  sources that speak of another period or another condition are not a contradiction.
- `to_ask` lists the related pairs that local checks leave open, for the Owner-started model check (claim_check).
  The model's answer on each pair is written, so a checked pair is not sent again.
"""

from __future__ import annotations

import hashlib
from typing import Any, Optional

from sai.knowledge.claims import MAX_QUOTE, SUPPORTED, Claim, ClaimStore, EvidenceView, counter_quote_check
from sai.runtime import support

#: Shared content words over the smaller wording's: a pair to write locally, and a pair worth asking a model about.
LOCAL, ASK = 0.6, 0.3
MIN_SHARED = 2


def _overlap(ca: set[str], cb: set[str]) -> float:
    shared = len(ca & cb)
    return shared / min(len(ca), len(cb)) if shared >= MIN_SHARED else 0.0


def differs(a: str, b: str) -> Optional[str]:
    """'time' or 'condition' when the two wordings speak of another period or another condition, else None."""
    ga, gb = support.claim_guard(a), support.claim_guard(b)
    if set(ga["times"]) != set(gb["times"]):
        return "time"
    if set(ga["conditions"]) != set(gb["conditions"]):
        return "condition"
    return None


def _has(claim: Claim, ev: EvidenceView) -> bool:
    return any(c.current and (c.ref.source_id, c.ref.segment_id, c.ref.quote) ==
               (ev.ref.source_id, ev.ref.segment_id, ev.ref.quote[:MAX_QUOTE]) for c in claim.counter)


def _pairs(claims: list[Claim], topic_id: Optional[str] = None) -> list[tuple[float, Claim, Claim, EvidenceView]]:
    """(overlap, claim, other claim, the other's quote), closest first. A source never counters a claim it supports."""
    out = []
    words = {c.id: support._content(c.text) for c in claims}
    for a in claims:
        own = {e.ref.independence_key for e in a.support}
        for b in claims:
            if a.id == b.id or (topic_id and topic_id not in a.topic_ids and topic_id not in b.topic_ids):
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


def _add(store: ClaimStore, library: Any, claim_id: str, ev: EvidenceView) -> Optional[str]:
    """Writes the quote as counter evidence on the claim; returns its evidence id, or None when the quote is no
    longer in its source."""
    ref = ev.ref.model_copy(update={"origin": "contradiction"})
    check = counter_quote_check(library._text(ref.source_id), ref.quote, source_id=ref.source_id)
    if check["label"] != SUPPORTED:
        return None
    claim = store.add_evidence(claim_id, "counter", ref, check)
    return next((c.id for c in claim.counter if c.current and (c.ref.source_id, c.ref.segment_id, c.ref.quote) ==
                 (ref.source_id, ref.segment_id, ref.quote[:MAX_QUOTE])), None)


def record_local(library: Any) -> dict[str, int]:
    """The local pass over the whole library. Returns what it wrote and what it left out, by reason."""
    store = ClaimStore.for_library(library)
    out = {"written": 0, "time": 0, "condition": 0}
    for near, a, b, ev in _pairs(store.list()):
        if near < LOCAL:
            continue
        label, _by = support.combine(support.local_checks(a.text, ev.ref.quote, ev.ref.context))
        if label != support.CONTRADICTED:
            continue
        why = differs(a.text, b.text)
        if why:
            out[why] += 1
            continue
        if _add(store, library, a.id, ev):
            out["written"] += 1
    return out


def _pair_id(claim_id: str, evidence_id: str) -> str:
    return hashlib.sha256(f"{claim_id}|{evidence_id}".encode("utf-8")).hexdigest()[:16]


def to_ask(store: ClaimStore, topic_id: str) -> list[dict[str, Any]]:
    """The pairs touching this topic that a consented model may judge, in support.model_check's shape. A pair whose
    local checks failed firmly is left out by support.to_ask: a model cannot raise it."""
    rows = []
    for _near, a, _b, ev in _pairs(store.list(), topic_id):
        checks = support.local_checks(a.text, ev.ref.quote, ev.ref.context)
        rows.append({"id": _pair_id(a.id, ev.id), "text": a.text, "citations": [{"quote": ev.ref.quote}],
                     "support": {"checks": checks}, "pair": (a.id, ev)})
    return support.to_ask(rows)


def writer(store: ClaimStore, library: Any):
    """Writes one model answer: the quote as counter evidence on the claim, then the model's label on it."""
    def write(row: dict[str, Any], label: str, model: str) -> None:
        claim_id, ev = row["pair"]
        evidence_id = _add(store, library, claim_id, ev)
        if evidence_id:
            store.set_support(evidence_id, label, model, support.SUPPORT_VERSION)
    return write


__all__ = ["ASK", "LOCAL", "differs", "record_local", "to_ask", "writer"]

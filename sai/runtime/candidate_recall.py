"""LIVING-003: Sai learns something and then uses it, so candidates reach the prompt.

They reach it in their own block, with their status on every line. Mixed into
the Workspace Knowledge block, a candidate the model proposed would be cited with
the same confidence as a document the person imported: Sai quoting itself back
as a source.

REJECTED candidates never appear. A candidate a person turned down must not come
back as support for the idea they rejected.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import islice
from math import ceil

from sai.cognition.candidates import (
    CandidateKind,
    KnowledgeCandidate,
    KnowledgeCandidateStore,
    grounding_status,
)
from sai.cognition.universe import UniverseRef
from sai.runtime.epistemics import candidate_status_note
from sai.runtime.fence import FENCE_RULE, fence, new_nonce
from sai.runtime.lexical_bridge import is_spaceless, scoring_tokens, spaceless_runs
from sai.text_fold import fold_script
from sai.vocabulary import CANDIDATE_STATUS, CONFIRMED_STATUS, OBSERVED_STATUS

MAX_CANDIDATES = 4

MIN_SCORE = 2.0

DEDUP_MIN_SCORE = 1.0

CANDIDATE_EXCERPT_CHARS = 220

RECALLABLE_KINDS = frozenset({CandidateKind.CONCEPT, CandidateKind.RELATION})

RECALLABLE_STATUSES = frozenset({CANDIDATE_STATUS, OBSERVED_STATUS, CONFIRMED_STATUS})

#: LIVING-004R: among items that already passed the relevance threshold, a
#: person-accepted item wins a tie, and only a tie: half a matching term, so
#: one more real match always outranks it. CONFIRMED is acceptance, not truth.
CONFIRMED_PREFERENCE = 0.5


@dataclass
class RecalledCandidate:
    id: str
    kind: str
    status: str
    title: str
    excerpt: str
    score: float
    provenance_origin: str | None = None
    #: RUNTIME-CHAT-003E: authority and representation of what a SOURCE_GROUNDED
    #: item rests on, so recall does not present it as plain fact.
    source_authority: str | None = None
    representation: str | None = None
    grounding: str | None = None
    challenges: dict[str, int] = field(default_factory=dict)
    challenge_authorities: list[str] = field(default_factory=list)

    def to_ref(self) -> dict[str, str]:
        return {"id": self.id, "kind": self.kind, "status": self.status}


def retrieve_candidates(
    *,
    request_text: str,
    owner: UniverseRef,
    store: KnowledgeCandidateStore,
    limit: int = MAX_CANDIDATES,
    min_score: float = MIN_SCORE,
    leave_out: Callable[[KnowledgeCandidate], bool] = lambda _candidate: False,
) -> list[RecalledCandidate]:
    """Lexically relevant, unrejected candidates for this universe.

    LIVING-003 adds no embeddings: a candidate that only a vector search could
    find is not one this layer should surface unasked.
    """
    query = scoring_tokens(request_text or "")
    if not query:
        return []

    picked: list[RecalledCandidate] = []
    question = fold_script(request_text)
    rows = store.list(owner=owner, limit=sys.maxsize)
    challenges = _challenges_by_target(rows)

    for candidate in rows:
        if candidate.kind not in RECALLABLE_KINDS:
            continue
        if candidate.status not in RECALLABLE_STATUSES:
            continue

        payload = candidate.payload or {}
        body = " ".join(
            str(v)
            for v in (
                candidate.title,
                payload.get("canonical_name"),
                # LIVING-004R: aliases (the Chinese name of an English concept,
                # say) are how a question in another language finds it.
                *[a for a in (payload.get("aliases") or []) if isinstance(a, str)],
                payload.get("description"),
                payload.get("notes"),
            )
            if v
        )
        folded = fold_script(body)
        lowered = folded.lower()
        # A shared term is always a substring too, and it scores at most 1. This skips most rows before the slow split.
        if sum(1 for _ in islice((t for t in query if t in lowered), ceil(min_score))) < min_score:
            continue
        shared = query & scoring_tokens(body)
        names = (candidate.title, payload.get("canonical_name"), *(payload.get("aliases") or []))
        relevance = float(_shared_terms(question, folded, [n for n in names if isinstance(n, str)], shared))
        if relevance < min_score or leave_out(candidate):
            continue
        score = relevance + (CONFIRMED_PREFERENCE if candidate.status == CONFIRMED_STATUS else 0.0)

        excerpt = str(payload.get("description") or candidate.title)[:CANDIDATE_EXCERPT_CHARS]
        linked = challenges.get(str(payload.get("id") or ""), {}) if candidate.kind is CandidateKind.CONCEPT else {}
        picked.append(
            RecalledCandidate(
                id=candidate.id,
                kind=candidate.kind.value,
                status=candidate.status,
                title=candidate.title,
                excerpt=excerpt,
                score=score,
                provenance_origin=str((candidate.provenance or {}).get("origin") or "") or None,
                source_authority=(candidate.provenance or {}).get("source_authority"),
                representation=(candidate.provenance or {}).get("representation"),
                grounding=grounding_status(candidate),
                challenges=dict(linked.get("counts") or {}),
                challenge_authorities=sorted(linked.get("authorities") or []),
            )
        )

    picked.sort(key=lambda c: c.score, reverse=True)
    # One per title, after the sort: the accepted item of a title outscores a newer proposal with the same words.
    by_title: dict[str, RecalledCandidate] = {}
    for c in picked:
        by_title.setdefault(str(c.title).strip().lower(), c)
    return list(by_title.values())[:limit]


def _shared_terms(question: str, body: str, names: list[str], shared: set[str]) -> int:
    """`question` and `body` are already folded."""
    bigrams = {t for t in shared if len(t) == 2 and all(is_spaceless(c) for c in t)}
    if not bigrams:
        return len(shared)
    starting: dict[str, list[str]] = {}
    for g in bigrams:
        starting.setdefault(g[0], []).append(g)
    parent = {g: g for g in bigrams}

    def root(g: str) -> str:
        while parent[g] != g:
            g = parent[g]
        return g

    for left in bigrams:
        for right in starting.get(left[1], ()):
            joined = left + right[1]
            if joined in body or joined in question:
                parent[root(left)] = root(right)

    whole_names = [
        n for n in (fold_script(name) for name in names) if len(n) >= 4 and spaceless_runs(n) == [n] and n in question
    ]
    words: dict[str, int] = {}
    for g in bigrams:
        words.setdefault(root(g), 1)
    if whole_names:
        chained = [_chain_bigrams(t, bigrams) for t in (question, body)]
        for name in whole_names:
            r = root(name[:2])
            old = min(sum(root(g) == r for g in side) for side in chained)
            words[r] = max(words[r], min(len(name) // 2, old))
    return len(shared - bigrams) + sum(words.values())


def _chain_bigrams(text: str, bigrams: set[str]) -> set[str]:
    counted: set[str] = set()
    for run in spaceless_runs(text):
        i = 0
        while i < len(run) - 1:
            if run[i : i + 2] in bigrams:
                counted.add(run[i : i + 2])
                i += 2
            else:
                i += 1
    return counted


def _challenges_by_target(rows: list) -> dict[str, dict]:
    """LIVING-004R: CHALLENGES evidence per target, sorted by how each one is
    supported, never a bare count. REJECTED evidence is gone; an edited
    grounded record is the person's statement now (KNOWLEDGE-GOV-001)."""
    out: dict[str, dict] = {}
    for ev in rows:
        payload = ev.payload or {}
        if ev.kind is not CandidateKind.EVIDENCE or ev.status not in RECALLABLE_STATUSES:
            continue
        if payload.get("stance") != "CHALLENGES" or not payload.get("target_ref"):
            continue
        origin = (ev.provenance or {}).get("origin")
        state = grounding_status(ev)
        if state in ("QUOTE_CHECKED", "ACTIVATED_SOURCE"):
            bucket = "source_supported"
        elif state == "UNVERIFIED":
            bucket = "source_unverified"
        elif origin in ("USER_STATEMENT", "PERSONAL_OBSERVATION"):
            bucket = "user_raised"
        else:
            bucket = "sai_inference"
        entry = out.setdefault(str(payload["target_ref"]), {"counts": {}, "authorities": set()})
        entry["counts"][bucket] = entry["counts"].get(bucket, 0) + 1
        if bucket == "source_supported":
            entry["authorities"].add((ev.provenance or {}).get("source_authority") or "imported source")
    return out


def _challenge_note(item: RecalledCandidate) -> str:
    c = item.challenges
    if not c:
        return ""
    parts = []
    if c.get("source_supported"):
        n = c["source_supported"]
        parts.append(f"{n} record{'s' if n > 1 else ''} with a checked source quote "
                     f"({', '.join(item.challenge_authorities)})")
    if c.get("user_raised"):
        parts.append(f"{c['user_raised']} raised in conversation, not source-checked")
    if c.get("source_unverified"):
        parts.append(f"{c['source_unverified']} whose source was never verified")
    if c.get("sai_inference"):
        parts.append(f"{c['sai_inference']} from Sai's own earlier inference")
    return " (challenged by " + "; ".join(parts) + " — open questions, not settled either way)"


def format_candidates(items: list[RecalledCandidate]) -> str:
    """The prompt block. Every line carries the status.

    KNOWLEDGE-TRUST-001: CONFIRMED means the user accepted the item into their
    working model (user_acceptance), which is still not external verification,
    so it gets its own note instead of being lumped in with unconfirmed proposals.
    """
    if not items:
        return ""
    lines = [
        "Candidate Knowledge (things Sai itself proposed from earlier conversations or "
        "sources — not a source you may cite as evidence, and never [S1]/[S2]; those ids "
        "belong only to Workspace Knowledge above. Status varies per item: CANDIDATE/"
        "OBSERVED is NOT confirmed — an unconfirmed Sai proposal, useful only as a "
        "reminder of what you may have already noticed. CONFIRMED means the user "
        "explicitly accepted it into "
        "their own personal working model — treat it as the user's adopted view, but it "
        "is still not externally verified or scientifically proven. These items name no "
        "source, so one is never a row or an item in a table or list of books, notes or sources, "
        "and never gets a note such as 「尚未確認出處」. If you use one, use it outside such a table "
        "and say that it is your own suggestion (「這是我的建議」). Do not paste these "
        f"brackets into your answer. {FENCE_RULE}"
    ]
    nonce = new_nonce()
    for item in items:
        line = f"[{item.kind} | status={item.status}]"
        # KNOWLEDGE-TRUST-002: Sai's own inference stays a hypothesis however
        # often it is recalled or whether the user confirmed it.
        if item.provenance_origin == "ASSISTANT_INFERENCE":
            line += " (Sai's own earlier inference — a hypothesis, never evidence or a source)"
        elif item.provenance_origin == "SOURCE_GROUNDED" and item.source_authority == "MODEL_DERIVED":
            line += (" (grounded only in a vision model's transcription of an image the user sent — "
                     "the transcription may misread; it does not prove what the image shows)")
        elif item.provenance_origin == "SOURCE_GROUNDED" and item.source_authority == "USER_SUPPLIED":
            line += " (from a file the user supplied — what the file says, not externally verified)"
        elif item.grounding == "UNVERIFIED":
            # LIVING-004R / I4: 「來源尚未核驗」 applies at read time only; the row is untouched.
            line += (" (its source was never verified — treat it as an unchecked note, not as what "
                     "a source says)")
        line += _challenge_note(item)
        if item.status == CONFIRMED_STATUS:
            line += f" ({candidate_status_note(item.status)})"
        lines.append(f"{line}\n{fence('CANDIDATE', f'{item.title}: {item.excerpt}', nonce)}")
    return "\n".join(lines)


__all__ = [
    "CANDIDATE_EXCERPT_CHARS",
    "DEDUP_MIN_SCORE",
    "MAX_CANDIDATES",
    "MIN_SCORE",
    "RECALLABLE_KINDS",
    "RECALLABLE_STATUSES",
    "RecalledCandidate",
    "format_candidates",
    "retrieve_candidates",
]

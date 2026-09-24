"""Bringing grown knowledge back — labelled as what it is.

A candidate that is written and never read again is decoration. The point of
LIVING-003 is that Sai learns something and then USES it, so candidates have
to reach the prompt.

But they reach it in their own block, with their status on every line. The
failure this guards against is subtle: a candidate the model proposed last
Tuesday, silently mixed into the Workspace Knowledge block, becomes something
Sai will cite with the same confidence as a document the person imported. It
would be quoting itself back and calling it a source.

    Workspace Knowledge   material a human imported and activated
    Learned Experience    what happened in past runs
    Candidate Knowledge   what Sai proposed and nobody has confirmed  ← here

REJECTED candidates never appear. A candidate a person explicitly turned down
must not come back as support for the idea they rejected.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from sai.cognition.candidates import CandidateKind, KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.runtime.epistemics import candidate_status_note
from sai.vocabulary import CANDIDATE_STATUS, CONFIRMED_STATUS, OBSERVED_STATUS
from sai.runtime.lexical_bridge import tokenize

#: How many candidates may reach one prompt. Small: candidates are unconfirmed
#: by definition, and flooding a turn with them would drown the material the
#: person actually imported.
MAX_CANDIDATES = 4

#: A candidate has to be relevant, not merely present, before it costs a line
#: in a prompt the person is paying for.
MIN_SCORE = 2.0

#: Lower, for showing an extractor what already exists. The two uses want
#: opposite errors: surfacing one candidate too many costs a prompt line,
#: while missing one creates a duplicate node that lives forever. A
#: single-word concept like "Scarcity" can never reach a threshold of two.
DEDUP_MIN_SCORE = 1.0

CANDIDATE_EXCERPT_CHARS = 220

#: Kinds worth recalling. A reinforcement or a galaxy proposal is bookkeeping
#: about knowledge rather than knowledge, and neither helps answer a question.
RECALLABLE_KINDS = frozenset({CandidateKind.CONCEPT, CandidateKind.RELATION})

#: Statuses that may be shown. REJECTED is absent on purpose and that absence
#: is the point of the set existing.
RECALLABLE_STATUSES = frozenset({CANDIDATE_STATUS, OBSERVED_STATUS, CONFIRMED_STATUS})


@dataclass
class RecalledCandidate:
    id: str
    kind: str
    status: str
    title: str
    excerpt: str
    score: float
    provenance_origin: Optional[str] = None
    #: RUNTIME-CHAT-003E: authority / representation of what a SOURCE_GROUNDED
    #: item rests on — recall says so instead of presenting it as plain fact.
    source_authority: Optional[str] = None
    representation: Optional[str] = None

    def to_ref(self) -> dict[str, str]:
        return {"id": self.id, "kind": self.kind, "status": self.status}


def retrieve_candidates(
    *,
    request_text: str,
    owner: UniverseRef,
    store: KnowledgeCandidateStore,
    limit: int = MAX_CANDIDATES,
    min_score: float = MIN_SCORE,
) -> list[RecalledCandidate]:
    """Lexically relevant, unrejected candidates for this universe.

    Deliberately the same cheap lexical selection the rest of the runtime
    uses — LIVING-003 explicitly does not add embeddings, and a candidate that
    only a vector search could find is not one this layer should be surfacing
    unasked.
    """
    query = tokenize(request_text or "")
    if not query:
        return []

    picked: list[RecalledCandidate] = []
    seen_titles: set[str] = set()

    for candidate in store.list(owner=owner, limit=2000):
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
                payload.get("description"),
                payload.get("notes"),
            )
            if v
        )
        score = float(len(query & tokenize(body)))
        if score < min_score:
            continue

        # The store is append-only, so a status change leaves earlier rows for
        # the same id. `list` already collapses by id, but two DIFFERENT
        # candidates can share a title; showing both adds nothing.
        key = str(candidate.title).strip().lower()
        if key in seen_titles:
            continue
        seen_titles.add(key)

        excerpt = str(payload.get("description") or candidate.title)[:CANDIDATE_EXCERPT_CHARS]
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
            )
        )

    picked.sort(key=lambda c: c.score, reverse=True)
    return picked[:limit]


def format_candidates(items: list[RecalledCandidate]) -> str:
    """The prompt block. Every line carries the status.

    Stated as a warning rather than as a heading, because the model reads this
    next to genuinely imported material and the difference has to survive that
    proximity.

    KNOWLEDGE-TRUST-001: the old header called every item here "NOT confirmed"
    even when its own line said status=CONFIRMED — a real internal
    contradiction. CONFIRMED means the user accepted the item into their
    working model (user_acceptance), which is still not the same claim as
    external verification, so it gets its own accurate note instead of being
    lumped in with unconfirmed proposals.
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
        "is still not externally verified or scientifically proven. Do not paste these "
        "brackets into your answer:"
    ]
    for item in items:
        line = f"[{item.kind} | status={item.status} | {item.title}] {item.excerpt}"
        # KNOWLEDGE-TRUST-002: Sai's own inference stays a hypothesis however
        # often it is recalled or whether the user confirmed it.
        if item.provenance_origin == "ASSISTANT_INFERENCE":
            line += " (Sai's own earlier inference — a hypothesis, never evidence or a source)"
        elif item.provenance_origin == "SOURCE_GROUNDED" and item.source_authority == "MODEL_DERIVED":
            # RUNTIME-CHAT-003E: grounded in a model's reading of an image, not in the image.
            line += (" (grounded only in a vision model's transcription of an image the user sent — "
                     "the transcription may misread; it does not prove what the image shows)")
        elif item.provenance_origin == "SOURCE_GROUNDED" and item.source_authority == "USER_SUPPLIED":
            line += " (from a file the user supplied — what the file says, not externally verified)"
        if item.status == CONFIRMED_STATUS:
            line += f" ({candidate_status_note(item.status)})"
        lines.append(line)
    return "\n".join(lines)


__all__ = [
    "CANDIDATE_EXCERPT_CHARS",
    "MAX_CANDIDATES",
    "DEDUP_MIN_SCORE",
    "MIN_SCORE",
    "RECALLABLE_KINDS",
    "RECALLABLE_STATUSES",
    "RecalledCandidate",
    "format_candidates",
    "retrieve_candidates",
]

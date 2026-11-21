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

from dataclasses import dataclass, field
from typing import Optional

from sai.cognition.candidates import (
    CandidateKind,
    KnowledgeCandidateStore,
    grounding_status,
)
from sai.cognition.universe import UniverseRef
from sai.runtime.epistemics import candidate_status_note
from sai.vocabulary import CANDIDATE_STATUS, CONFIRMED_STATUS, OBSERVED_STATUS
from sai.runtime.lexical_bridge import _SPACELESS_SCRIPT, _WORD_RE, _split_runs, scoring_tokens
from sai.text_fold import fold_script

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

#: LIVING-004R: among items that already passed the relevance threshold, a
#: person-accepted item wins a tie — and only a tie: half a matching term, so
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
    provenance_origin: Optional[str] = None
    #: RUNTIME-CHAT-003E: authority / representation of what a SOURCE_GROUNDED
    #: item rests on — recall says so instead of presenting it as plain fact.
    source_authority: Optional[str] = None
    representation: Optional[str] = None
    #: LIVING-004R: grounding_status() — UNVERIFIED reads 「來源尚未核驗」.
    grounding: Optional[str] = None
    #: Linked CHALLENGES evidence by how it is supported (only non-zero keys):
    #: source_supported / user_raised / source_unverified / sai_inference.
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
) -> list[RecalledCandidate]:
    """Lexically relevant, unrejected candidates for this universe.

    Deliberately the same cheap lexical selection the rest of the runtime
    uses — LIVING-003 explicitly does not add embeddings, and a candidate that
    only a vector search could find is not one this layer should be surfacing
    unasked.
    """
    query = scoring_tokens(request_text or "")
    if not query:
        return []

    picked: list[RecalledCandidate] = []
    seen_titles: set[str] = set()
    rows = store.list(owner=owner, limit=2000)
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
                # LIVING-004R: aliases (e.g. the Chinese name of an English
                # concept) are how a question in another language finds it.
                *[a for a in (payload.get("aliases") or []) if isinstance(a, str)],
                payload.get("description"),
                payload.get("notes"),
            )
            if v
        )
        shared = query & scoring_tokens(body)
        names = (candidate.title, payload.get("canonical_name"), *(payload.get("aliases") or []))
        relevance = float(_shared_terms(request_text, body, [n for n in names if isinstance(n, str)], shared))
        if relevance < min_score:
            continue
        score = relevance + (CONFIRMED_PREFERENCE if candidate.status == CONFIRMED_STATUS else 0.0)

        # The store is append-only, so a status change leaves earlier rows for
        # the same id. `list` already collapses by id, but two DIFFERENT
        # candidates can share a title; showing both adds nothing.
        key = str(candidate.title).strip().lower()
        if key in seen_titles:
            continue
        seen_titles.add(key)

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
    return picked[:limit]


def _shared_terms(question: str, body: str, names: list[str], shared: set[str]) -> int:
    """How many independent terms the question shares, not how many bigrams.

    Chinese is indexed as overlapping bigrams, so one word shared with a
    concept used to count once per bigram. Two shared bigrams that overlap
    (ab, bc) are one word when abc occurs in the question or in the concept
    text. Joining by either text makes the count independent of where each
    side happens to start the word: 「知道嗎？我不知道」 against 「知道自己不知道」
    is still one word. Each joined word counts once, and so does an idiom:
    亂七八糟 inside 亂七八糟定律 is one term.

    One exception keeps a compound name a compound: when the question holds a
    whole concept name of four or more characters, that word counts
    len(name) // 2, as before. 時間管理 against the concept 時間管理 is two
    terms. It never counts more than the old chain count gave that word on
    either side, so a repeated bigram (哈哈哈哈) stays one term. Without a
    segmenter this cannot tell 時間管理 from 亂七八糟 inside a longer name,
    so a partial match stays one term.

    Every other token counts once, as before. Never more than len(shared).
    """
    bigrams = {t for t in shared if len(t) == 2 and all(_SPACELESS_SCRIPT.match(c) for c in t)}
    parent = {g: g for g in bigrams}

    def root(g: str) -> str:
        while parent[g] != g:
            g = parent[g]
        return g

    folded_question = fold_script(question)
    for text in (folded_question, fold_script(body)):
        for run in _spaceless_runs(text):
            for i in range(len(run) - 2):
                left, right = run[i : i + 2], run[i + 1 : i + 3]
                if left in bigrams and right in bigrams:
                    parent[root(left)] = root(right)

    # A whole name is one spaceless run of the same tokenizer that made the
    # bigrams, so each of its bigrams is shared (・ in ド・モルガン splits it).
    whole_names = [
        n for n in (fold_script(name) for name in names)
        if len(n) >= 4 and _spaceless_runs(n) == [n] and n in folded_question
    ]
    # The old count per text: non-overlapping shared bigrams along each run,
    # each counted once. Capping by it keeps this rule from ever loosening.
    chained = [_chain_bigrams(t, bigrams) for t in (folded_question, fold_script(body))]
    words: dict[str, int] = {}
    for g in bigrams:
        words.setdefault(root(g), 1)
    for name in whole_names:
        r = root(name[:2])
        old = min(sum(root(g) == r for g in side) for side in chained)
        words[r] = max(words[r], min(len(name) // 2, old))
    return len(shared - bigrams) + sum(words.values())


def _chain_bigrams(text: str, bigrams: set[str]) -> set[str]:
    counted: set[str] = set()
    for run in _spaceless_runs(text):
        i = 0
        while i < len(run) - 1:
            if run[i : i + 2] in bigrams:
                counted.add(run[i : i + 2])
                i += 2
            else:
                i += 1
    return counted


def _spaceless_runs(text: str) -> list[str]:
    return [run for word in _WORD_RE.findall(text) for run, spaceless in _split_runs(word) if spaceless]


def _challenges_by_target(rows: list) -> dict[str, dict]:
    """LIVING-004R: CHALLENGES evidence per target, sorted by how each one is
    supported — never a bare count. REJECTED evidence is gone; an edited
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
        elif item.grounding == "UNVERIFIED":
            # LIVING-004R / I4: 「來源尚未核驗」 — read time only, the row is untouched.
            line += (" (its source was never verified — treat it as an unchecked note, not as what "
                     "a source says)")
        line += _challenge_note(item)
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

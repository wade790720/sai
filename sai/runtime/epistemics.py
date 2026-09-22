"""KNOWLEDGE-TRUST-001 — separating relevance from authority.

Retrieval already answers "should Sai see this item?" (lexical score, in
knowledge_retriever.py / candidate_recall.py). This module answers a
different question for an item retrieval already selected: "how strongly
may Sai rely on / phrase this item?"

No new persisted fields and no scalar trust score. Every dimension here is
derived, at read time, from metadata the repository already writes:

    Source.metadata["transcript_authority"]      sai.connectors.youtube.transcript
    Source.metadata["is_generated_synthesis"]     sai.connectors.notebooklm.bridge
    Source.metadata["source_envelope"]["external_ref"]   sai.cognition.source
    KnowledgeCandidate.provenance["origin"]        sai.cognition.capabilities
    KnowledgeCandidate.status                      sai.vocabulary

A profile is a small, inspectable bundle of independent labels — never
combined into one number. Each label is set only when the system actually
has evidence for it; the default in every dimension is UNKNOWN, not a
guess dressed up as one.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional

from sai.cognition.growth_engine import independence_key
from sai.connectors.youtube.transcript import TranscriptAuthority
from sai.vocabulary import CONFIRMED_STATUS


class VerificationState(str, Enum):
    """Whether an external, verifiable check stands behind this item.

    Derived only from AUTHORITY — never inferred from the mere presence of a
    URL, a citation marker, or repeated retrieval (KNOWLEDGE-TRUST-001).
    """

    VERIFIED = "VERIFIED"
    UNVERIFIED = "UNVERIFIED"
    UNKNOWN = "UNKNOWN"
    NOT_APPLICABLE = "NOT_APPLICABLE"


#: Authority reuses TranscriptAuthority's exact vocabulary rather than a
#: second enum — PLATFORM_VERIFIED/USER_SUPPLIED/MODEL_DERIVED/UNOFFICIAL/
#: UNKNOWN already mean the right things (LIVING-002C) and apply just as well
#: to a Notion note or a NotebookLM synthesis as to a YouTube transcript.
Authority = TranscriptAuthority

_VERIFICATION_BY_AUTHORITY: dict[Authority, VerificationState] = {
    Authority.PLATFORM_VERIFIED: VerificationState.VERIFIED,
    Authority.USER_SUPPLIED: VerificationState.UNVERIFIED,
    Authority.MODEL_DERIVED: VerificationState.UNVERIFIED,
    Authority.UNOFFICIAL: VerificationState.UNVERIFIED,
    Authority.UNKNOWN: VerificationState.UNKNOWN,
}

#: Human-readable, Chinese, one-glance labels for a citation/source preview
#: (RUNTIME-CHAT-001 §I). Priority order matters: a workspace note stays
#: "你儲存的筆記" even though its authority also resolves to USER_SUPPLIED —
#: the ticket asks for the more concrete, source-kind-flavoured label first.
_WORKSPACE_NOTE_LABEL = "你儲存的筆記"
_MODEL_DERIVED_LABEL = "模型轉錄"
_USER_SUPPLIED_LABEL = "使用者提供"
_VERIFIED_LABEL = "已驗證來源"
_UNVERIFIED_LABEL = "未驗證來源"


@dataclass(frozen=True)
class EpistemicProfile:
    """One retrieved/candidate item's epistemic dimensions — inspectable,
    never collapsed into a score."""

    authority: Authority
    verification_state: VerificationState
    independence_key: Optional[str]
    source_label: str


def authority_for_source_metadata(metadata: Optional[dict[str, Any]]) -> Authority:
    """What the system can actually say about who vouches for this text.

    `transcript_authority` (YouTube, LIVING-002C) is checked first because it
    is the most specific, structurally-validated signal available. A
    NotebookLM-generated synthesis note is model output by construction, so
    it resolves to MODEL_DERIVED even without a transcript. Everything else
    defaults to UNKNOWN — ingestion succeeding, a URL existing, or a citation
    marker being present are explicitly NOT evidence of authority.
    """
    metadata = metadata or {}
    raw = metadata.get("transcript_authority")
    if raw:
        try:
            return Authority(str(raw))
        except ValueError:
            pass
    if metadata.get("is_generated_synthesis"):
        return Authority.MODEL_DERIVED
    return Authority.UNKNOWN


def verification_state_for(authority: Authority) -> VerificationState:
    return _VERIFICATION_BY_AUTHORITY.get(authority, VerificationState.UNKNOWN)


def independence_key_for_source_metadata(
    metadata: Optional[dict[str, Any]], *, source_id: Optional[str]
) -> Optional[str]:
    """`provider:external_id` when the connector recorded one (LIVING-001 §3
    SourceEnvelope.external_ref), else the source's own id — each source is
    its own independence group until proven otherwise, never merged by
    guesswork."""
    metadata = metadata or {}
    envelope = metadata.get("source_envelope") or {}
    ref = envelope.get("external_ref") if isinstance(envelope, dict) else None
    return independence_key(ref) or (str(source_id) if source_id else None)


def source_label_for(
    *, authority: Authority, verification: VerificationState, is_workspace_note: bool = False
) -> str:
    """One human-readable label, priority order — never a color, never a score."""
    if is_workspace_note and authority in (Authority.USER_SUPPLIED, Authority.UNKNOWN):
        return _WORKSPACE_NOTE_LABEL
    if authority is Authority.MODEL_DERIVED:
        return _MODEL_DERIVED_LABEL
    if authority is Authority.USER_SUPPLIED:
        return _USER_SUPPLIED_LABEL
    if verification is VerificationState.VERIFIED:
        return _VERIFIED_LABEL
    return _UNVERIFIED_LABEL


#: A generic Source with no connector-specific signal (no transcript, no
#: NotebookLM synthesis flag) is what a plain imported/authored Workspace
#: document looks like — a note, an article the user saved, a manually
#: entered page. Treated as a workspace note for labelling purposes only;
#: it does not change its (unknown) authority.
_WORKSPACE_NOTE_KINDS = frozenset({"OTHER", "ARTICLE", "PERSONAL_OBSERVATION"})


def profile_for_source(
    *,
    metadata: Optional[dict[str, Any]],
    source_kind: Optional[str],
    source_id: Optional[str],
) -> EpistemicProfile:
    authority = authority_for_source_metadata(metadata)
    verification = verification_state_for(authority)
    is_workspace_note = bool(source_kind) and str(source_kind).upper() in _WORKSPACE_NOTE_KINDS
    return EpistemicProfile(
        authority=authority,
        verification_state=verification,
        independence_key=independence_key_for_source_metadata(metadata, source_id=source_id),
        source_label=source_label_for(
            authority=authority, verification=verification, is_workspace_note=is_workspace_note
        ),
    )


def group_independence(
    entries: list[dict[str, Any]], *, key_field: str = "independence_key"
) -> dict[str, list[str]]:
    """cite_id groups that share one independence_key and number more than
    one — i.e. retrieved items that are artifacts of the SAME source and
    must never be described as independent corroboration of each other."""
    by_key: dict[str, list[str]] = {}
    for entry in entries:
        key = entry.get(key_field)
        cite_id = entry.get("cite_id") or entry.get("display_id")
        if not key or not cite_id:
            continue
        by_key.setdefault(str(key), []).append(str(cite_id))
    return {k: v for k, v in by_key.items() if len(v) > 1}


#: Candidate Knowledge (LIVING-003 growth proposals) framing, keyed by the
#: SAME status vocabulary the candidate store already uses. CONFIRMED means
#: "the user accepted this into their working model" — not "verified"; every
#: other status means "Sai proposed it, nobody has judged it yet."
CANDIDATE_STATUS_NOTE: dict[str, str] = {
    CONFIRMED_STATUS: (
        "the user has explicitly confirmed this as part of their personal working "
        "model — that is acceptance, not external verification"
    ),
}
CANDIDATE_DEFAULT_NOTE = "not yet confirmed by the user — an unconfirmed proposal only"


def candidate_status_note(status: str) -> str:
    return CANDIDATE_STATUS_NOTE.get(status, CANDIDATE_DEFAULT_NOTE)


__all__ = [
    "Authority",
    "VerificationState",
    "EpistemicProfile",
    "authority_for_source_metadata",
    "verification_state_for",
    "independence_key_for_source_metadata",
    "source_label_for",
    "profile_for_source",
    "group_independence",
    "candidate_status_note",
]

"""KNOWLEDGE-TRUST-001: separating relevance from authority.

Retrieval decides whether Sai sees an item. This module says how far Sai may
rely on it. Every label derives at read time from metadata the repository
already writes, with no persisted field and no scalar trust score. Each label
defaults to UNKNOWN.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional

from sai.knowledge.independence import source_independence_key
from sai.connectors.youtube.transcript import TranscriptAuthority
from sai.vocabulary import CONFIRMED_STATUS


class VerificationState(str, Enum):
    """Whether an external, verifiable check stands behind this item.

    Derived only from AUTHORITY, never inferred from the mere presence of a
    URL, a citation marker, or repeated retrieval (KNOWLEDGE-TRUST-001).
    """

    VERIFIED = "VERIFIED"
    UNVERIFIED = "UNVERIFIED"
    UNKNOWN = "UNKNOWN"
    NOT_APPLICABLE = "NOT_APPLICABLE"


#: LIVING-002C: TranscriptAuthority's values fit every source kind, so there is no second enum.
Authority = TranscriptAuthority

_VERIFICATION_BY_AUTHORITY: dict[Authority, VerificationState] = {
    Authority.PLATFORM_VERIFIED: VerificationState.VERIFIED,
    Authority.USER_SUPPLIED: VerificationState.UNVERIFIED,
    Authority.MODEL_DERIVED: VerificationState.UNVERIFIED,
    Authority.UNOFFICIAL: VerificationState.UNVERIFIED,
    Authority.UNKNOWN: VerificationState.UNKNOWN,
}

#: RUNTIME-CHAT-001 §I: the source-kind label "你儲存的筆記" wins over the authority label.
_WORKSPACE_NOTE_LABEL = "你儲存的筆記"
_MODEL_DERIVED_LABEL = "模型轉錄"
_USER_SUPPLIED_LABEL = "使用者提供"
_VERIFIED_LABEL = "已驗證來源"
_UNVERIFIED_LABEL = "未驗證來源"


@dataclass(frozen=True)
class EpistemicProfile:
    """One item's epistemic dimensions, never collapsed into a score."""

    authority: Authority
    verification_state: VerificationState
    independence_key: Optional[str]
    source_label: str


def authority_for_source_metadata(metadata: Optional[dict[str, Any]]) -> Authority:
    """Who vouches for this text: `transcript_authority` (LIVING-002C), else
    MODEL_DERIVED for a NotebookLM synthesis, else UNKNOWN. A URL or a
    successful import is not evidence of authority.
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
    """The stored independence_key, else `provider:external_id` (LIVING-001 §3
    SourceEnvelope.external_ref), else the document root (LIB-IDEAL-004). Two
    versions of one document are one witness, never merged by guesswork."""
    return source_independence_key(metadata, str(source_id) if source_id else None)


def source_label_for(
    *, authority: Authority, verification: VerificationState, is_workspace_note: bool = False
) -> str:
    """One human-readable label, priority order, never a color, never a score."""
    if is_workspace_note and authority in (Authority.USER_SUPPLIED, Authority.UNKNOWN):
        return _WORKSPACE_NOTE_LABEL
    if authority is Authority.MODEL_DERIVED:
        return _MODEL_DERIVED_LABEL
    if authority is Authority.USER_SUPPLIED:
        return _USER_SUPPLIED_LABEL
    if verification is VerificationState.VERIFIED:
        return _VERIFIED_LABEL
    return _UNVERIFIED_LABEL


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
    """cite_id groups of more than one that share an independence_key. Items
    in a group come from one source and never corroborate each other."""
    by_key: dict[str, list[str]] = {}
    for entry in entries:
        key = entry.get(key_field)
        cite_id = entry.get("cite_id") or entry.get("display_id")
        if not key or not cite_id:
            continue
        by_key.setdefault(str(key), []).append(str(cite_id))
    return {k: v for k, v in by_key.items() if len(v) > 1}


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

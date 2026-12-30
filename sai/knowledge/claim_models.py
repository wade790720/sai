"""The parts of a stored claim row that name no evidence, and the keys that say two wordings are one claim."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from sai.runtime import support

ClaimStatus = Literal["candidate", "confirmed", "rejected", "retired", "archived"]
ClaimEvent = Literal[
    "proposed", "confirmed", "corrected", "edited", "rejected", "retired", "archived", "restored", "reviewed"
]
SupportLabel = Literal["ENTAILED", "CONTRADICTED", "NEUTRAL", "UNCHECKED"]


def sha(*parts: Any) -> str:
    return hashlib.sha256("|".join("" if p is None else str(p) for p in parts).encode("utf-8")).hexdigest()


class ClaimModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClaimGuard(ClaimModel):
    quantities: list[tuple[str, str | None]]
    negated: bool
    directions: dict[str, list[str]]
    conditions: list[str]
    hedged: bool
    times: list[str]
    ok: bool


class ClaimVersion(ClaimModel):
    id: str
    tenant_id: str
    version: int
    text: str
    text_key: str
    guard: ClaimGuard
    guard_key: str
    status: ClaimStatus
    prior_status: ClaimStatus | None = None
    event: ClaimEvent
    by: Literal["sai", "owner"]
    at: str


class Question(ClaimModel):
    """Two evidence ids: a model said that `said` states the claim and that `against`, from another source, says the
    opposite. `at` is when it read the second, and `op` the row of the claims log that says so."""

    said: str
    against: str
    at: str
    op: str = Field(exclude=True)


class ClaimSupport(ClaimModel):
    evidence_id: str
    tenant_id: str
    checks: list[dict[str, Any]]
    model_label: SupportLabel | None = None
    model: str | None = None
    support_version: str
    at: str


class ClaimTopic(ClaimModel):
    """A retired topic link (before SAI-383). Old rows still load; nothing reads or writes them."""

    tenant_id: str
    claim_id: str
    topic_id: str
    basis: Literal["evidence"]
    evidence_id: str
    at: str


class SourceCheck(ClaimModel):
    state: Literal["current", "needs_review", "unknown"]
    reason: Literal["not_latest", "hash_mismatch", "source_missing"] | None = None

    @model_validator(mode="after")
    def _reason_only_when_review(self) -> SourceCheck:
        if (self.state == "needs_review") != (self.reason is not None):
            raise ValueError("source_check")
        return self


def claim_keys(text: str) -> tuple[str, ClaimGuard, str]:
    """(text_key, guard, guard_key). Two wordings are one claim when both keys match (§7)."""
    from sai.cognition.candidates import claim_text_key

    guard = ClaimGuard.model_validate(support.claim_guard(text))
    if guard.ok:
        body = guard.model_dump(mode="json", exclude={"ok"})
        key = sha(json.dumps(body, sort_keys=True, ensure_ascii=False))[:16]
    else:
        key = "raw:" + sha(text)
    return claim_text_key(text), guard, key

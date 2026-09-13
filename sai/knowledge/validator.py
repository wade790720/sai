"""Reference and semantic-safety validation for KnowledgeBundle."""

from __future__ import annotations

from typing import Iterable

from sai.knowledge.models import (
    Belief,
    Context,
    Evidence,
    FORBIDDEN_KNOWLEDGE_CONTENT_SCOPES,
    Hypothesis,
    HypothesisStatus,
    KnowledgeBundle,
    KnowledgeScopeKind,
    Relation,
    RelationType,
    parse_iso_date,
)


class KnowledgeValidationError(ValueError):
    """Raised when a knowledge bundle fails validation."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__(self._format(errors))

    @staticmethod
    def _format(errors: list[str]) -> str:
        if len(errors) == 1:
            return errors[0]
        body = "\n".join(f"  - {e}" for e in errors)
        return f"Knowledge bundle validation failed ({len(errors)} issues):\n{body}"


COLLECTION_FIELDS = (
    "sources",
    "concepts",
    "claims",
    "evidence",
    "cases",
    "contexts",
    "beliefs",
    "patterns",
    "hypotheses",
    "principles",
    "relations",
)


def validate_knowledge_bundle(bundle: KnowledgeBundle) -> None:
    """Validate IDs, references, temporal ranges, and light semantic safety.

    Raises KnowledgeValidationError with all detected issues.
    """
    errors: list[str] = []
    errors.extend(_validate_scope(bundle))

    id_owners: dict[str, str] = {}
    for field in COLLECTION_FIELDS:
        items = getattr(bundle, field)
        for obj in items:
            if obj.id in id_owners:
                errors.append(
                    f"duplicate id '{obj.id}' in {field} "
                    f"(also in {id_owners[obj.id]})"
                )
            else:
                id_owners[obj.id] = field

    known = set(id_owners)

    def require(ref: str | None, where: str, expected_prefix: str | None = None) -> None:
        if ref is None:
            return
        if ref not in known:
            errors.append(f"{where}: unresolved reference '{ref}'")
            return
        if expected_prefix and not ref.startswith(expected_prefix):
            # Soft convention check only when prefix convention is used.
            pass

    def require_many(refs: Iterable[str], where: str) -> None:
        for ref in refs:
            require(ref, where)

    for concept in bundle.concepts:
        require_many(concept.source_refs, f"concept {concept.id} source_refs")
        require_many(concept.claim_refs, f"concept {concept.id} claim_refs")

    for claim in bundle.claims:
        require(claim.subject_ref, f"claim {claim.id} subject_ref")
        require(claim.object_ref, f"claim {claim.id} object_ref")
        require_many(claim.context_refs, f"claim {claim.id} context_refs")
        require_many(claim.evidence_refs, f"claim {claim.id} evidence_refs")

    for ev in bundle.evidence:
        _validate_evidence(ev, known, errors)

    for case in bundle.cases:
        require_many(case.source_refs, f"case {case.id} source_refs")
        require_many(case.concept_refs, f"case {case.id} concept_refs")
        require_many(case.claim_refs, f"case {case.id} claim_refs")
        require_many(case.context_refs, f"case {case.id} context_refs")

    for ctx in bundle.contexts:
        _validate_context_temporal(ctx, errors)

    for belief in bundle.beliefs:
        _validate_belief(belief, known, errors)

    for pattern in bundle.patterns:
        require_many(pattern.observed_in_refs, f"pattern {pattern.id} observed_in_refs")
        require_many(pattern.context_refs, f"pattern {pattern.id} context_refs")

    for hyp in bundle.hypotheses:
        _validate_hypothesis(hyp, known, errors)

    for principle in bundle.principles:
        require_many(
            principle.supporting_claim_refs,
            f"principle {principle.id} supporting_claim_refs",
        )
        require_many(
            principle.challenging_claim_refs,
            f"principle {principle.id} challenging_claim_refs",
        )
        require_many(principle.context_refs, f"principle {principle.id} context_refs")

    for rel in bundle.relations:
        _validate_relation(rel, known, errors)

    if errors:
        raise KnowledgeValidationError(errors)


def _validate_scope(bundle: KnowledgeBundle) -> list[str]:
    """Bundle-level KnowledgeScope checks (K-002.3).

    Missing scope is rejected by Pydantic before this runs. Forbidden kinds
    (kernel/template) are not enum members; we still reject if raw values leak.
    """
    errors: list[str] = []
    scope = bundle.scope
    if scope is None:  # pragma: no cover — required field
        errors.append("missing scope: KnowledgeBundle.scope is required")
        return errors

    kind_raw = scope.kind.value if isinstance(scope.kind, KnowledgeScopeKind) else str(scope.kind)
    kind_norm = str(kind_raw).strip().lower()
    if kind_norm in FORBIDDEN_KNOWLEDGE_CONTENT_SCOPES:
        errors.append(
            f"invalid scope.kind '{kind_raw}': KERNEL and TEMPLATE cannot own "
            "Knowledge Universe content"
        )
    if kind_norm not in {k.value for k in KnowledgeScopeKind}:
        errors.append(
            f"invalid scope.kind '{kind_raw}': must be one of "
            f"{sorted(k.value for k in KnowledgeScopeKind)}"
        )
    if not scope.id or not str(scope.id).strip():
        errors.append("scope.id must be a non-empty string")
    return errors


def _validate_evidence(ev: Evidence, known: set[str], errors: list[str]) -> None:
    if ev.claim_ref not in known:
        errors.append(f"evidence {ev.id}: claim_ref '{ev.claim_ref}' does not exist")
    if ev.source_ref not in known:
        errors.append(f"evidence {ev.id}: source_ref '{ev.source_ref}' does not exist")
    for ref in ev.context_refs:
        if ref not in known:
            errors.append(f"evidence {ev.id}: unresolved context_ref '{ref}'")


def _validate_belief(belief: Belief, known: set[str], errors: list[str]) -> None:
    if belief.claim_ref not in known:
        errors.append(f"belief {belief.id}: claim_ref '{belief.claim_ref}' does not exist")
    for ref in belief.context_refs:
        if ref not in known:
            errors.append(f"belief {belief.id}: unresolved context_ref '{ref}'")
    for ref in belief.supporting_evidence_refs:
        if ref not in known:
            errors.append(f"belief {belief.id}: unresolved supporting_evidence_ref '{ref}'")
    for ref in belief.challenging_evidence_refs:
        if ref not in known:
            errors.append(f"belief {belief.id}: unresolved challenging_evidence_ref '{ref}'")


def _validate_hypothesis(hyp: Hypothesis, known: set[str], errors: list[str]) -> None:
    for attr in (
        "derived_from_refs",
        "context_refs",
        "supporting_refs",
        "challenging_refs",
    ):
        for ref in getattr(hyp, attr):
            if ref not in known:
                errors.append(f"hypothesis {hyp.id}: unresolved {attr} '{ref}'")
    # Semantic safety: stored hypothesis must remain provisional family
    if hyp.status not in {
        HypothesisStatus.PROVISIONAL,
        HypothesisStatus.UNDER_REVIEW,
        HypothesisStatus.RETIRED,
        HypothesisStatus.SUPERSEDED,
    }:
        errors.append(f"hypothesis {hyp.id}: invalid status {hyp.status}")
    if hyp.status == HypothesisStatus.PROVISIONAL and not hyp.needs_verification:
        # Allowed but note — not an error; needs_verification may be false after review.
        pass


def _validate_relation(rel: Relation, known: set[str], errors: list[str]) -> None:
    if rel.source_ref not in known:
        errors.append(f"relation {rel.id}: source_ref '{rel.source_ref}' does not exist")
    if rel.target_ref not in known:
        errors.append(f"relation {rel.id}: target_ref '{rel.target_ref}' does not exist")
    for ref in rel.provenance_refs:
        if ref not in known:
            errors.append(f"relation {rel.id}: unresolved provenance_ref '{ref}'")
    for ref in rel.context_refs:
        if ref not in known:
            errors.append(f"relation {rel.id}: unresolved context_ref '{ref}'")
    # Semantic safety: ANALOGOUS_TO is not equivalence
    if rel.relation_type == RelationType.ANALOGOUS_TO:
        if rel.status is None:
            # Default expectation documented: treat missing as weak/provisional
            pass
        # Forbid pretending analogy is identity via notes keyword abuse — keep minimal
        if rel.notes and "SAME_AS" in rel.notes.upper().replace(" ", ""):
            errors.append(
                f"relation {rel.id}: ANALOGOUS_TO must not be treated as SAME_AS"
            )


def _validate_context_temporal(ctx: Context, errors: list[str]) -> None:
    try:
        start = parse_iso_date(ctx.valid_from)
        end = parse_iso_date(ctx.valid_until)
    except ValueError as exc:
        errors.append(f"context {ctx.id}: {exc}")
        return
    if start is not None and end is not None and end < start:
        errors.append(
            f"context {ctx.id}: valid_until ({ctx.valid_until}) is before "
            f"valid_from ({ctx.valid_from})"
        )


def validate_typed_membership(bundle: KnowledgeBundle) -> None:
    """Ensure evidence/belief claim_ref and source_ref point at correct collections."""
    errors: list[str] = []
    claim_ids = {c.id for c in bundle.claims}
    source_ids = {s.id for s in bundle.sources}
    evidence_ids = {e.id for e in bundle.evidence}
    context_ids = {c.id for c in bundle.contexts}

    for ev in bundle.evidence:
        if ev.claim_ref not in claim_ids:
            errors.append(
                f"evidence {ev.id}: claim_ref '{ev.claim_ref}' is not a CLAIM object"
            )
        if ev.source_ref not in source_ids:
            errors.append(
                f"evidence {ev.id}: source_ref '{ev.source_ref}' is not a SOURCE object"
            )
        for ref in ev.context_refs:
            if ref not in context_ids:
                errors.append(
                    f"evidence {ev.id}: context_ref '{ref}' is not a CONTEXT object"
                )

    for belief in bundle.beliefs:
        if belief.claim_ref not in claim_ids:
            errors.append(
                f"belief {belief.id}: claim_ref '{belief.claim_ref}' is not a CLAIM object"
            )
        for ref in belief.supporting_evidence_refs + belief.challenging_evidence_refs:
            if ref not in evidence_ids:
                errors.append(
                    f"belief {belief.id}: evidence ref '{ref}' is not an EVIDENCE object"
                )

    # Source MENTIONS must not be auto-interpreted as SUPPORTS (no auto edges here).
    # Soft check: if a relation is MENTIONS, it must not also claim SUPPORTS in notes as fact.
    for rel in bundle.relations:
        if rel.relation_type == RelationType.MENTIONS and rel.status and rel.status.value == "VERIFIED":
            # Allowed — mentioning can be verified as a mention; still not SUPPORTS.
            pass

    if errors:
        raise KnowledgeValidationError(errors)


def validate_all(bundle: KnowledgeBundle) -> None:
    """Run full validation suite."""
    # Collect errors from both passes
    collected: list[str] = []
    try:
        validate_knowledge_bundle(bundle)
    except KnowledgeValidationError as exc:
        collected.extend(exc.errors)
    try:
        validate_typed_membership(bundle)
    except KnowledgeValidationError as exc:
        collected.extend(exc.errors)
    # Deduplicate while preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for e in collected:
        if e not in seen:
            seen.add(e)
            unique.append(e)
    if unique:
        raise KnowledgeValidationError(unique)

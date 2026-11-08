"""Reference and semantic-safety validation for KnowledgeBundle."""

from __future__ import annotations

from typing import Iterable

from sai.knowledge.models import (
    Context,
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
    "cases",
    "contexts",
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

    for case in bundle.cases:
        require_many(case.source_refs, f"case {case.id} source_refs")
        require_many(case.concept_refs, f"case {case.id} concept_refs")
        require_many(case.context_refs, f"case {case.id} context_refs")

    for ctx in bundle.contexts:
        _validate_context_temporal(ctx, errors)

    for pattern in bundle.patterns:
        require_many(pattern.observed_in_refs, f"pattern {pattern.id} observed_in_refs")
        require_many(pattern.context_refs, f"pattern {pattern.id} context_refs")

    for hyp in bundle.hypotheses:
        _validate_hypothesis(hyp, known, errors)

    for principle in bundle.principles:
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


def validate_all(bundle: KnowledgeBundle) -> None:
    """Run full validation suite."""
    validate_knowledge_bundle(bundle)

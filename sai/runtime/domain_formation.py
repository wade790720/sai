"""Domain Formation Service — WORLD-001B.

Turns WORLD-001A's DomainSignals into a conservative, user-specific
DomainCandidate layer. Never a Galaxy, never auto-confirmed, never formed
from a single throwaway topic mention.

FORMATION POLICY (deterministic, no fake scores):

1. STRONG EXPLICIT — a USER_NAMED signal produced in the SAME turn as a
   durable Self item (PROJECT/GOAL/INTEREST) may form a PROVISIONAL
   candidate immediately, from one observation.
2. REPEATED INFERRED / MIXED — otherwise, a signal needs >= 2 distinct
   conversation-turn observations (DomainSignal.source_run_ids), OR one
   conversation observation plus separate durable Self/Knowledge support.
3. SOURCE-ONLY — a signal backed only by source-growth needs >= 2 distinct
   independence groups (DomainSignal.independence_keys — KNOWLEDGE-TRUST-001
   semantics: two transcript variants of one video are ONE group), OR one
   independent source plus separate conversation/Self/Knowledge support.
4. NO AUTO-CONFIRM — every formed candidate starts and stays CANDIDATE
   (PROVISIONAL) until a human governs it (WORLD-001D).
5. REJECTION IS PERMANENT — DomainCandidateStore.form_or_reinforce() refuses
   to write anything for a normalized label that already has a REJECTED row
   in this workspace. No re-propose seam exists in v0.1 (the ticket asks for
   one only "if the existing governance architecture supports a safe
   semantic" — it does not yet, so none was invented).

CALL COST (WORLD-001B's own constraint — report this, do not hide it):
this module makes ZERO additional model calls. Conversation-driven
formation is a deterministic consumer of DomainSignalStore, itself already
populated by WORLD-001A's existing single per-turn routing call. Source-
driven formation (see `signals_from_growth_outcome`) derives signals
deterministically from `GrowthOutcome.created` CONCEPT titles — no model
call at all, not even the one the ticket allows ("a source activation may
use one bounded world/domain extraction call if needed"). The tradeoff is
reported in the WORLD-001B report: a source's own CONCEPT titles can be
more specific/noisier than a dedicated domain-extraction call would
produce, which the source-only formation threshold (rule 3) already guards
against — one noisy source alone cannot become a durable candidate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from sai.cognition.candidates import CandidateKind, KnowledgeCandidateStore
from sai.cognition.growth_engine import GrowthOutcome, independence_key
from sai.cognition.universe import UniverseRef
from sai.runtime.domain_candidate import DomainCandidate, DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.domain_signal import DomainSignal, DomainSignalStore
from sai.runtime.domain_signal import USER_NAMED as SIGNAL_USER_NAMED
from sai.runtime.lexical_bridge import tokenize
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.world_router import WorldRouterOutcome

#: PROJECT/GOAL/INTEREST are the categories the ticket names as "durable Self
#: item" strong enough to license immediate formation (WORKING_CONTEXT and
#: IDENTITY_OR_SELF_DESCRIPTION were already PROJECT/PROFILE per ADR-034 —
#: PROFILE is deliberately excluded here, it is usually not domain-shaped).
STRONG_SELF_CATEGORIES = frozenset({"PROJECT", "GOAL", "INTEREST"})

MAX_KNOWLEDGE_SCAN = 200


@dataclass
class FormationResult:
    formed: list[DomainCandidate] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "formed": [{"id": c.id, "label": c.label, "lifecycle": c.lifecycle} for c in self.formed],
            "skipped": list(self.skipped),
        }


class DomainFormationService:
    def __init__(
        self,
        *,
        workspace_id: str,
        personal_context: PersonalContextStore,
        domain_signals: DomainSignalStore,
        domain_candidates: DomainCandidateStore,
        knowledge_candidates: Optional[KnowledgeCandidateStore] = None,
        enabled: bool = False,
    ) -> None:
        self.workspace_id = workspace_id
        self.personal_context = personal_context
        self.domain_signals = domain_signals
        self.domain_candidates = domain_candidates
        self.knowledge_candidates = knowledge_candidates
        self.enabled = enabled

    # -- conversation-turn entrypoint (WORLD-001A wiring) --------------------

    def evaluate_turn(self, outcome: WorldRouterOutcome) -> FormationResult:
        """Never raises — same failure containment as GrowthService/
        PersonalWorldRouter. Called right after PersonalWorldRouter.route()
        with THAT turn's outcome only — never a full history rescan."""
        result = FormationResult()
        if not self.enabled or not outcome.domain_signals_written:
            return result
        try:
            strong_self_ref = next(
                (item["id"] for item in outcome.self_items_written if item.get("category") in STRONG_SELF_CATEGORIES),
                None,
            )
            for ref in outcome.domain_signals_written:
                label = str(ref.get("label") or "")
                if not label:
                    continue
                signal = self.domain_signals.find_by_label(workspace_id=self.workspace_id, label=label)
                if signal is None:
                    continue
                candidate = self._evaluate_signal(signal, strong_self_ref=strong_self_ref)
                if candidate is not None:
                    result.formed.append(candidate)
                else:
                    result.skipped.append({"label": label, "reason": "does not yet qualify or was rejected"})
        except Exception as exc:  # noqa: BLE001 — a chat turn must survive this
            result.skipped.append({"reason": f"formation error: {type(exc).__name__}: {exc}"})
        return result

    # -- source-growth entrypoint (LIVING-003 wiring) ------------------------

    def evaluate_source_growth(self, outcome: GrowthOutcome, *, source_ref: Optional[str], run_id: Optional[str]) -> FormationResult:
        """Deterministic, zero-model-call domain signals from the CONCEPT
        candidates a growth pass just created — never a rescan of the raw
        source text (see this module's own docstring for why)."""
        result = FormationResult()
        if not self.enabled or not outcome.changed:
            return result
        try:
            key = independence_key(source_ref)
            for candidate in outcome.created:
                if candidate.kind != CandidateKind.CONCEPT:
                    continue
                label = str(candidate.title or "").strip()
                if not label:
                    continue
                signal = self.domain_signals.record(
                    workspace_id=self.workspace_id,
                    label=label,
                    origin="INFERRED",
                    reason="source-grounded concept from an activated source",
                    run_id=None,
                    independence_key=key,
                )
                formed = self._evaluate_signal(
                    signal, strong_self_ref=None, source_knowledge_ref=candidate.id
                )
                if formed is not None:
                    result.formed.append(formed)
                else:
                    result.skipped.append({"label": label, "reason": "insufficient independent source support yet"})
        except Exception as exc:  # noqa: BLE001 — source activation must survive this
            result.skipped.append({"reason": f"formation error: {type(exc).__name__}: {exc}"})
        return result

    # -- policy ---------------------------------------------------------

    def _evaluate_signal(
        self,
        signal: DomainSignal,
        *,
        strong_self_ref: Optional[str],
        source_knowledge_ref: Optional[str] = None,
    ) -> Optional[DomainCandidate]:
        explicit = signal.origin == SIGNAL_USER_NAMED

        # Rule 1 — strong explicit: one observation is enough.
        if explicit and strong_self_ref:
            return self._form(
                signal,
                run_ids=[f"self:{strong_self_ref}"],
                support_kind=SupportKind.EXPLICIT_USER_NAMED,
                explicit=True,
                self_ref=strong_self_ref,
                reason="explicitly user-named and tied to a durable Self item (PROJECT/GOAL/INTEREST) in the same turn",
            )

        self_ref = self._matching_self_ref(signal.label)
        # `source_knowledge_ref` (the CONCEPT that IS this very source signal)
        # must never count as its own "separate" corroborating support — only
        # OTHER, pre-existing Knowledge is a genuine second, independent leg.
        other_knowledge_ref = self._matching_knowledge_ref(signal.label, exclude_id=source_knowledge_ref)
        has_extra_support = bool(self_ref or other_knowledge_ref)

        qualifies, reason = self._qualifies(signal, has_extra_support=has_extra_support)
        if not qualifies:
            return None

        support_kind = (
            SupportKind.SOURCE_GROUNDED_SIGNAL
            if signal.independence_keys
            else (SupportKind.EXPLICIT_USER_NAMED if explicit else SupportKind.INFERRED_CONVERSATION_SIGNAL)
        )
        return self._form(
            signal,
            run_ids=list(signal.source_run_ids),
            support_kind=support_kind,
            explicit=explicit,
            self_ref=self_ref,
            knowledge_ref=source_knowledge_ref or other_knowledge_ref,
            reason=reason,
        )

    @staticmethod
    def _qualifies(signal: DomainSignal, *, has_extra_support: bool) -> tuple[bool, str]:
        distinct_runs = len(set(signal.source_run_ids))
        distinct_independence = len(set(signal.independence_keys))

        if distinct_independence >= 2:
            return True, "two or more independent sources support this domain"
        if distinct_independence >= 1 and (distinct_runs >= 1 or has_extra_support):
            return True, "source-grounded support combined with separate conversation/Self/Knowledge support"
        if distinct_runs >= 2:
            return True, "two or more distinct conversation observations"
        if distinct_runs >= 1 and has_extra_support:
            return True, "one conversation observation combined with durable Self/Knowledge support"
        return False, "insufficient distinct observation support yet"

    def _form(
        self,
        signal: DomainSignal,
        *,
        run_ids: list[str],
        support_kind: SupportKind,
        explicit: bool,
        reason: str,
        self_ref: Optional[str] = None,
        knowledge_ref: Optional[str] = None,
    ) -> Optional[DomainCandidate]:
        candidate: Optional[DomainCandidate] = None
        independence_keys = list(dict.fromkeys(signal.independence_keys))
        refs = list(dict.fromkeys(run_ids))
        if not refs and not independence_keys:
            # Rule 1's immediate path has no run_id/independence signal of its
            # own to dedupe on — one synthetic, stable ref per signal is fine
            # since this only ever fires once (a second call for the same
            # signal.id is a no-op via _merge's own dedup).
            refs = [f"signal:{signal.id}"]
        for ref in refs:
            observation = DomainObservation(
                support_kind=support_kind,
                observation_ref=ref,
                reason=reason,
                explicit_user_named=explicit,
                self_ref=self_ref,
                knowledge_ref=knowledge_ref,
                signal_id=signal.id,
            )
            candidate = self.domain_candidates.form_or_reinforce(
                workspace_id=self.workspace_id, label=signal.label, observation=observation
            )
            if candidate is None:  # a REJECTED row already owns this label — stop, never partially write
                return None
        for key in independence_keys:
            observation = DomainObservation(
                support_kind=SupportKind.SOURCE_GROUNDED_SIGNAL,
                observation_ref=f"source:{key}",
                reason=reason,
                explicit_user_named=explicit,
                knowledge_ref=knowledge_ref,
                signal_id=signal.id,
                independence_key=key,
            )
            candidate = self.domain_candidates.form_or_reinforce(
                workspace_id=self.workspace_id, label=signal.label, observation=observation
            )
            if candidate is None:
                return None
        return candidate

    # -- bounded, deterministic cross-checks (no embeddings) -----------------

    def _matching_self_ref(self, label: str) -> Optional[str]:
        """Any active Self item (not only PROJECT/GOAL/INTEREST) counts as
        the "separate durable Self support" leg of rule 2/3 — that bar is
        deliberately lower than rule 1's immediate-formation gate, which
        stays restricted to STRONG_SELF_CATEGORIES in evaluate_turn."""
        label_tokens = tokenize(label)
        if not label_tokens:
            return None
        for item in self.personal_context.list_active(workspace_id=self.workspace_id):
            item_tokens = tokenize(f"{item.title} {item.content}")
            if label_tokens & item_tokens:
                return item.id
        return None

    def _matching_knowledge_ref(self, label: str, *, exclude_id: Optional[str] = None) -> Optional[str]:
        if self.knowledge_candidates is None:
            return None
        label_tokens = tokenize(label)
        if not label_tokens:
            return None
        ref = UniverseRef.for_workspace(self.workspace_id)
        for candidate in self.knowledge_candidates.list(owner=ref, kind=CandidateKind.CONCEPT, limit=MAX_KNOWLEDGE_SCAN):
            if candidate.id == exclude_id:
                continue
            title_tokens = tokenize(str(candidate.title or ""))
            if label_tokens & title_tokens:
                return candidate.id
        return None


__all__ = ["DomainFormationService", "FormationResult", "STRONG_SELF_CATEGORIES"]

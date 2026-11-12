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

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.growth_engine import GrowthOutcome, independence_key
from sai.knowledge.independence import KeyResolver
from sai.cognition.universe import UniverseRef
from sai.knowledge.concept_key import concept_key
from sai.runtime.domain_candidate import (
    DomainCandidate,
    DomainCandidateStore,
    DomainObservation,
    SupportKind,
    normalize_label,
)
from sai.runtime.domain_placement import DomainPlacement, DomainPlacementStore, PlacementObservation
from sai.runtime.domain_signal import (
    CANDIDATE_STATUS_NEEDS_SHELF as _SIGNAL_NEEDS_SHELF,
    CANDIDATE_STATUS_OPEN as _SIGNAL_OPEN,
    GROWTH_CANDIDATE_KIND,
    GROWTH_CANDIDATE_ORIGIN,
    DomainSignal,
    DomainSignalStore,
    is_archived,
    is_growth_candidate,
)
from sai.runtime.domain_signal import USER_NAMED as SIGNAL_USER_NAMED
from sai.runtime.lexical_bridge import core_overlap, core_tokens, tokenize
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.world_router import WorldRouterOutcome
from sai.vocabulary import REJECTED_STATUS

#: PROJECT/GOAL/INTEREST are the categories the ticket names as "durable Self
#: item" strong enough to license immediate formation (WORKING_CONTEXT and
#: IDENTITY_OR_SELF_DESCRIPTION were already PROJECT/PROFILE per ADR-034 —
#: PROFILE is deliberately excluded here, it is usually not domain-shaped).
STRONG_SELF_CATEGORIES = frozenset({"PROJECT", "GOAL", "INTEREST"})

MAX_KNOWLEDGE_SCAN = 200
#: LIB-GROWTH-DOMAIN-CAP-001: how many domains and signals a new label is compared with.
MAX_DOMAIN_SCAN = 500
#: ADR-126 point 11: at most this many active regions in a Workspace. Formation and the accepted
#: placement suggestion (library_reorg) both stop here.
MAX_DOMAINS = 8
#: The signal reason of a Concept that found no close domain while every domain slot was taken.
#: Kept for conversation-path CAP-001 behaviour; source growth no longer forms domains.
NEEDS_SHELF_REASON = "needs a shelf: no close domain, and the domain limit is reached"
#: LIB-GROWTH-DOMAIN-CANDIDATES-001: re-export candidate constants for tests and reorg.
#: Callers of this module: growth_service.from_activated_source → evaluate_source_growth;
#: SaiCore / cognition_worker → evaluate_turn. Existing file (WORLD-001B), not a new store.
CANDIDATE_KIND = GROWTH_CANDIDATE_KIND
CANDIDATE_STATUS_OPEN = _SIGNAL_OPEN
CANDIDATE_STATUS_NEEDS_SHELF = _SIGNAL_NEEDS_SHELF


def regions_full(store: DomainCandidateStore, workspace_id: str, label: str) -> bool:
    """True when this label is no active region yet and every region slot (MAX_DOMAINS) is taken."""
    norm = normalize_label(label)
    active = store.list_active(workspace_id=workspace_id, limit=MAX_DOMAIN_SCAN)
    if any(d.normalized_label == norm or norm in {normalize_label(a) for a in d.aliases} for d in active):
        return False
    return len(active) >= MAX_DOMAINS


@dataclass
class FormationResult:
    formed: list[DomainCandidate] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    #: WORLD-001C — placements written from the SAME evaluation pass.
    placements: list[DomainPlacement] = field(default_factory=list)
    #: TRACK-A A4: set when the broad except fired — the pass did not complete.
    error: Optional[str] = None
    #: LIB-GROWTH-DOMAIN-CAP-001: Concepts that matched no domain while the tree was full
    #: (conversation path). Source growth uses `candidates` instead.
    needs_shelf: list[dict[str, Any]] = field(default_factory=list)
    #: LIB-GROWTH-DOMAIN-CANDIDATES-001: growth domain signals (not formal DomainCandidates).
    candidates: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "formed": [{"id": c.id, "label": c.label, "lifecycle": c.lifecycle} for c in self.formed],
            "skipped": list(self.skipped),
            "error": self.error,
            "needs_shelf": list(self.needs_shelf),
            "candidates": list(self.candidates),
            "placements": [
                {"id": p.id, "knowledge_ref": p.knowledge_ref, "domain_ref": p.domain_ref, "lifecycle": p.lifecycle}
                for p in self.placements
            ],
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
        domain_placements: Optional[DomainPlacementStore] = None,
        enabled: bool = False,
    ) -> None:
        self.workspace_id = workspace_id
        self.personal_context = personal_context
        self.domain_signals = domain_signals
        self.domain_candidates = domain_candidates
        self.knowledge_candidates = knowledge_candidates
        # WORLD-001C: None means "placement not wired in" — a no-op, same
        # optionality discipline as knowledge_candidates above.
        self.domain_placements = domain_placements
        self.enabled = enabled
        # ADR-074: a ReflexShadow, set by SaiCore. None = no shadow placement.
        self.reflex: Optional[Any] = None
        # LIB-IDEAL-004: builds a KeyResolver over this Workspace's sources, set by SaiCore.
        # None = keys are read as stored; a folder key is then one source of its own.
        self.key_resolver: Optional[Callable[[], KeyResolver]] = None

    # -- conversation-turn entrypoint (WORLD-001A wiring) --------------------

    def evaluate_turn(
        self,
        outcome: WorldRouterOutcome,
        *,
        run_id: Optional[str] = None,
        knowledge_created: Optional[list[KnowledgeCandidate]] = None,
    ) -> FormationResult:
        """Never raises — same failure containment as GrowthService/
        PersonalWorldRouter. Called right after PersonalWorldRouter.route()
        with THAT turn's outcome only — never a full history rescan.

        `knowledge_created` (WORLD-001C) is this SAME turn's
        GrowthOutcome.created — the shared-turn placement bridge (Path A):
        Knowledge grown and Domain support observed in the same run_id are
        each other's PRIMARY evidence, cheaper and more reliable than
        comparing labels across two separately-generated pieces of text
        (WORLD-001B found real-model domain labels and Knowledge concept
        titles do not reliably share tokens even when they mean the same
        thing)."""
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
                elif self._tree_full(signal.label):
                    result.needs_shelf.append({"label": signal.label})
                    result.skipped.append({"label": label, "reason": "needs_shelf"})
                else:
                    result.skipped.append({"label": label, "reason": "does not yet qualify or was rejected"})

            if run_id and result.formed and self.domain_placements is not None:
                concepts = [c for c in (knowledge_created or []) if c.kind == CandidateKind.CONCEPT]
                result.placements.extend(
                    self._place_shared(
                        concepts,
                        result.formed,
                        observation_ref=run_id,
                        explicit=False,
                        support_kind=SupportKind.INFERRED_CONVERSATION_SIGNAL,
                        reason=f"Knowledge and Domain support both observed in conversation run {run_id}",
                    )
                )
        except Exception as exc:  # noqa: BLE001 — a chat turn must survive this
            result.error = f"{type(exc).__name__}: {exc}"
            result.skipped.append({"reason": f"formation error: {result.error}"})
        return result

    # -- source-growth entrypoint (LIVING-003 wiring) ------------------------

    def evaluate_source_growth(self, outcome: GrowthOutcome, *, source_ref: Optional[str], run_id: Optional[str]) -> FormationResult:
        """Deterministic, zero-model-call domain *candidates* from CONCEPT titles.

        LIB-GROWTH-DOMAIN-CANDIDATES-001: source growth never forms a formal
        DomainCandidate and never writes a placement. It only records a
        DomainSignal marked kind=candidate / origin=growth. A source gets a
        region and a placement when the Owner accepts a placement suggestion
        (library_reorg, ADR-126 point 12). Labels still join existing domains or open signals via
        existing_domain_label (CAP-001 lexical rules unchanged).
        """
        result = FormationResult()
        if not self.enabled or not outcome.changed:
            return result
        try:
            key = independence_key(source_ref)
            for candidate in outcome.created:
                if candidate.kind != CandidateKind.CONCEPT:
                    continue
                title = str(candidate.title or "").strip()
                if not title:
                    continue
                label = self.existing_domain_label(title)
                reason = "source-grounded concept from an activated source" + (
                    "" if label == title else f" ({title} joins an existing domain)"
                )
                signal = self.domain_signals.record(
                    workspace_id=self.workspace_id,
                    label=label,
                    origin="INFERRED",
                    reason=reason,
                    run_id=None,
                    independence_key=key,
                    metadata={
                        "kind": CANDIDATE_KIND,
                        "origin": GROWTH_CANDIDATE_ORIGIN,
                        "status": CANDIDATE_STATUS_OPEN,
                    },
                )
                result.candidates.append(
                    {
                        "signal_id": signal.id,
                        "concept_id": candidate.id,
                        "label": label,
                        "status": CANDIDATE_STATUS_OPEN,
                    }
                )
                result.skipped.append({"label": label, "reason": "growth_candidate"})
            self.shadow_place(outcome.created, result, run_id=run_id)
        except Exception as exc:  # noqa: BLE001 — source activation must survive this
            result.error = f"{type(exc).__name__}: {exc}"
            result.skipped.append({"reason": f"formation error: {result.error}"})
        return result

    def form_from_growth_candidate(
        self,
        label: str,
        *,
        source_knowledge_ref: Optional[str] = None,
    ) -> Optional[DomainCandidate]:
        """LIB-GROWTH-DOMAIN-CANDIDATES-001 / ADR-086: candidate → formal DomainCandidate.

        Growth only records DomainSignal candidates. Formal DomainCandidates form
        here (the candidate/reorg promotion layer): independence keys are resolved
        so one document's versions count once, and two independent sources are
        required unless other support legs qualify via ``_evaluate_signal``.
        """
        if not self.enabled or not label:
            return None
        signal = self.domain_signals.find_by_label(workspace_id=self.workspace_id, label=label)
        if signal is None or not is_growth_candidate(signal):
            return None
        return self._evaluate_signal(
            signal, strong_self_ref=None, source_knowledge_ref=source_knowledge_ref
        )

    def shadow_place(self, created: Optional[list[KnowledgeCandidate]], result: FormationResult, *,
                     run_id: Optional[str]) -> None:
        """ADR-074: Jev's placement for each new Concept, logged beside the
        placements this pass wrote (the baseline). Never writes a placement."""
        if self.reflex is None or not self.enabled:
            return
        concepts = [c for c in created or [] if c.kind == CandidateKind.CONCEPT]
        if not concepts:
            return
        domains = self.domain_candidates.list_active(workspace_id=self.workspace_id)
        for concept in concepts:
            baseline = sorted({p.domain_ref for p in result.placements if p.knowledge_ref == concept.id})
            self.reflex.domain_placement(concept.title, str(concept.payload.get("summary") or ""), domains,
                                         baseline, run_id=run_id or "")

    def _place_shared(
        self,
        concepts: list[KnowledgeCandidate],
        domains: list[DomainCandidate],
        *,
        observation_ref: str,
        explicit: bool,
        support_kind: SupportKind,
        reason: str,
        independence_keys: Optional[list[str]] = None,
    ) -> list[DomainPlacement]:
        """The many-to-many write: every concept created/strengthened this
        turn/run x every domain touched this same turn/run. Idempotent —
        DomainPlacementStore dedupes by (knowledge_ref, domain_ref) and by
        observation_ref/independence_key within that pair, so replaying the
        same run_id (or the same set of independence keys) never duplicates
        an edge or double-counts an observation."""
        if self.domain_placements is None:
            return []
        written: list[DomainPlacement] = []
        for concept in concepts:
            for domain in domains:
                placement: Optional[DomainPlacement] = None
                # Source-backed: one observation per distinct independence
                # key (mirrors the DOMAIN's own independence_groups exactly)
                # instead of one generic run-based observation — a run_id
                # here is often synthetic/absent, but the independence keys
                # are the real, meaningful distinct-observation identity.
                for key in independence_keys or []:
                    placement = self.domain_placements.record_or_reinforce(
                        workspace_id=self.workspace_id,
                        knowledge_ref=concept.id,
                        domain_ref=domain.id,
                        observation=PlacementObservation(
                            support_kind=support_kind,
                            observation_ref=f"source:{key}",
                            reason=reason,
                            explicit=explicit,
                            independence_key=key,
                        ),
                    )
                if placement is None:
                    placement = self.domain_placements.record_or_reinforce(
                        workspace_id=self.workspace_id,
                        knowledge_ref=concept.id,
                        domain_ref=domain.id,
                        observation=PlacementObservation(
                            support_kind=support_kind,
                            observation_ref=observation_ref,
                            reason=reason,
                            explicit=explicit,
                        ),
                    )
                written.append(placement)
        return written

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
                independence_keys=self._resolve(signal.independence_keys),
            )

        self_ref = self._matching_self_ref(signal.label)
        # `source_knowledge_ref` (the CONCEPT that IS this very source signal)
        # must never count as its own "separate" corroborating support — only
        # OTHER, pre-existing Knowledge is a genuine second, independent leg.
        other_knowledge_ref = self._matching_knowledge_ref(signal.label, exclude_id=source_knowledge_ref)
        has_extra_support = bool(self_ref or other_knowledge_ref)

        keys = self._resolve(signal.independence_keys)
        qualifies, reason = self._qualifies(signal, keys, has_extra_support=has_extra_support)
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
            independence_keys=keys,
        )

    def _resolve(self, keys: list[str]) -> list[str]:
        """LIB-IDEAL-004: a stored folder key counts as the document it came from."""
        resolver = self.key_resolver() if self.key_resolver is not None else KeyResolver()
        return resolver.keys(keys)

    @staticmethod
    def _qualifies(signal: DomainSignal, keys: list[str], *, has_extra_support: bool) -> tuple[bool, str]:
        distinct_runs = len(set(signal.source_run_ids))
        distinct_independence = len(set(keys))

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
        independence_keys: Optional[list[str]] = None,
    ) -> Optional[DomainCandidate]:
        candidate: Optional[DomainCandidate] = None
        if self._tree_full(signal.label):
            # One limit for every domain: the signal keeps its evidence and forms once a slot frees.
            return None
        independence_keys = list(dict.fromkeys(independence_keys or []))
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

    def existing_domain_label(self, label: str) -> str:
        """LIB-GROWTH-DOMAIN-CAP-001: the label a new source concept files its domain signal under.

        A label that a domain or signal already carries stays as it is. Otherwise the
        concept joins the closest active domain, else the closest open signal: the same
        concept key (concept_key synonyms), else core overlap (lexical_bridge.core_overlap:
        generic head words and tokens two targets carry removed; every core token of the
        smaller side shared, at least two). One shared word never joins, and a tie never
        joins. Nothing close keeps the label, so a new domain can form. Domains come
        first. A rejected label is never a target. Nothing here renames, merges or
        confirms a domain; a CONFIRMED domain only gains support, as an exact label did.
        """
        norm = normalize_label(label)
        domains = self.domain_candidates.list_all(workspace_id=self.workspace_id, limit=MAX_DOMAIN_SCAN)
        signals = [s for s in self.domain_signals.list_recent(workspace_id=self.workspace_id, limit=MAX_DOMAIN_SCAN)
                   if not is_archived(s)]
        known = {d.normalized_label for d in domains} | {normalize_label(a) for d in domains for a in d.aliases}
        if not norm or norm in known or any(normalize_label(s.label) == norm for s in signals):
            return label
        rejected = {d.normalized_label for d in domains if d.lifecycle == REJECTED_STATUS}
        active = [(d.label, [d.label, *d.aliases, d.display_name or "", *self._member_titles(d)]) for d in domains
                  if d.lifecycle != REJECTED_STATUS]
        open_signals = [(s.label, [s.label]) for s in signals if normalize_label(s.label) not in rejected]
        key = concept_key(label)
        for group in (active, open_signals):
            for target, names in group:
                if key and any(concept_key(n) == key for n in names if n):
                    return target
        # A word that two or more different targets carry ("protocol", "限制") names no subject.
        vocab: dict[str, set[str]] = {}
        for target, names in (*active, *open_signals):
            vocab.setdefault(normalize_label(target), set()).update(*(core_tokens(n) for n in names))
        spread = Counter(t for tokens in vocab.values() for t in tokens)
        words = {t for t in core_tokens(label) if spread[t] < 2}
        for group in (active, open_signals):
            scores = {target: core_overlap(words, {t for t in vocab[normalize_label(target)] if spread[t] < 2})
                      for target, _names in group}
            best = max(scores.values(), default=0)
            if best:
                winners = [t for t, v in scores.items() if v == best]
                # When in doubt, never join: a tie leaves the label as its own candidate.
                return winners[0] if len(winners) == 1 else label
        return label

    def _tree_full(self, label: str) -> bool:
        return regions_full(self.domain_candidates, self.workspace_id, label)

    def _member_titles(self, domain: DomainCandidate) -> list[str]:
        """Titles of the Concepts that already support this domain: its words grow with its members."""
        if self.knowledge_candidates is None:
            return []
        found = (self.knowledge_candidates.get(ref) for ref in domain.supporting_knowledge_refs)
        return [str(c.title or "") for c in found if c is not None and c.status != REJECTED_STATUS]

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


__all__ = [
    "DomainFormationService",
    "FormationResult",
    "MAX_DOMAINS",
    "STRONG_SELF_CATEGORIES",
    "CANDIDATE_KIND",
    "CANDIDATE_STATUS_OPEN",
    "CANDIDATE_STATUS_NEEDS_SHELF",
    "NEEDS_SHELF_REASON",
]

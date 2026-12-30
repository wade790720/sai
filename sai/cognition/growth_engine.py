"""The Knowledge Growth Engine.

A model proposes, this module validates, and only `CognitivePlane` writes
(LIVING-001). The delta comes from writes that returned, so a refused or
malformed proposal cannot inflate it.

"No durable change" is the normal result of an ordinary turn, and the
per-pass bounds are small, because a concept per greeting turns the universe
into noise.

Growth reads only what a person activated, never what a connector staged
(LIVING-002A).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from sai.cognition.candidates import CandidateError, CandidateKind, KnowledgeCandidate
from sai.cognition.capabilities import (
    CapabilityDenied,
    CognitivePlane,
    CognitiveProvenance,
    ProvenanceOrigin,
)
from sai.cognition.grounding import SourceMaterial, check_support, quote_in_segment, segment_id_for_quote
from sai.cognition.growth import GrowthDelta, GrowthEvent
from sai.cognition.projection import project_receipt_created
from sai.knowledge.ingestion.segment import segment_text
from sai.knowledge.models import RelationType
from sai.model_json import only_object, without_reasoning
from sai.models.egress import stays_here
from sai.models.schema import Capability, ModelRequest
from sai.paths import CONFIG_READ_ERRORS, load_sai_config

MAX_CONCEPTS = 5
MAX_RELATIONS = 8
MAX_EVIDENCE = 8
MAX_STRENGTHEN = 5
MAX_CHALLENGE = 5

EXTRACTION_TEMPERATURE = 0.0

EXTRACTION_MAX_OUTPUT_TOKENS = 8192

MAX_EXISTING_SHOWN = 24

MAX_INPUT_CHARS = 12000
ANSWER_SEPARATOR = "\n\nSAI: "


class GrowthOrigin(str, Enum):
    CONVERSATION = "CONVERSATION"
    ACTIVATED_SOURCE = "ACTIVATED_SOURCE"


class GrowthError(RuntimeError):
    """Raised when a growth pass cannot run at all.

    Never allowed to reach the user's conversation, see `GrowthOutcome`.
    """


@dataclass
class GrowthInput:
    """What a growth pass may read: the current turn or one source's
    segments, never the whole thread."""

    origin: GrowthOrigin
    text: str
    #: Thread id, or the ingestion run id of the activated source.
    reference: str
    run_id: str | None = None
    #: provider:external_id of the source, when there is one; the independence
    #: boundary (see `independence_key`).
    source_ref: str | None = None
    source_authority: str | None = None
    source_origin: str | None = None
    title: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    #: A conversation turn: how many leading characters of `text` are the person's own words. Their words may
    #: hold the separator themselves, so the split is not searched for.
    said_chars: int | None = None

    def __post_init__(self) -> None:
        # Guessing the split would put Sai's answer, which can repeat a page, outside the fence.
        if self.origin is GrowthOrigin.CONVERSATION and self.said_chars is None:
            raise ValueError("a conversation GrowthInput needs said_chars")

    def bounded_text(self) -> str:
        text = (self.text or "").strip()
        return text[:MAX_INPUT_CHARS]


@dataclass
class GrowthOutcome:
    """What a growth pass did. `ok` false with `error` set reports a failed
    pass, so the answer the person is reading survives a failed extraction."""

    ok: bool = True
    ran: bool = False
    delta: GrowthDelta = field(default_factory=GrowthDelta)
    event: GrowthEvent | None = None
    #: Every row the pass wrote or met again; domain placement reads all of them.
    created: list[KnowledgeCandidate] = field(default_factory=list)
    #: The ids in `created` that this pass did not add. The receipt leaves them out.
    known_ids: set[str] = field(default_factory=set)
    no_change_reason: str | None = None
    rejected: list[dict[str, Any]] = field(default_factory=list)
    #: KNOWLEDGE-TRUST-002: SOURCE_GROUNDED items whose support is not in the
    #: acquired material, kept as ASSISTANT_INFERENCE (evidence is refused).
    downgraded: list[dict[str, Any]] = field(default_factory=list)
    #: SEMANTIC-EXTRACTION-002: items whose quote was not in their segment,
    #: which are not written.
    quotes_discarded: int = 0
    error: str | None = None
    latency_ms: float | None = None
    input_chars: int = 0
    output_chars: int = 0
    provider: str | None = None
    #: The text stayed on this computer. None: not known.
    local: bool | None = None
    model: str | None = None
    #: LIVING-003-LIVE-003B: a GrowthEvent already exists for this run_id, so
    #: nothing ran. `delta` is empty because this call added nothing; `event`
    #: points at the original event.
    already_grown: bool = False

    @property
    def changed(self) -> bool:
        return not self.delta.is_empty()

    def receipt(self) -> dict[str, Any] | None:
        """What the UI shows after a turn. None when nothing durable happened:
        a receipt for an empty delta would claim growth that did not occur."""
        if not self.changed:
            return None
        added = {c.id: c for c in self.created if c.id not in self.known_ids}
        return {
            "delta": self.delta.model_dump(mode="json"),
            "event_id": self.event.id if self.event else None,
            "created": project_receipt_created(list(added.values())),
            "provider": self.provider,
            "local": self.local,
            "model": self.model,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "ran": self.ran,
            "changed": self.changed,
            "delta": self.delta.model_dump(mode="json"),
            "event_id": self.event.id if self.event else None,
            "created_ids": [c.id for c in self.created],
            "no_change_reason": self.no_change_reason,
            "rejected": list(self.rejected),
            "downgraded": list(self.downgraded),
            "quotes_discarded": self.quotes_discarded,
            "error": self.error,
            "latency_ms": self.latency_ms,
            "input_chars": self.input_chars,
            "output_chars": self.output_chars,
            "provider": self.provider,
            "model": self.model,
            "already_grown": self.already_grown,
        }


#: What the extractor may claim about where something came from.
EXTRACTION_ORIGINS: dict[str, ProvenanceOrigin] = {
    "USER_STATEMENT": ProvenanceOrigin.USER_STATEMENT,
    "PERSONAL_OBSERVATION": ProvenanceOrigin.PERSONAL_OBSERVATION,
    "ASSISTANT_INFERENCE": ProvenanceOrigin.ASSISTANT_INFERENCE,
    "SOURCE_GROUNDED": ProvenanceOrigin.SOURCE_GROUNDED,
}

#: Origins that cannot produce Evidence: Sai saying something is not evidence
#: that it is true. An inference may still raise a Concept.
NON_EVIDENTIAL_ORIGINS = frozenset({ProvenanceOrigin.ASSISTANT_INFERENCE})


def independence_key(source_ref: str | None) -> str | None:
    """What counts as one source for corroboration: `provider:external_id`.

    Two transcripts of one video are one source. Counting them twice would
    manufacture consensus, the mistake duplicate paths caused in F02.
    """
    ref = (source_ref or "").strip()
    return ref or None


EXTRACTION_PROMPT = """You read one exchange or one source and report what, if anything, is worth remembering as durable knowledge.

Return ONLY a JSON object. No prose, no code fence, no explanation outside it.

{
  "no_change_reason": "why nothing durable emerged, or null",
  "concepts":   [{"canonical_name": "", "aliases": [], "description": "", "use_existing": null, "origin": "", "rationale": "", "material": "", "support": ""}],
  "relations":  [{"source": "", "target": "", "relation_type": "RELATED_TO", "notes": "", "origin": "", "rationale": "", "material": "", "support": ""}],
  "evidence":   [{"target": "", "summary": "", "stance": "SUPPORTS", "origin": "", "rationale": "", "material": "", "support": ""}],
  "strengthen": [{"target": "", "note": "", "origin": "", "rationale": "", "material": "", "support": ""}],
  "challenge":  [{"target": "", "summary": "", "origin": "", "rationale": "", "material": "", "support": ""}]
}

WHAT IS WORTH KEEPING
A reusable principle. A domain concept. An explicit causal or mechanistic relation. An observation that will matter for a future decision. A source-backed fact or framework. A durable conceptual distinction. A correction of an existing belief. A meaningful cross-domain link.

WHAT IS NOT
Greetings. Questions about the interface. One-off commands. Debugging noise. Status. Filler. Restating something already known without adding to it. Preferences about language or visual style — those belong to Personal Context, not Knowledge.

RULES
- Returning everything empty with a no_change_reason is the NORMAL result. Most exchanges change nothing.
- Never propose something just to have proposed something.
- "use_existing" must be an id from EXISTING KNOWLEDGE when the idea is already there. Do not create a second spelling of an existing concept.
- "source" and "target" must be an id from EXISTING KNOWLEDGE or a canonical_name you are creating in this same response.
- "relation_type" is one of: __RELATION_TYPES__. No other value is accepted.
- "origin" is one of: USER_STATEMENT, PERSONAL_OBSERVATION, ASSISTANT_INFERENCE, SOURCE_GROUNDED.
- ASSISTANT_INFERENCE may propose a concept or relation. It may NOT produce evidence — your own reasoning is not an observation.
- In an EXCHANGE, SOURCE_GROUNDED is allowed ONLY for what the SOURCE MATERIAL itself says: set "material" to its id (M1…) and "support" to a short verbatim quote copied from that material (under 300 characters) that states the claim, including any number in it. What only SAI's answer says — even with a citation like [1] — is ASSISTANT_INFERENCE. Without an exact quote, use ASSISTANT_INFERENCE.
- "rationale" says why this is durable beyond this exchange. An item without one is dropped.
- Keep to the language of the material.
- "aliases": up to 3 other names for the SAME concept, e.g. its name in the language the user wrote in when the material is in another language. Names only — never a description, a claim or a translation of one.
- Maximums: __BOUNDS__.
- Do not include any reasoning outside the JSON."""


def extraction_system_prompt() -> str:
    """The extraction contract with the bounds filled in.

    Uses replace, not str.format, because str.format reads every brace in the
    JSON skeleton as a format field.
    """
    from sai.runtime.fence import FENCE_RULE

    bounds = (
        f"{MAX_CONCEPTS} concepts, {MAX_RELATIONS} relations, "
        f"{MAX_EVIDENCE} evidence, {MAX_STRENGTHEN} strengthen, "
        f"{MAX_CHALLENGE} challenge"
    )
    types = ", ".join(t.value for t in RelationType)
    return EXTRACTION_PROMPT.replace("__BOUNDS__", bounds).replace("__RELATION_TYPES__", types) + f"\n- {FENCE_RULE}"


class KnowledgeGrowthEngine:
    def __init__(
        self,
        plane: CognitivePlane,
        *,
        router: Any = None,
        model: str | None = None,
        max_output_tokens: int = EXTRACTION_MAX_OUTPUT_TOKENS,
        provider: str | None = None,
        models: list[str] | None = None,
    ) -> None:
        self.plane = plane
        self.router = router
        self.model = model
        self.max_output_tokens = max_output_tokens
        # GROWTH-PROVIDER-BIND-001: the provider that answered the turn, or a
        # library grant's. None uses the normal extraction routing.
        self.provider = provider
        self.models = models

    def grow(self, growth_input: GrowthInput, *, existing: list[dict[str, Any]] | None = None) -> GrowthOutcome:
        """Run one growth pass. Never raises: the caller is a conversation
        turn or a source activation, and neither may fail because extraction did.
        """
        started = datetime.now(timezone.utc)
        outcome = GrowthOutcome(input_chars=len(growth_input.bounded_text()))

        try:
            if not growth_input.bounded_text():
                outcome.no_change_reason = "nothing to read"
                return outcome
            if self.router is None:
                raise GrowthError("no model router configured for growth")

            raw = self._extract(growth_input, existing or [])
            outcome.ran = True
            outcome.output_chars = len(raw.text or "")
            outcome.provider = raw.provider
            outcome.local = stays_here(self.router, raw.provider)
            outcome.model = raw.model

            proposal = parse_proposal(raw.text or "")
            outcome.no_change_reason = proposal.get("no_change_reason") or None
            self._apply(proposal, growth_input, outcome, existing or [])

        except Exception as exc:
            outcome.ok = False
            outcome.error = f"{type(exc).__name__}: {exc}"
            outcome.provider = outcome.provider or self.provider
        finally:
            outcome.latency_ms = (
                datetime.now(timezone.utc) - started
            ).total_seconds() * 1000.0
            outcome.delta = self.plane.delta
            outcome.known_ids = {c.id for c in outcome.created} - self.plane.added_ids
            # A retry that finds every row already counted still records its event:
            # the partial one alone would make each later pass call the model again.
            if not outcome.delta.is_empty() or (outcome.ok and self.plane.met_any):
                # TRACK-A A3: a pass that wrote rows and then raised is marked
                # partial, so GrowthService lets a retry re-run it.
                if not outcome.ok:
                    self.plane.event_metadata.update(partial=True, error=outcome.error)
                outcome.event = self.plane.record_growth(summary=_summary_for(growth_input))
        return outcome

    def _extract(self, growth_input: GrowthInput, existing: list[dict[str, Any]]) -> Any:
        prompt = build_extraction_prompt(growth_input, existing)
        request = ModelRequest(
            prompt=prompt,
            system=extraction_system_prompt(),
            capability=Capability.KNOWLEDGE_EXTRACTION.value,
            temperature=EXTRACTION_TEMPERATURE,
            max_tokens=self.max_output_tokens,
        )
        if not self.provider:
            return self.router.generate_request(
                request, task_type="knowledge_extraction", model=self.model
            )
        # GROWTH-PROVIDER-BIND-001: only the bound provider's chain, never another provider or the mock.
        from sai.models.provider_chain import CHAIN_USED_UP, provider_chain, used_up, walk
        from sai.runtime.understand import thinking_off

        models = self.models or provider_chain(self.router, self.provider, request.capability)
        # SAI-428 (Owner 2026-11-14): growth turns thinking off, the same switch as understand.
        # One request serves the whole chain; the field is harmless on a Qwen model without thinking.
        if any(thinking_off(self.provider, m, self.router) for m in (models or [None])):
            request.metadata = {**(request.metadata or {}), "extra_body": {"enable_thinking": False}}
        response, attempts, _stop = walk(self.router, request, provider=self.provider, models=models,
                                         task_type="knowledge_extraction")
        if getattr(response, "status", "ok") != "ok" or getattr(response, "error", None):
            reason = CHAIN_USED_UP if used_up(response, attempts) else getattr(response, "error_code", None) or "no_model"
            raise GrowthError(f"{reason} at {self.provider}: {getattr(response, 'error', '') or ''}".strip())
        return response

    def _apply(
        self,
        proposal: dict[str, Any],
        growth_input: GrowthInput,
        outcome: GrowthOutcome,
        existing: list[dict[str, Any]] | None = None,
    ) -> None:
        created_names: dict[str, str] = {}
        segments = _source_segments(growth_input)

        for item in _bounded(proposal.get("concepts"), MAX_CONCEPTS, outcome, "concepts"):
            name = _text(item.get("canonical_name"))
            existing_ref = _text(item.get("use_existing"))
            if existing_ref:
                # K-003B: use_existing counts only for a Concept this workspace
                # has; any other id is rejected.
                problem = self.plane.use_existing_problem(existing_ref)
                if problem:
                    outcome.rejected.append(
                        {"kind": "concept", "name": name, "ref": existing_ref, "reason": problem}
                    )
                    continue
                created_names[_norm(name)] = existing_ref
                # Without a rationale the reuse still resolves the name; it only cites no file.
                if _text(item.get("rationale")):
                    prov = self._provenance(item, growth_input, outcome, kind="concept", segments=segments)
                    if prov is not None:
                        self.plane.cite_existing(existing_ref, prov)
                continue
            if not name:
                outcome.rejected.append({"kind": "concept", "reason": "no canonical_name"})
                continue
            prov = self._provenance(item, growth_input, outcome, kind="concept", segments=segments)
            if prov is None:
                continue
            try:
                candidate = self.plane.propose_concept(
                    canonical_name=name,
                    description=_text(item.get("description")) or None,
                    aliases=_aliases(item.get("aliases"), name),
                    provenance=prov,
                )
            except (CandidateError, CapabilityDenied) as exc:
                outcome.rejected.append({"kind": "concept", "name": name, "reason": str(exc)})
                continue
            outcome.created.append(candidate)
            created_names[_norm(name)] = str(candidate.payload.get("id") or candidate.id)

        resolve = _resolver(created_names, _shown_names(existing or []))

        for item in _bounded(proposal.get("relations"), MAX_RELATIONS, outcome, "relations"):
            (source, source_problem), (target, target_problem) = (
                resolve(_text(item.get("source"))), resolve(_text(item.get("target"))))
            if source_problem or target_problem:
                outcome.rejected.append({"kind": "relation", "ref": f"{source}->{target}",
                                         "reason": source_problem or target_problem})
                continue
            prov = self._provenance(item, growth_input, outcome, kind="relation", segments=segments)
            if prov is None:
                continue
            try:
                candidate = self.plane.propose_relation(
                    source_ref=source,
                    target_ref=target,
                    relation_type=_text(item.get("relation_type")) or "RELATED_TO",
                    notes=_text(item.get("notes")) or None,
                    provenance=prov,
                )
            except (CandidateError, CapabilityDenied) as exc:
                outcome.rejected.append(
                    {"kind": "relation", "ref": f"{source}->{target}", "reason": str(exc)}
                )
                continue
            outcome.created.append(candidate)

        evidence_items = list(_bounded(proposal.get("evidence"), MAX_EVIDENCE, outcome, "evidence"))
        challenges = list(
            _bounded(proposal.get("challenge"), MAX_CHALLENGE, outcome, "challenge")
        )
        for item in challenges:
            item = dict(item)
            item["stance"] = "CHALLENGES"
            evidence_items.append(item)

        for item in evidence_items:
            target, problem = resolve(_text(item.get("target")))
            if problem:
                outcome.rejected.append({"kind": "evidence", "ref": target, "reason": problem})
                continue
            prov = self._provenance(item, growth_input, outcome, kind="evidence", segments=segments)
            if prov is None:
                continue
            try:
                candidate = self.plane.add_evidence(
                    target_ref=target,
                    summary=_text(item.get("summary")),
                    stance=_text(item.get("stance")) or "SUPPORTS",
                    provenance=prov,
                )
            except (CandidateError, CapabilityDenied) as exc:
                outcome.rejected.append({"kind": "evidence", "ref": target, "reason": str(exc)})
                continue
            outcome.created.append(candidate)

        for item in _bounded(proposal.get("strengthen"), MAX_STRENGTHEN, outcome, "strengthen"):
            target, problem = resolve(_text(item.get("target")))
            if problem:
                outcome.rejected.append({"kind": "strengthen", "ref": target, "reason": problem})
                continue
            prov = self._provenance(item, growth_input, outcome, kind="strengthen", segments=segments)
            if prov is None:
                continue
            try:
                candidate = self.plane.strengthen(
                    target_ref=target, note=_text(item.get("note")) or None, provenance=prov
                )
            except (CandidateError, CapabilityDenied) as exc:
                outcome.rejected.append({"kind": "strengthen", "ref": target, "reason": str(exc)})
                continue
            outcome.created.append(candidate)

    def _provenance(
        self,
        item: dict[str, Any],
        growth_input: GrowthInput,
        outcome: GrowthOutcome,
        *,
        kind: str,
        segments: list[Any] | None = None,
    ) -> CognitiveProvenance | None:
        rationale = _text(item.get("rationale"))
        if not rationale:
            outcome.rejected.append({"kind": kind, "reason": "no rationale for durability"})
            return None
        quote = _text(item.get("support"))
        if (
            growth_input.origin is GrowthOrigin.ACTIVATED_SOURCE
            and quote
            and not quote_in_segment(segments or [], quote, _text(item.get("segment_id")) or None)
        ):
            outcome.quotes_discarded += 1
            self.plane.event_metadata["quotes_discarded"] = outcome.quotes_discarded
            outcome.rejected.append({"kind": kind, "reason": "quote is not in the segment"})
            return None

        declared = _text(item.get("origin")).upper()
        origin = EXTRACTION_ORIGINS.get(declared)
        if origin is None:
            origin = (
                ProvenanceOrigin.SOURCE_GROUNDED
                if growth_input.origin is GrowthOrigin.ACTIVATED_SOURCE
                else ProvenanceOrigin.ASSISTANT_INFERENCE
            )

        key = independence_key(growth_input.source_ref)
        refs = [key] if key else []
        support: str | None = None
        locator: str | None = None
        grounded_in = None
        # KNOWLEDGE-TRUST-002: in an exchange the model's SOURCE_GROUNDED label
        # is a claim. Only a verbatim quote in the acquired material, holding
        # the claim's figures, keeps it; otherwise the item is Sai's inference.
        if (
            growth_input.origin is GrowthOrigin.CONVERSATION
            and origin is ProvenanceOrigin.SOURCE_GROUNDED
        ):
            materials = [SourceMaterial.from_dict(m) for m in growth_input.metadata.get("source_material") or []]
            claim = _claim_text(item, kind)
            material, why = check_support(claim, item.get("material"), item.get("support"), materials)
            if material is None:
                origin = ProvenanceOrigin.ASSISTANT_INFERENCE
                outcome.downgraded.append({"kind": kind, "claim": claim[:160], "reason": why})
            else:
                refs = [material.ref]
                tag = f" [{material.kind}, {material.authority}]" if material.authority == "MODEL_DERIVED" else ""
                support = f"{material.id} {material.ref}{tag}: {_text(item.get('support'))[:300]}"
                # RUNTIME-CHAT-003B: a page only when validation proved one.
                locator = f"page:{material.page}" if material.page else None
                grounded_in = material
        elif (
            growth_input.origin is GrowthOrigin.ACTIVATED_SOURCE
            and origin is ProvenanceOrigin.SOURCE_GROUNDED
            and require_quote_for_activated_source()
        ):
            # TRACK-A B2 (flagged): the activated text is the material, and an
            # item without a verbatim quote from it is Sai's inference.
            source = SourceMaterial(
                id="M1", ref=growth_input.source_ref or growth_input.reference, title=growth_input.title or "",
                authority=growth_input.source_authority or "UNKNOWN", kind="activated_source",
                text=growth_input.bounded_text(),
            )
            claim = _claim_text(item, kind)
            material, why = check_support(claim, item.get("material") or source.id, item.get("support"), [source])
            if material is None:
                origin = ProvenanceOrigin.ASSISTANT_INFERENCE
                outcome.downgraded.append({"kind": kind, "claim": claim[:160], "reason": why})
            else:
                support = f"{material.id} {material.ref}: {_text(item.get('support'))[:300]}"
        elif (
            growth_input.origin is GrowthOrigin.ACTIVATED_SOURCE
            and quote
            and not require_quote_for_activated_source()
        ):
            # TRACK-A B2 off: the quote already passed quote_in_segment.
            segment_id = _segment_id_for(item, segments or [])
            label = segment_id or _text(growth_input.source_ref) or _text(growth_input.reference)
            if label:
                support = f"{label}: {quote[:300]}"

        if kind == "evidence" and origin in NON_EVIDENTIAL_ORIGINS:
            outcome.rejected.append(
                {
                    "kind": kind,
                    "reason": (
                        "an assistant inference is not evidence — Sai saying something "
                        "does not make it an observation about the world"
                    ),
                }
            )
            return None

        return CognitiveProvenance(
            origin=origin,
            run_id=growth_input.run_id,
            source_refs=refs,
            note=rationale[:400],
            support=support,
            locator=locator,
            # RUNTIME-CHAT-003E: what the grounding rests on, as a durable reference.
            source_authority=grounded_in.authority if grounded_in else None,
            representation=grounded_in.kind if grounded_in else None,
            source_snapshot=grounded_in.snapshot if grounded_in else None,
            segment_id=_segment_id_for(item, segments or []),
        )


def _source_segments(growth_input: GrowthInput) -> list[Any]:
    supplied = growth_input.metadata.get("segments")
    if isinstance(supplied, list) and supplied:
        return list(supplied)
    ref = growth_input.source_ref or growth_input.reference or "source"
    return segment_text(growth_input.bounded_text(), source_ref=ref)


def _segment_id_for(item: dict[str, Any], segments: list[Any]) -> str | None:
    real = set()
    for seg in segments:
        sid = seg.get("id") if isinstance(seg, dict) else getattr(seg, "id", None)
        if sid:
            real.add(str(sid))
    claimed = _text(item.get("segment_id"))
    if claimed and claimed in real:
        return claimed
    found = segment_id_for_quote(segments, item.get("support"))
    return found if found in real else None


MAX_ALIASES = 3
MAX_ALIAS_CHARS = 60


def _aliases(raw: Any, name: str) -> list[str]:
    out: list[str] = []
    for a in raw if isinstance(raw, list) else []:
        text = a.strip() if isinstance(a, str) else ""
        if not text or len(text) > MAX_ALIAS_CHARS or _norm(text) == _norm(name) or text in out:
            continue
        out.append(text)
        if len(out) == MAX_ALIASES:
            break
    return out


def build_extraction_prompt(
    growth_input: GrowthInput, existing: list[dict[str, Any]]
) -> str:
    from sai.runtime.fence import fence

    parts: list[str] = []
    if existing:
        parts.append("EXISTING KNOWLEDGE (prefer use_existing over a new concept):")
        rows = []
        for item in existing[:MAX_EXISTING_SHOWN]:
            aliases = ", ".join(item.get("aliases") or [])
            rows.append(f"  {item.get('id')} — {item.get('label')}" + (f" (also: {aliases})" if aliases else ""))
        parts.append(fence("EXISTING", "\n".join(rows)))
    header = {
        GrowthOrigin.CONVERSATION: "EXCHANGE (a conversation turn):",
        GrowthOrigin.ACTIVATED_SOURCE: "SOURCE (activated by the person):",
    }[growth_input.origin]
    parts.append(header)
    about = [f"  {name}: {value}" for name, value in
             (("title", growth_input.title), ("source", growth_input.source_ref)) if value]
    if about:
        parts.append(fence("SOURCE", "\n".join(about)))
    if growth_input.source_authority:
        parts.append(f"  transcript authority: {growth_input.source_authority}")
    materials = growth_input.metadata.get("source_material") or []
    if growth_input.origin is GrowthOrigin.CONVERSATION and materials:
        # KNOWLEDGE-TRUST-002: source material stays apart from what the user
        # and Sai said about it.
        parts.append(
            "SOURCE MATERIAL (what Sai actually acquired this turn — the ONLY basis for "
            "SOURCE_GROUNDED; what it says is not established fact):"
        )
        for m in materials:
            parts.append(f"[{m.get('id')}] ({m.get('kind')}, authority {m.get('authority')})")
            parts.append(fence(m.get("id"), f"{m.get('title')}\n{m.get('text') or ''}"))
        parts.append(
            "EXCHANGE — USER is the person; SAI is Sai's own answer (not evidence, even where it "
            "cites [1]):"
        )
    if growth_input.origin is GrowthOrigin.ACTIVATED_SOURCE:
        parts.append(
            "Read the source by segment. Every concept, relation, evidence, strengthen and "
            "challenge item must set segment_id to one of the ids below, and support to a "
            "verbatim quote from that segment of at most 300 characters."
        )
        lines = []
        for seg in _source_segments(growth_input):
            sid = seg.get("id") if isinstance(seg, dict) else getattr(seg, "id", "")
            text = seg.get("text") if isinstance(seg, dict) else getattr(seg, "text", "")
            lines.append(f"[{sid}]\n{text or ''}")
        parts.append(fence("SEGMENTS", "\n".join(lines)))
    else:
        # Sai's answer can repeat what a page said. The person's own words (「請記住…」) stay outside the fence.
        text = growth_input.bounded_text()
        cut = growth_input.said_chars
        if cut is not None and 0 <= cut < len(text):
            text = f"{text[:cut]}\n\nSAI:\n{fence('SAI', text[cut + len(ANSWER_SEPARATOR) :])}"
        parts.append(text)
    return "\n".join(parts)


def _claim_text(item: dict[str, Any], kind: str) -> str:
    fields = {
        "concept": ("canonical_name", "description"),
        "relation": ("notes",),
        "evidence": ("summary",),
        "strengthen": ("note",),
    }.get(kind, ("summary", "note", "description"))
    return " ".join(_text(item.get(f)) for f in fields if _text(item.get(f)))


def parse_proposal(raw: str) -> dict[str, Any]:
    """Read the model's JSON, tolerating a code fence and surrounding prose.

    A malformed proposal raises, so it reports a failure instead of passing
    for an ordinary no-change turn.
    """
    text = without_reasoning(raw)
    # A JSON string cannot hold a raw newline, so a fence that starts a line is never inside the answer.
    if fence := re.search(r"^\s*```(?:json)?\s*(?=\{)", text, re.MULTILINE):
        text = text[fence.end() :]
    data = only_object(text)
    if data is None:
        raise GrowthError("extractor did not return one usable JSON object")
    return data


def _bounded(
    items: Any, limit: int, outcome: GrowthOutcome, kind: str
) -> list[dict[str, Any]]:
    rows = [i for i in (items or []) if isinstance(i, dict)]
    if len(rows) > limit:
        outcome.rejected.append(
            {"kind": kind, "reason": f"proposed {len(rows)}, bound is {limit}"}
        )
    return rows[:limit]


def _shown_names(existing: list[dict[str, Any]]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    names: dict[str, set[str]] = {}
    aliases: dict[str, set[str]] = {}
    for row in existing[:MAX_EXISTING_SHOWN]:
        ref = _text(row.get("id"))
        if not ref:
            continue
        for text in {_text(row.get("name")), _text(row.get("label"))} - {""}:
            names.setdefault(_norm(text), set()).add(ref)
        for text in row.get("aliases") or []:
            if _text(text):
                aliases.setdefault(_norm(text), set()).add(ref)
    return names, aliases


def _resolver(created: dict[str, str], shown: tuple[dict[str, set[str]], dict[str, set[str]]]):
    def resolve(ref: str) -> tuple[str, str | None]:
        key = _norm(ref)
        if key in created:
            return created[key], None
        ids = next((table[key] for table in shown if table.get(key)), set())
        if len(ids) > 1:
            return ref, f"ambiguous name {ref!r}: matches {', '.join(sorted(ids))}"
        return (next(iter(ids)) if ids else ref), None

    return resolve


def _norm(text: str) -> str:
    return re.sub(r"[\s_\-]+", "", str(text or "")).lower()


def _text(value: Any) -> str:
    return str(value or "").strip()


def require_quote_for_activated_source() -> bool:
    """TRACK-A B2 flag `growth.require_quote_for_activated_source`, default OFF."""
    try:
        section = (load_sai_config() or {}).get("growth")
    except CONFIG_READ_ERRORS as exc:
        logging.getLogger(__name__).warning(
            "config/sai.yaml unreadable, growth.require_quote_for_activated_source stays off (%s)", type(exc).__name__)
        return False
    return isinstance(section, dict) and bool(section.get("require_quote_for_activated_source", False))


def _summary_for(growth_input: GrowthInput) -> str:
    if growth_input.origin is GrowthOrigin.ACTIVATED_SOURCE:
        return f"from activated source {growth_input.title or growth_input.reference}"
    return f"from conversation {growth_input.reference}"


__all__ = [
    "EXTRACTION_MAX_OUTPUT_TOKENS",
    "EXTRACTION_ORIGINS",
    "EXTRACTION_PROMPT",
    "MAX_CHALLENGE",
    "MAX_CONCEPTS",
    "MAX_EVIDENCE",
    "MAX_RELATIONS",
    "MAX_STRENGTHEN",
    "NON_EVIDENTIAL_ORIGINS",
    "GrowthError",
    "GrowthInput",
    "GrowthOrigin",
    "GrowthOutcome",
    "KnowledgeGrowthEngine",
    "build_extraction_prompt",
    "extraction_system_prompt",
    "independence_key",
    "parse_proposal",
]

"""Personal World Router — WORLD-001A.

Lives in sai.runtime, not sai.cognition: it imports PersonalContextStore and
DomainSignalStore (both runtime stores), and sai.cognition must never import
sai.runtime back (the same direction rule LIVING-003 already established —
see sai/vocabulary.py's own docstring for why that broke once before).

After a completed conversation turn, Growth (sai.cognition.growth_engine)
already asks one question: is there reusable, external Knowledge here? This
module asks a different question about the SAME turn: does it say something
about the user themselves (SELF), or signal interest in a topic area
(DOMAIN_SIGNAL) — without forcing either through KnowledgeCandidate just to
reuse that pipeline.

    completed turn
        │
        ├─► Knowledge Growth (existing, unchanged)
        │
        └─► Personal World Router (this module)
                ├─► Self items      → PersonalContextStore (existing store)
                └─► Domain signals  → DomainSignalStore (WORLD-001A, new)

Most turns are transient (greetings, debugging, one-off syntax questions,
runtime status) and must produce neither — Section D of WORLD-001A. A cheap,
deterministic pre-filter (`looks_transient`) skips the model call entirely
for the obviously-transient majority, so this module does not double the
per-turn model cost the way an unconditional second extraction call would
("do not run multiple expensive models per ordinary turn"). A turn that is
knowledge-worthy AND self-relevant still costs two calls in v0.1 (one from
Growth, one here) — a known, documented tradeoff, not silently hidden (see
WORLD-001A report, Section H).

FAILURE IS CONTAINED HERE — same discipline as GrowthService.run(): the
person already has their answer; losing it to a routing failure would be
the worst possible trade.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Optional

from sai.models.schema import Capability, ModelRequest
from sai.runtime.domain_signal import DomainSignalStore
from sai.runtime.domain_signal import INFERRED as SIGNAL_INFERRED
from sai.runtime.domain_signal import USER_NAMED as SIGNAL_USER_NAMED
from sai.runtime.personal_context import (
    PersonalContextCategory,
    PersonalContextOrigin,
    PersonalContextProvenance,
    PersonalContextStore,
)
from sai.paths import load_sai_config
from sai.vocabulary import CANDIDATE_STATUS


def normalize(text: str) -> str:
    """Same rule as sai.cognition.grounding.normalize (width/case folded, no
    whitespace, punctuation or symbols). Copied, not imported: world routing
    must never import the Knowledge pipeline (test_world_001a boundary)."""
    folded = unicodedata.normalize("NFKC", text or "").casefold()
    return "".join(ch for ch in folded if unicodedata.category(ch)[0] not in ("Z", "P", "S", "C"))


#: TRACK-A B1: a verbatim match must be substantial — a one-character or
#: common-word "match" launders a model-authored item into the person's words.
MIN_QUOTE_CHARS = 8


def _quote_span(user_text: str, content: str) -> Optional[str]:
    """The person's own words for `content` (the span of the NFKC-folded user
    text whose normalized form equals normalized `content`), or None when the
    content is not in the text or is too short to count (< MIN_QUOTE_CHARS
    normalized characters — unconditionally: "I am" or "我 喜歡" with an
    inserted space must not count as a statement). Substring matching cannot
    tell a quotation ("my boss says …") from the person's own view — the span
    is stored so a reviewer can."""
    needle = normalize(content)
    if len(needle) < MIN_QUOTE_CHARS:
        return None
    raw = str(user_text or "")
    hay: list[str] = []
    index: list[int] = []  # hay position -> index of the raw character it came from
    for i, ch in enumerate(raw):
        for sub in unicodedata.normalize("NFKC", ch).casefold():
            if unicodedata.category(sub)[0] not in ("Z", "P", "S", "C"):
                hay.append(sub)
                index.append(i)
    k = "".join(hay).find(needle)
    if k < 0:
        return None
    return raw[index[k]: index[k + len(needle) - 1] + 1]  # the person's exact characters


def world_enabled_from_config() -> bool:
    """Default OFF, unlike growth's default-on. This is a brand-new, not-yet
    product-consumed path that would otherwise silently add a second real
    model call to every non-transient turn on top of Growth's own — a real
    cost the ticket explicitly warns against. Turning it on is one line in
    config/sai.yaml (world.enabled: true), same seam as growth.enabled."""
    try:
        config = load_sai_config() or {}
    except Exception:  # noqa: BLE001 — an unreadable config must not break startup
        return False
    section = config.get("world")
    if not isinstance(section, dict):
        return False
    return bool(section.get("enabled", False))


def require_verbatim_user_statement_from_config() -> bool:
    """TRACK-A B1 flag `world.require_verbatim_user_statement` — default OFF."""
    try:
        section = (load_sai_config() or {}).get("world")
    except Exception:  # noqa: BLE001 — an unreadable config never changes behaviour
        return False
    return isinstance(section, dict) and bool(section.get("require_verbatim_user_statement", False))

# Reuses the same reading-task discipline as Growth's own extraction —
# bounded JSON, low temperature, small output budget.
ROUTING_TEMPERATURE = 0.0
ROUTING_MAX_OUTPUT_TOKENS = 2048
MAX_INPUT_CHARS = 4000
MAX_SELF_ITEMS = 4
MAX_DOMAIN_SIGNALS = 3

_VALID_CATEGORIES = {c.value for c in PersonalContextCategory}

# --- sensitive-topic guard ---------------------------------------------------
#
# WORLD-001A PRIVACY: never let an INFERRED (Sai-guessed) Self item durably
# record a sensitive personal attribute. An explicit user statement is not
# filtered here — the person said it themselves, with EXPLICIT_USER_STATEMENT
# provenance, and this module still never generalizes it into Knowledge.
# Deliberately a keyword heuristic, not an ML classifier or a privacy
# platform — v0.1 scope, matching the ticket's own "do not build a full
# privacy platform in this ticket."
_SENSITIVE_KEYWORDS = (
    # medical / health
    "疾病", "診斷", "病史", "憂鬱症", "焦慮症", "精神病", "癌症", "愛滋", "hiv",
    "disease", "diagnosis", "medical condition", "mental illness", "depression",
    "cancer",
    # religion
    "信仰", "宗教", "佛教徒", "基督徒", "穆斯林", "religion", "religious belief",
    # political ideology
    "政黨", "政治立場", "政治傾向", "political party", "political ideology",
    # sexual orientation / sex life
    "性取向", "性傾向", "sexual orientation", "sex life",
    # race / ethnicity
    "種族", "族裔", "ethnicity", "race",
    # criminal history
    "前科", "犯罪紀錄", "criminal record", "criminal history",
)


def looks_sensitive(text: str) -> bool:
    lowered = (text or "").lower()
    return any(kw.lower() in lowered for kw in _SENSITIVE_KEYWORDS)


# --- transient pre-filter (no model call) -----------------------------------

_ACK_ONLY = {
    "hi", "hello", "hey", "ok", "okay", "thanks", "thank you", "yo",
    "嗨", "哈囉", "你好", "謝謝", "感謝", "好", "好的", "ok的", "測試", "test", "ping",
}
_STRIP_PUNCT_RE = re.compile(r"[!?.,~。！？，、\s]+")
_DEBUG_MARKERS = ("traceback", "error:", "錯誤", "exception", "stack trace")
_SELF_REF_RE = re.compile(r"我|(?<![A-Za-z])(?:i|my|me)(?![A-Za-z])", re.IGNORECASE)


def looks_transient(user_text: str) -> bool:
    """Cheap, deterministic — never a model call. Biased to NOT skip: a false
    negative here just costs one extra (bounded, cheap) model call; a false
    positive would silently drop real Self/domain content, which is worse."""
    text = (user_text or "").strip()
    if len(text) < 6:
        return True
    bare = _STRIP_PUNCT_RE.sub("", text).lower()
    if bare in _ACK_ONLY:
        return True
    lowered = text.lower()
    if len(text) < 200 and any(m in lowered for m in _DEBUG_MARKERS) and not _SELF_REF_RE.search(text):
        return True
    return False


# --- extraction contract -----------------------------------------------------

ROUTING_SYSTEM_PROMPT = """You read one conversation turn and report two SEPARATE, OPTIONAL things about it — never a chat answer, never prose outside the JSON.

Return ONLY a JSON object:
{
  "self_items": [{"category": "", "title": "", "content": "", "origin": ""}],
  "domain_signals": [{"label": "", "reason": "", "origin": ""}]
}

SELF_ITEMS — durable facts ABOUT THE USER THEMSELVES (not external knowledge, not a fact about the world):
- category is one of: PROFILE, PREFERENCE, VALUE, GOAL, PROJECT, CONSTRAINT, LANGUAGE, INTEREST.
- origin is "USER_STATEMENT" only when the user directly said this about themselves; "ASSISTANT_INFERENCE" when you are inferring it from context rather than a direct statement.
- Never invent a sensitive personal attribute (health/medical, religion, political ideology, sexual orientation, race/ethnicity, criminal history) as ASSISTANT_INFERENCE. Only record such a thing when the user stated it directly, with origin USER_STATEMENT.
- Do not record a durable fact about the outside world here — that belongs to Knowledge, not Self.
- If EXISTING SELF ITEMS are shown below and one of them already captures this same idea (even worded differently), do NOT report it again as a new self_item — the point is durable facts, not a fresh restatement of something already on record every time it comes up.

DOMAIN_SIGNALS — a topic area the USER's own interests/work touch on, NOT a request to create anything permanent, and NOT just "what subject was this message about":
- label is a short topic name (e.g. "Design", "Branding", "行銷").
- origin is "USER_NAMED" when the user named the area themselves, "INFERRED" when you infer it from the topic.
- reason is one short phrase for why this turn touches that area.
- A one-off debugging/syntax/error question is TRANSIENT, not a domain signal — the fact that a message happens to contain Python or mentions "KeyError" does NOT make "Python Programming" or "Error Handling" a domain signal. Only report a domain signal when the turn reflects the user's own ongoing interest, work or project, not the incidental subject matter of a quick fix-it question.
- If EXISTING DOMAINS are shown below and one of them already names the same area (even a close synonym — e.g. "人機互動設計" and "人機協作設計" are the same area), reuse that EXACT existing label verbatim instead of inventing a new, near-duplicate one. Only use a new label when the area is genuinely not covered by any existing one.

WHAT IS NOT WORTH REPORTING (applies to BOTH lists — self_items AND domain_signals):
Greetings. Debugging noise. Runtime status. One-off syntax questions (e.g. "why does this throw KeyError"). A fact about the external world (that is Knowledge's job, not this). Returning both lists empty is the NORMAL result for most turns, including most debugging turns.

Maximums: __BOUNDS__. Do not include any reasoning outside the JSON."""


def routing_system_prompt() -> str:
    bounds = f"{MAX_SELF_ITEMS} self_items, {MAX_DOMAIN_SIGNALS} domain_signals"
    return ROUTING_SYSTEM_PROMPT.replace("__BOUNDS__", bounds)


#: WORLD-001E. How many already-active Self titles / Domain labels the
#: extractor is shown so it can reuse rather than duplicate — the exact same
#: "existing_context" discipline sai.runtime.growth_service already uses for
#: Knowledge Concepts (see GrowthService.existing_context/MAX_EXISTING_SHOWN),
#: applied here because sustained real use showed the same failure mode:
#: near-duplicate Self items and Domain candidates from re-phrasing the same
#: idea across turns, with no cross-turn dedup otherwise possible without
#: embeddings (which this ticket's non-goals forbid).
MAX_EXISTING_SELF_SHOWN = 20
MAX_EXISTING_DOMAINS_SHOWN = 20


def build_routing_prompt(
    user_text: str,
    assistant_text: str,
    *,
    existing_self_titles: Optional[list[str]] = None,
    existing_domain_labels: Optional[list[str]] = None,
) -> str:
    # Conversation turn first — if the budget is ever tight, the existing-
    # context hint is the part that may be trimmed, never the turn itself.
    parts = [f"USER: {user_text}\n\nSAI: {assistant_text}"]
    if existing_self_titles:
        shown = existing_self_titles[:MAX_EXISTING_SELF_SHOWN]
        parts.append("EXISTING SELF ITEMS (do not duplicate):\n" + "\n".join(f"- {t}" for t in shown))
    if existing_domain_labels:
        shown = existing_domain_labels[:MAX_EXISTING_DOMAINS_SHOWN]
        parts.append("EXISTING DOMAINS (reuse an exact label below if it already fits):\n" + "\n".join(f"- {l}" for l in shown))
    return "\n\n".join(parts)[:MAX_INPUT_CHARS]


def parse_routing_response(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    if not text.startswith("{"):
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            text = text[start : end + 1]
    try:
        data = json.loads(text)
    except Exception:  # noqa: BLE001 — a malformed routing response is a no-op, not a chat failure
        return {}
    return data if isinstance(data, dict) else {}


# --- input / outcome ---------------------------------------------------------


@dataclass
class WorldRouterInput:
    workspace_id: str
    thread_id: str
    run_id: str
    user_text: str
    assistant_text: str
    #: WORLD-ROUTE-PROVIDER-BIND-001: the provider that answered the turn. None keeps
    #: the normal extraction routing (direct callers); a chat turn always sets it.
    provider: Optional[str] = None


@dataclass
class WorldRouterOutcome:
    ok: bool = True
    ran: bool = False
    self_items_written: list[dict[str, Any]] = field(default_factory=list)
    domain_signals_written: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    no_change_reason: Optional[str] = None
    error: Optional[str] = None
    latency_ms: Optional[float] = None
    provider: Optional[str] = None
    model: Optional[str] = None

    @property
    def changed(self) -> bool:
        return bool(self.self_items_written or self.domain_signals_written)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "ran": self.ran,
            "changed": self.changed,
            "self_items_written": list(self.self_items_written),
            "domain_signals_written": list(self.domain_signals_written),
            "skipped": list(self.skipped),
            "no_change_reason": self.no_change_reason,
            "error": self.error,
            "latency_ms": self.latency_ms,
            "provider": self.provider,
            "model": self.model,
        }


class PersonalWorldRouter:
    """Owns nothing new for Self storage — reuses PersonalContextStore
    exactly as-is. Owns DomainSignalStore, which is genuinely new."""

    def __init__(
        self,
        *,
        workspace_id: str,
        personal_context: PersonalContextStore,
        domain_signals: Optional[DomainSignalStore] = None,
        domain_candidates: Any = None,
        router: Any = None,
        model: Optional[str] = None,
        enabled: bool = False,
        require_verbatim_user_statement: Optional[bool] = None,
    ) -> None:
        self.workspace_id = workspace_id
        self.personal_context = personal_context
        # TRACK-A B1: None reads the config flag (default OFF).
        self.require_verbatim_user_statement = (
            require_verbatim_user_statement_from_config()
            if require_verbatim_user_statement is None
            else bool(require_verbatim_user_statement)
        )
        self.domain_signals = domain_signals if domain_signals is not None else DomainSignalStore(persist=False)
        # WORLD-001E: read-only reference, used only to show the extractor
        # existing Domain labels for dedup — never written to from here.
        self.domain_candidates = domain_candidates
        self.router = router
        self.model = model
        self.enabled = enabled

    def route(self, routed_input: WorldRouterInput) -> WorldRouterOutcome:
        """Never raises — a failure here must not touch the chat response
        the person already received."""
        if not self.enabled:
            return WorldRouterOutcome(ran=False, no_change_reason="world routing is switched off")
        if looks_transient(routed_input.user_text):
            return WorldRouterOutcome(ran=False, no_change_reason="transient turn")
        if self.router is None:
            return WorldRouterOutcome(ran=False, no_change_reason="no model router available")
        try:
            existing_self_titles = [
                item.title for item in self.personal_context.list_active(workspace_id=routed_input.workspace_id)
            ]
            existing_domain_labels = (
                [c.label for c in self.domain_candidates.list_active(workspace_id=routed_input.workspace_id)]
                if self.domain_candidates is not None
                else []
            )
            started = time.perf_counter()
            request = ModelRequest(
                prompt=build_routing_prompt(
                    routed_input.user_text,
                    routed_input.assistant_text,
                    existing_self_titles=existing_self_titles,
                    existing_domain_labels=existing_domain_labels,
                ),
                system=routing_system_prompt(),
                capability=Capability.KNOWLEDGE_EXTRACTION.value,
                temperature=ROUTING_TEMPERATURE,
                max_tokens=ROUTING_MAX_OUTPUT_TOKENS,
            )
            response = self._generate(request, routed_input.provider)
            latency_ms = (time.perf_counter() - started) * 1000
            data = parse_routing_response(getattr(response, "text", "") or "")
        except Exception as exc:  # noqa: BLE001 — the caller's chat flow must survive
            return WorldRouterOutcome(ok=False, ran=False, error=f"{type(exc).__name__}: {exc}")

        outcome = WorldRouterOutcome(
            ran=True,
            latency_ms=latency_ms,
            provider=getattr(response, "provider", None),
            model=getattr(response, "model", None),
        )
        self._apply_self_items(data.get("self_items"), routed_input, outcome)
        self._apply_domain_signals(data.get("domain_signals"), routed_input, outcome)
        if not outcome.changed:
            outcome.no_change_reason = "no self/domain signal in this turn"
        return outcome

    def _generate(self, request: ModelRequest, provider: Optional[str]) -> Any:
        if not provider:
            return self.router.generate_request(
                request, task_type="personal_world_routing", model=self.model
            )
        # WORLD-ROUTE-PROVIDER-BIND-001: only the answering provider's chain; never
        # another provider or mock. A timeout ends the walk (ADR-087).
        from sai.models.provider_chain import CHAIN_USED_UP, provider_chain, used_up, walk

        models = provider_chain(self.router, provider, request.capability)
        response, attempts, _stop = walk(self.router, request, provider=provider, models=models,
                                         task_type="personal_world_routing")
        if getattr(response, "status", "ok") != "ok" or getattr(response, "error", None):
            reason = CHAIN_USED_UP if used_up(response, attempts) else getattr(response, "error_code", None) or "no_model"
            raise RuntimeError(f"{reason} at {provider}: {getattr(response, 'error', '') or ''}".strip())
        return response

    # -- application ----------------------------------------------------

    def _apply_self_items(
        self, items: Any, routed_input: WorldRouterInput, outcome: WorldRouterOutcome
    ) -> None:
        for item in list(items or [])[:MAX_SELF_ITEMS]:
            if not isinstance(item, dict):
                continue
            category = str(item.get("category") or "").upper()
            title = str(item.get("title") or "").strip()
            content = str(item.get("content") or "").strip()
            declared_origin = str(item.get("origin") or "").upper()
            if category not in _VALID_CATEGORIES or not content:
                outcome.skipped.append({"kind": "self_item", "reason": "missing category/content"})
                continue

            is_inference = declared_origin != "USER_STATEMENT"
            sensitive = looks_sensitive(f"{title} {content}")  # judged on the model's own title too
            # Owner decision 2 (SELF governance): anything a model extracted
            # enters CANDIDATE; only PersonalContextStore.confirm() (an explicit
            # human action) moves it to CONFIRMED. Origin still says whose words.
            lifecycle: str = CANDIDATE_STATUS
            quote_span: Optional[str] = None
            if self.require_verbatim_user_statement:
                # TRACK-A B1 (flagged): the model's USER_STATEMENT label is a
                # claim; words the person did not say are Sai's inference.
                quote_span = _quote_span(routed_input.user_text, content)
                if title and normalize(title) not in normalize(routed_input.user_text):
                    title = ""  # a model-authored title is not the person's words: derive it from the content
                if not is_inference and quote_span is None:
                    is_inference = True
                    outcome.skipped.append({"kind": "self_item", "reason": "user_statement_not_verbatim"})
                if is_inference:
                    quote_span = None
                elif sensitive:
                    # The person said it, in their words — still never auto-confirmed.
                    outcome.skipped.append({"kind": "self_item", "reason": "sensitive_user_statement_needs_confirmation"})
            if is_inference and sensitive:
                # Privacy guard: an inferred sensitive attribute is dropped
                # silently, not recorded even as a low-confidence candidate.
                outcome.skipped.append({"kind": "self_item", "reason": "inferred sensitive attribute refused"})
                continue

            origin = (
                PersonalContextOrigin.DECLARED.value
                if not is_inference
                else PersonalContextOrigin.INFERRED.value
            )
            provenance = (
                PersonalContextProvenance.EXPLICIT_USER_STATEMENT.value
                if not is_inference
                else PersonalContextProvenance.FUTURE_INFERENCE_PROPOSAL.value
            )
            written = self.personal_context.create_or_reinforce(
                category=category,
                title=title or content[:80],
                content=content,
                origin=origin,
                provenance=provenance,
                workspace_id=routed_input.workspace_id,
                source_run_ids=[routed_input.run_id] if routed_input.run_id else None,
                metadata={"source_thread_id": routed_input.thread_id,
                          **({"quote_span": quote_span} if quote_span else {})},
                lifecycle=lifecycle,
            )
            outcome.self_items_written.append(
                {"id": written.id, "category": written.category, "origin": written.origin, "lifecycle": written.lifecycle}
            )

    def _apply_domain_signals(
        self, signals: Any, routed_input: WorldRouterInput, outcome: WorldRouterOutcome
    ) -> None:
        for signal in list(signals or [])[:MAX_DOMAIN_SIGNALS]:
            if not isinstance(signal, dict):
                continue
            label = str(signal.get("label") or "").strip()
            if not label:
                outcome.skipped.append({"kind": "domain_signal", "reason": "missing label"})
                continue
            declared_origin = str(signal.get("origin") or "").upper()
            origin = SIGNAL_USER_NAMED if declared_origin == "USER_NAMED" else SIGNAL_INFERRED
            written = self.domain_signals.record(
                workspace_id=routed_input.workspace_id,
                label=label,
                origin=origin,
                reason=str(signal.get("reason") or "").strip(),
                run_id=routed_input.run_id,
            )
            outcome.domain_signals_written.append(
                {"id": written.id, "label": written.label, "origin": written.origin, "observed_count": written.observed_count}
            )


__all__ = [
    "PersonalWorldRouter",
    "WorldRouterInput",
    "WorldRouterOutcome",
    "looks_transient",
    "looks_sensitive",
    "routing_system_prompt",
    "build_routing_prompt",
    "parse_routing_response",
    "world_enabled_from_config",
]

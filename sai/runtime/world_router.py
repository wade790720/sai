"""Personal World Router: WORLD-001A.

Lives in sai.runtime, not sai.cognition: it imports runtime stores, and
sai.cognition must never import sai.runtime (LIVING-003).

Most turns are transient and carry no Self item or domain signal (WORLD-001A
Section D), so `looks_transient` skips the model call for them. A turn that is
both knowledge-worthy and self-relevant costs two model calls in v0.1
(WORLD-001A report, Section H).
"""

from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sai.models.schema import Capability, ModelRequest, ProviderErrorCode
from sai.paths import CONFIG_READ_ERRORS, load_sai_config
from sai.runtime.domain_signal import INFERRED as SIGNAL_INFERRED
from sai.runtime.domain_signal import USER_NAMED as SIGNAL_USER_NAMED
from sai.runtime.domain_signal import DomainSignalStore
from sai.runtime.fence import FENCE_RULE, fence, new_nonce
from sai.runtime.personal_context import (
    BODY_LIMIT_RULE,
    MARKED_BY_SAI,
    PersonalContextCategory,
    PersonalContextItem,
    PersonalContextOrigin,
    PersonalContextProvenance,
    PersonalContextStore,
    overlap_scorer,
)
from sai.runtime.self_admission import ADMITTED_STATUS, may_admit, statement_was_rejected, was_called_sensitive
from sai.vocabulary import CANDIDATE_STATUS

_log = logging.getLogger(__name__)


def normalize(text: str) -> str:
    """Copy of sai.cognition.grounding.normalize: world routing must never import
    the Knowledge pipeline (test_world_001a)."""
    folded = unicodedata.normalize("NFKC", text or "").casefold()
    return "".join(ch for ch in folded if unicodedata.category(ch)[0] not in ("Z", "P", "S", "C"))


#: TRACK-A B1: a verbatim match must be substantial, a one-character or
#: common-word "match" launders a model-authored item into the person's words.
MIN_QUOTE_CHARS = 8


def _quote_span(user_text: str, content: str) -> str | None:
    needle = normalize(content)
    if len(needle) < MIN_QUOTE_CHARS:
        return None
    raw = str(user_text or "")
    hay: list[str] = []
    index: list[int] = []
    for i, ch in enumerate(raw):
        for sub in unicodedata.normalize("NFKC", ch).casefold():
            if unicodedata.category(sub)[0] not in ("Z", "P", "S", "C"):
                hay.append(sub)
                index.append(i)
    k = "".join(hay).find(needle)
    if k < 0:
        return None
    return raw[index[k]: index[k + len(needle) - 1] + 1]


def world_enabled_from_config() -> bool:
    """`world.enabled` in config/sai.yaml, default off: it adds a model call
    to every non-transient turn."""
    try:
        config = load_sai_config() or {}
    except CONFIG_READ_ERRORS as exc:
        _log.warning("config/sai.yaml unreadable, world.enabled stays off (%s)", type(exc).__name__)
        return False
    section = config.get("world")
    if not isinstance(section, dict):
        return False
    return bool(section.get("enabled", False))


def require_verbatim_user_statement_from_config() -> bool:
    try:
        section = (load_sai_config() or {}).get("world")
    except CONFIG_READ_ERRORS as exc:
        _log.warning("config/sai.yaml unreadable, world.require_verbatim_user_statement stays off (%s)",
                     type(exc).__name__)
        return False
    return isinstance(section, dict) and bool(section.get("require_verbatim_user_statement", False))

ROUTING_TEMPERATURE = 0.0
ROUTING_MAX_OUTPUT_TOKENS = 2048
MAX_INPUT_CHARS = 4000
MAX_SELF_ITEMS = 4
MAX_DOMAIN_SIGNALS = 3

_VALID_CATEGORIES = {c.value for c in PersonalContextCategory}

# The second check on a sensitive personal attribute. The first is the `sensitive` flag of the model that read the
# sentence: no list can know every such subject. Only words that are sensitive on their own belong here.
_SENSITIVE_KEYWORDS = (
    "疾病",
    "診斷",
    "病史",
    "憂鬱症",
    "焦慮症",
    "精神病",
    "癌症",
    "糖尿病",
    "高血壓",
    "化療",
    "懷孕",
    "墮胎",
    "戒毒",
    "戒酒",
    "精神科",
    "身心科",
    "愛滋",
    "hiv",
    "disease",
    "diagnosis",
    "medical condition",
    "mental illness",
    "depression",
    "cancer",
    "信仰",
    "宗教",
    "基督徒",
    "基督教",
    "耶穌",
    "天主教",
    "佛教",
    "學佛",
    "念佛",
    "唸佛",
    "拜佛",
    "伊斯蘭",
    "穆斯林",
    "猶太",
    "印度教",
    "東正教",
    "摩門",
    "一貫道",
    "皈依",
    "無神論",
    "禱告",
    "做禮拜",
    "清真寺",
    "religion",
    "religious belief",
    "church",
    "mosque",
    "政黨",
    "黨員",
    "政治立場",
    "政治傾向",
    "political party",
    "political ideology",
    "性取向",
    "性傾向",
    "同性戀",
    "雙性戀",
    "跨性別",
    "sexual orientation",
    "sex life",
    "種族",
    "族裔",
    "ethnicity",
    # Not the bare word: "race detector" and "race condition" are not about a person.
    "my race",
    "racial",
    "前科",
    "犯罪紀錄",
    "criminal record",
    "criminal history",
)

#: Words that are sensitive only in this position: 我信X教 is a faith, 我寫信教新人 and 我相信主廚 are not.
_SENSITIVE_SHAPES = re.compile(
    r"(?<![相自輕寄寫回簡微通電短到])信(?![任用守心箱件號念賴義封])\w{0,6}[教佛神主道祖公帝陀](?!\w)"
    r"|相信(?:神|主|上帝|天主|真主|佛祖?)(?!\w)|拜(?:媽祖|觀音|關公|土地公|濟公|王爺)"
    r"|道教(?!\w)|道教[徒廟]|回教(?!\w)|回教徒|教徒(?![弟手])|(?<!接)受洗|[去上]教堂|教會(?![了我你他她全]|同[事學])"
    r"|(?:喜歡|愛)(?:的是)?(?:同性|[男女][生人孩])(?!\w)"
)
#: The Simplified characters of the words above, so each word is listed once.
_TO_TRADITIONAL = str.maketrans(
    "诊断忧郁虑爱稣兰犹东门贯会党倾种录纪礼无论压疗怀双恋别妈观关爷员欢庙",
    "診斷憂鬱慮愛穌蘭猶東門貫會黨傾種錄紀禮無論壓療懷雙戀別媽觀關爺員歡廟",
)


def _sensitive_pattern() -> re.Pattern[str]:
    # An English keyword counts as a whole word, with a plural ending allowed: "hiv" is inside
    # "archive". Chinese has no word breaks, so those keywords match anywhere.
    latin = sorted((re.escape(k) for k in _SENSITIVE_KEYWORDS if k.isascii()), key=len, reverse=True)
    other = [re.escape(k) for k in _SENSITIVE_KEYWORDS if not k.isascii()]
    return re.compile(rf"(?<![a-z])(?:{'|'.join(latin)})(?:e?s)?(?![a-z])|{'|'.join(other)}")


_SENSITIVE_RE = _sensitive_pattern()


def looks_sensitive(text: str) -> bool:
    lowered = "".join(
        ch for ch in unicodedata.normalize("NFKC", text or "").lower() if unicodedata.category(ch) != "Cf"
    ).translate(_TO_TRADITIONAL)
    lowered = re.sub(r"(?<=[\u3400-\u9fff])[^\S\n]+(?=[\u3400-\u9fff])", "", lowered)
    return _SENSITIVE_RE.search(lowered) is not None or _SENSITIVE_SHAPES.search(lowered) is not None


_ACK_ONLY = {
    "hi", "hello", "hey", "ok", "okay", "thanks", "thank you", "yo",
    "嗨", "哈囉", "你好", "謝謝", "感謝", "好", "好的", "ok的", "測試", "test", "ping",
}
_STRIP_PUNCT_RE = re.compile(r"[!?.,~。！？，、\s]+")
_DEBUG_MARKERS = ("traceback", "error:", "錯誤", "exception", "stack trace")
_SELF_REF_RE = re.compile(r"我|(?<![A-Za-z])(?:i|my|me)(?![A-Za-z])", re.IGNORECASE)


def looks_transient(user_text: str) -> bool:
    """Biased to not skip: a false negative costs one bounded model call, a
    false positive drops real Self or domain content."""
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


ROUTING_SYSTEM_PROMPT = (
    """You read one conversation turn and report two SEPARATE, OPTIONAL things about it — never a chat answer, never prose outside the JSON.

Return ONLY a JSON object:
{
  "self_items": [{"category": "", "title": "", "content": "", "origin": "", "sensitive": false, "body_limit": false}],
  "domain_signals": [{"label": "", "reason": "", "origin": ""}]
}

SELF_ITEMS — durable facts ABOUT THE USER THEMSELVES (not external knowledge, not a fact about the world):
- category is one of: PROFILE, PREFERENCE, VALUE, GOAL, PROJECT, CONSTRAINT, LANGUAGE, INTEREST.
- origin is "USER_STATEMENT" only when the user directly said this about themselves; "ASSISTANT_INFERENCE" when you are inferring it from context rather than a direct statement.
- content of a USER_STATEMENT is one whole sentence of the USER message, copied exactly: every character, in the language it was typed in, from its first word to its end mark, with nothing added, removed, translated or reworded, and never 使用者… or "The user…" in place of 我 or "I". One item holds one sentence, never several and never the whole message; two sentences are two items. content of an ASSISTANT_INFERENCE is one short sentence in your own words.
- sensitive is required on every self_item, a JSON boolean. It is true when the item says or lets a reader guess something about the user's own health/medical matters, religion, political ideology, sexual orientation, race/ethnicity or criminal history, also through a habit, a goal, a treatment, a place or a relationship. An interest in such a subject as work, study or entertainment is false. When you are not sure, it is true.
- body_limit is required on every self_item: """
    + BODY_LIMIT_RULE
    + """
- Never invent a sensitive personal attribute as ASSISTANT_INFERENCE. Only record such a thing when the user stated it directly, with origin USER_STATEMENT.
- A request to Sai or a wish of the moment is not a durable fact: an errand, a purchase, a message, a file or an edit that is over once it is done. Do not report it, even when it starts with 我想, 我希望 or "I want". A lasting goal or an ongoing project is durable.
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

Maximums: __BOUNDS__. Do not include any reasoning outside the JSON.

__FENCE_RULE__"""
)


def routing_system_prompt() -> str:
    bounds = f"{MAX_SELF_ITEMS} self_items, {MAX_DOMAIN_SIGNALS} domain_signals"
    return ROUTING_SYSTEM_PROMPT.replace("__BOUNDS__", bounds).replace("__FENCE_RULE__", FENCE_RULE)


#: WORLD-001E: the extractor sees existing Self titles and Domain labels so it
#: reuses them instead of writing near-duplicates. The ticket rules out embeddings.
MAX_EXISTING_SELF_SHOWN = 20
MAX_EXISTING_DOMAINS_SHOWN = 20


def build_routing_prompt(
    user_text: str,
    assistant_text: str,
    *,
    existing_self_titles: list[str] | None = None,
    existing_domain_labels: list[str] | None = None,
) -> str:
    # The turn takes the budget first, cut before fencing so both fences close. Hints get only whole lines:
    # the model is told to reuse a label verbatim, so a label cut mid-word would come back as a new domain.
    nonces = new_nonce(), new_nonce()

    def turn(said: str, answer: str) -> str:
        return f"USER:\n{fence('USER', said, nonces[0])}\n\nSAI:\n{fence('SAI', answer, nonces[1])}"

    room = MAX_INPUT_CHARS - len(turn("", ""))
    said = user_text[:room]
    prompt = turn(said, assistant_text[: room - len(said)])
    hints = (
        ("SELF", "EXISTING SELF ITEMS (do not duplicate):", (existing_self_titles or [])[:MAX_EXISTING_SELF_SHOWN]),
        (
            "DOMAINS",
            "EXISTING DOMAINS (reuse an exact label below if it already fits):",
            (existing_domain_labels or [])[:MAX_EXISTING_DOMAINS_SHOWN],
        ),
    )
    for label, header, items in hints:
        nonce = new_nonce()
        left = MAX_INPUT_CHARS - len(prompt) - len(f"\n\n{header}\n{fence(label, '', nonce)}")
        body = ""
        for item in items:
            line = f"{body}\n- {item}" if body else f"- {item}"
            if len(line) > left:
                break
            body = line
        if body:
            prompt += f"\n\n{header}\n{fence(label, body, nonce)}"
    return prompt


def parse_routing_response(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.+?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    if not text.startswith("{"):
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            text = text[start : end + 1]
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


@dataclass
class WorldRouterInput:
    workspace_id: str
    thread_id: str
    run_id: str
    user_text: str
    assistant_text: str
    #: WORLD-ROUTE-PROVIDER-BIND-001: the provider that answered the turn. None keeps
    #: the normal extraction routing (direct callers); a chat turn always sets it.
    provider: str | None = None


@dataclass
class WorldRouterOutcome:
    ok: bool = True
    ran: bool = False
    self_items_written: list[dict[str, Any]] = field(default_factory=list)
    domain_signals_written: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    no_change_reason: str | None = None
    error: str | None = None
    latency_ms: float | None = None
    provider: str | None = None
    model: str | None = None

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
    def __init__(
        self,
        *,
        workspace_id: str,
        personal_context: PersonalContextStore,
        domain_signals: DomainSignalStore | None = None,
        domain_candidates: Any = None,
        router: Any = None,
        model: str | None = None,
        enabled: bool = False,
        require_verbatim_user_statement: bool | None = None,
    ) -> None:
        self.workspace_id = workspace_id
        self.personal_context = personal_context
        self.require_verbatim_user_statement = (
            require_verbatim_user_statement_from_config()
            if require_verbatim_user_statement is None
            else bool(require_verbatim_user_statement)
        )
        self.domain_signals = domain_signals if domain_signals is not None else DomainSignalStore(persist=False)
        self.domain_candidates = domain_candidates
        self.router = router
        self.model = model
        self.enabled = enabled
        #: The notes of Personal files that no model reads (PersonalOnly.kept_notes). Set by SaiCore.
        self.kept_notes: Callable[[], set[str]] = set
        #: The regions whose name no model reads (region_names.kept_regions). Set by SaiCore.
        self.kept_regions: Callable[[], set[str]] = set

    def route(self, routed_input: WorldRouterInput) -> WorldRouterOutcome:
        if not self.enabled:
            return WorldRouterOutcome(ran=False, no_change_reason="world routing is switched off")
        if looks_transient(routed_input.user_text):
            return WorldRouterOutcome(ran=False, no_change_reason="transient turn")
        if self.router is None:
            return WorldRouterOutcome(ran=False, no_change_reason="no model router available")
        try:
            # The prompt has room for a few, so the ones that share words with the turn go first, then the newest.
            shared = overlap_scorer(routed_input.user_text)
            kept = self.kept_notes()
            known = self.personal_context.list_active(workspace_id=routed_input.workspace_id)
            known = [item for item in known if item.id not in kept]
            known.sort(key=lambda i: shared(f"{i.title} {i.content}"), reverse=True)
            existing_self_titles = [item.title for item in known]
            existing_domain_labels = []
            if self.domain_candidates is not None:
                unnamed = self.kept_regions()
                regions = self.domain_candidates.list_active(workspace_id=routed_input.workspace_id)
                # The name the person gave a region: its label can come from a Personal file.
                names = (c.display_name or c.label for c in regions if c.id not in unnamed)
                existing_domain_labels = sorted(names, key=shared, reverse=True)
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
            # An empty reply is no signal, and what is left of it is reasoning, not something the person said.
            empty = getattr(response, "error_code", None) == ProviderErrorCode.EMPTY_ANSWER.value
            data = {} if empty else parse_routing_response(getattr(response, "text", "") or "")
        except Exception as exc:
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

    def _generate(self, request: ModelRequest, provider: str | None) -> Any:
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
        failed = getattr(response, "status", "ok") != "ok" or getattr(response, "error", None)
        if failed and getattr(response, "error_code", None) != ProviderErrorCode.EMPTY_ANSWER.value:
            reason = CHAIN_USED_UP if used_up(response, attempts) else getattr(response, "error_code", None) or "no_model"
            raise RuntimeError(f"{reason} at {provider}: {getattr(response, 'error', '') or ''}".strip())
        return response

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
            flag = item.get("sensitive")
            called_sensitive = str(flag).lower() == "true"
            sensitive = looks_sensitive(f"{title}\n{content}") or called_sensitive
            if not isinstance(flag, bool):
                outcome.skipped.append({"kind": "self_item", "reason": "sensitive_flag_missing"})
            # A model-extracted item starts CANDIDATE. ADMITTED is only for a
            # whole first-person sentence that meets ADR-134 point 9. confirm()
            # is still the only path to CONFIRMED.
            lifecycle: str = CANDIDATE_STATUS
            quote_span: str | None = None
            if self.require_verbatim_user_statement:
                # TRACK-A B1 (flagged): the model's USER_STATEMENT label is a
                # claim; words the person did not say are Sai's inference.
                quote_span = _quote_span(routed_input.user_text, content)
                if title and normalize(title) not in normalize(routed_input.user_text):
                    title = ""
                if not is_inference and quote_span is None:
                    is_inference = True
                    outcome.skipped.append({"kind": "self_item", "reason": "user_statement_not_verbatim"})
                if is_inference:
                    quote_span = None
                elif sensitive:
                    outcome.skipped.append({"kind": "self_item", "reason": "sensitive_user_statement_needs_confirmation"})
            if is_inference and sensitive:
                outcome.skipped.append({"kind": "self_item", "reason": "inferred sensitive attribute refused"})
                continue

            origin = PersonalContextOrigin.DECLARED.value if not is_inference else PersonalContextOrigin.INFERRED.value
            provenance = (
                PersonalContextProvenance.EXPLICIT_USER_STATEMENT.value
                if not is_inference
                else PersonalContextProvenance.FUTURE_INFERENCE_PROPOSAL.value
            )
            rejected_before = statement_was_rejected(
                self.personal_context, workspace_id=routed_input.workspace_id, content=content
            )
            if rejected_before:
                outcome.skipped.append({"kind": "self_item", "reason": "statement_rejected_before"})
                continue
            if may_admit(
                category=category,
                user_text=routed_input.user_text,
                content=content,
                declared=not is_inference,
                sensitive=sensitive
                or flag is not False
                or was_called_sensitive(self.personal_context, workspace_id=routed_input.workspace_id, content=content),
                rejected_before=False,
            ):
                lifecycle = ADMITTED_STATUS
                if quote_span is None:
                    quote_span = content
            title = title or content[:80]
            runs = [routed_input.run_id] if routed_input.run_id else None
            metadata = {
                "source_thread_id": routed_input.thread_id,
                **({"quote_span": quote_span} if quote_span else {}),
            }
            # Title match is not the same statement. Admit only a row whose
            # folded content is the person's sentence; a reused title writes
            # a new ADMITTED row and leaves the other row as it was.
            if lifecycle == ADMITTED_STATUS:
                written = self._write_admitted(
                    category=category,
                    title=title,
                    content=content,
                    origin=origin,
                    provenance=provenance,
                    workspace_id=routed_input.workspace_id,
                    source_run_ids=runs,
                    metadata=metadata,
                )
            else:
                written = self.personal_context.create_or_reinforce(
                    category=category,
                    title=title,
                    content=content,
                    origin=origin,
                    provenance=provenance,
                    workspace_id=routed_input.workspace_id,
                    source_run_ids=runs,
                    metadata=metadata,
                    lifecycle=lifecycle,
                )
            if called_sensitive:
                self.personal_context.note_sensitive(written.id, content)
            # No boolean, as for a limit of another person, is no mark: the words decide.
            limit = item.get("body_limit")
            # A repeat can join an older item with the same title and other words, which this answer is not about.
            if isinstance(limit, bool) and normalize(written.content) == normalize(content):
                self.personal_context.mark_body_limit(written.id, limit, by=MARKED_BY_SAI)
            outcome.self_items_written.append(
                {
                    "id": written.id,
                    "category": written.category,
                    "origin": written.origin,
                    "lifecycle": written.lifecycle,
                }
            )

    def _write_admitted(
        self,
        *,
        category: str,
        title: str,
        content: str,
        origin: str,
        provenance: str,
        workspace_id: str,
        source_run_ids: list[str] | None,
        metadata: dict[str, Any],
    ) -> PersonalContextItem:
        needle = normalize(content)
        written: PersonalContextItem | None = None
        if needle:
            for item in self.personal_context.list_all(workspace_id=workspace_id):
                if item.status == "active" and item.category == category and normalize(item.content) == needle:
                    written = self.personal_context.reinforce(item.id, source_run_ids=source_run_ids) or item
                    break
        if written is None:
            return self.personal_context.create(
                category=category,
                title=title,
                content=content,
                origin=origin,
                provenance=provenance,
                workspace_id=workspace_id,
                source_run_ids=source_run_ids,
                metadata=metadata,
                lifecycle=ADMITTED_STATUS,
            )
        if written.lifecycle == CANDIDATE_STATUS and normalize(written.content) == needle:
            upgraded = self.personal_context.admit(written.id)
            if upgraded is not None:
                return upgraded
        return written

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
    "build_routing_prompt",
    "looks_sensitive",
    "looks_transient",
    "parse_routing_response",
    "routing_system_prompt",
    "world_enabled_from_config",
]

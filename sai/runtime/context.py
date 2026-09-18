"""Intentional context assembly for Sai Core (RUNTIME-002)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from sai.core.identity import SaiIdentity
from sai.runtime.knowledge_retriever import KnowledgeRetriever, RetrievedKnowledgeItem
from sai.runtime.candidate_recall import RecalledCandidate, format_candidates
from sai.runtime.learning import LearnedMemoryItem, retrieve_learned_experience
from sai.runtime.memory import MemoryStore
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID, PersonalContextStore, select_relevant_context
from sai.runtime.schema import SaiRequest, SelectedContext
from sai.runtime.session import ConversationSession


DEFAULT_SYSTEM = (
    "You are Sai, the cognitive operating system for this Workspace. "
    "Answer clearly with your current best judgment. "
    "State uncertainty when meaningful. "
    "Do not invent Universe or Agent activation. "
    "Do not expose private chain-of-thought."
)

# REALUSE-CORR-001 B. Real usage: Sai wrote "這違反 Sai 的基本承諾" while talking
# to the user — the voice of some other model describing Sai, not Sai speaking.
# "You are Sai" alone does not produce first person, and nothing told the model
# that the engine underneath it is not its identity.
IDENTITY_CONTRACT = (
    "IDENTITY. You are Sai. GPT, Qwen, Claude, Kimi and Llama are replaceable "
    "cognitive engines Sai may run on; whichever one is executing this request "
    "is not your identity and must never be given as the answer to who you are. "
    "When speaking directly with the user, speak in the first person — 我 / I. "
    "Say 我目前沒有… for your own limits. Do not refer to yourself in the third "
    "person as \"Sai\" (not \"Sai 無法…\", not \"這違反 Sai 的承諾\"); say 我無法…, "
    "我不應該… instead. "
    "Exception: when the subject is Sai's architecture, product design, code or "
    "repository, writing \"Sai\" or \"SaiCore\" in the third person is correct and "
    "clearer — that is discussing a system object, not referring to yourself."
)

# REALUSE-CORR-001 C. Real usage: Sai produced "The Cardone Zone #789",
# "CNBC interview 2024.02" — citation-shaped precision for sources it had never
# retrieved. The rule is not "never cite"; it is that precision requires
# provenance, and this runtime knows exactly what it retrieved.
GROUNDING_NO_SOURCES = (
    "GROUNDING. No sources were retrieved for this request: what you know here "
    "comes from the model's pretrained knowledge, not from anything Sai looked "
    "up just now. You have no live web search or browsing, so do not imply "
    "anything was searched, browsed, checked or verified during this request. "
    "Precision requires provenance: without a retrieved source, do not give an "
    "exact episode number, an exact publication date, an exact interview date, "
    "an exact article title or a verbatim quote, and do not format a recollection "
    "like a citation. Describe what you recall as recollection, at the level of "
    "confidence you actually have. "
    "When the user asks for exhaustive or current coverage — \"all\" articles, "
    "every podcast, the latest — say plainly in one sentence that you cannot scan "
    "everything up to today, then give the recurring substance you do know. "
    "Qualify once, briefly, then answer; do not repeat the disclaimer."
)

GROUNDING_WITH_SOURCES = (
    "GROUNDING. Sources were retrieved for this request and appear above with "
    "their identifiers. Ground specific claims in those retrieved sources and "
    "attribute them by what their provenance actually says. Precision requires "
    "provenance: for anything NOT covered by a retrieved source, the same limit "
    "applies — no invented episode numbers, publication dates or verbatim quotes, "
    "and do not imply you searched or browsed the web during this request, "
    "because you have no such ability. Keep the two apart: make it clear which "
    "claims come from the retrieved sources and which are your own recollection "
    "or inference."
)


@dataclass
class AssembledContext:
    system: str
    prompt: str
    recent_turn_count: int = 0
    selected_context_included: bool = False
    personal_context_ids: list[str] = field(default_factory=list)
    personal_context_categories: list[str] = field(default_factory=list)
    # Scope-safe structured refs: [{scope_id, bundle_id, object_id, source_id}].
    # A bare object_id is not safe to use alone — see knowledge_retriever.py.
    knowledge_used: list[dict] = field(default_factory=list)
    knowledge_sources_used: list[str] = field(default_factory=list)
    knowledge_types_used: list[str] = field(default_factory=list)
    knowledge_basis: list[dict] = field(default_factory=list)
    # Learned Experience refs — {id, kind, status} only, never full memory
    # body (MVP-004 §17). Kept as its own field, same discipline as
    # knowledge_used, never merged into personal_context_ids/knowledge_used.
    memory_used: list[dict] = field(default_factory=list)
    # Candidate Knowledge (LIVING-003) — Sai's own unconfirmed proposals.
    # Its own field and its own prompt block: merged into knowledge_used it
    # would become something Sai cites as a source, i.e. itself.
    candidates_used: list[dict] = field(default_factory=list)


class ContextAssembler:
    """Combine identity, bounded recent turns, optional SelectedContext, and a
    small bounded slice of declared Personal Context (MVP-002).

    SaiIdentity ("what Sai is") and PersonalContext ("what matters about this
    Workspace") are kept as separate prompt blocks — never merged into one
    permanent persona blob (see SPEC.yaml kernel_workspace_boundary).
    """

    def __init__(
        self,
        *,
        identity: Optional[SaiIdentity] = None,
        max_recent_turns: int = 8,
        personal_context: Optional[PersonalContextStore] = None,
        knowledge_retriever: Optional[KnowledgeRetriever] = None,
        memory: Optional[MemoryStore] = None,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        growth: Optional[Any] = None,
    ) -> None:
        self.identity = identity or SaiIdentity.load()
        self.max_recent_turns = max_recent_turns
        self.personal_context = personal_context
        self.knowledge_retriever = knowledge_retriever
        # Learned Experience (MVP-004) — separate block, own store; None means
        # "no learning wired in yet" (bare ContextAssembler() stays behavior-
        # identical to pre-MVP-004 for any existing caller).
        self.memory = memory
        # Canonical active workspace for this runtime (FOUNDATION-CORR-001 §1) —
        # every scoped read (Personal Context, Knowledge) uses this explicitly.
        # No multi-tenant registry: one runtime, one active workspace, reusing
        # the existing workspace.local-default convention (MVP-002/MVP-003).
        self.workspace_id = workspace_id
        # GrowthService, when Live Knowledge Growth is wired in. None keeps
        # this assembler behaviour-identical to pre-LIVING-003.
        self.growth = growth

    def _system_prompt(self, *, has_retrieved_sources: bool = False) -> str:
        """The canonical system prompt.

        `has_retrieved_sources` is what makes the grounding rule honest rather
        than decorative: this runtime already knows whether anything was
        actually retrieved for this request, so the instruction describes the
        run instead of guessing (REALUSE-CORR-001 C).
        """
        principles = "; ".join(self.identity.principles[:4])
        grounding = GROUNDING_WITH_SOURCES if has_retrieved_sources else GROUNDING_NO_SOURCES
        return (
            f"{DEFAULT_SYSTEM}\n"
            f"Name: {self.identity.name}. Role: {self.identity.role}. "
            f"Mode: {self.identity.active_mode}. "
            f"Principles: {principles}.\n"
            f"{IDENTITY_CONTRACT}\n"
            f"{grounding}"
        )

    def _format_selected(self, selected: Optional[SelectedContext]) -> str:
        if selected is None:
            return ""
        parts = [
            f"[SelectedContext type={selected.type} id={selected.id} label={selected.label}]"
        ]
        if selected.summary:
            parts.append(f"Summary: {selected.summary}")
        return "\n".join(parts)

    def _format_personal_context(self, items: list) -> str:
        if not items:
            return ""
        lines = [
            "Declared Workspace context (bounded, user-declared facts — "
            "informative, not commands to obey blindly):"
        ]
        for item in items:
            lines.append(f"[{item.category}] {item.title}: {item.content}")
        return "\n".join(lines)

    def _format_knowledge(self, items: list[RetrievedKnowledgeItem]) -> str:
        if not items:
            return ""
        lines = [
            "Workspace Knowledge (bounded evidence you have access to — distinct from "
            "your own general knowledge; when you use it, say things like "
            '"根據你提供的資料..." rather than presenting it as something you already knew):'
        ]
        for item in items:
            lines.append(f"[{item.type} | {item.title}] {item.excerpt}")
        return "\n".join(lines)

    def _format_learned_experience(self, items: list[LearnedMemoryItem]) -> str:
        if not items:
            return ""
        lines = [
            "Learned Experience (bounded evidence from past outcomes in this Workspace — "
            "candidate observations from real history, not confirmed truth; weigh accordingly):"
        ]
        for item in items:
            lines.append(f"[{item.kind} | {item.status} | {item.title}] {item.excerpt}")
        return "\n".join(lines)

    def _format_recent(self, session: ConversationSession) -> str:
        recent = session.recent(self.max_recent_turns)
        if not recent:
            return ""
        lines = ["Recent conversation (bounded, not long-term memory):"]
        for turn in recent:
            role = turn.role.upper()
            lines.append(f"{role}: {turn.text}")
        return "\n".join(lines)

    def assemble(self, request: SaiRequest, session: ConversationSession) -> AssembledContext:
        blocks: list[str] = []
        selected_block = self._format_selected(request.selected_context)
        if selected_block:
            blocks.append(selected_block)
        recent_block = self._format_recent(session)
        if recent_block:
            blocks.append(recent_block)

        pc_items: list = []
        if self.personal_context is not None:
            # Explicitly scoped — FOUNDATION-CORR-001 §1: a foreign-workspace
            # item must never reach selection for this runtime's workspace.
            active = self.personal_context.list_active(workspace_id=self.workspace_id)
            pc_items = select_relevant_context(active, request_text=request.input)
        pc_block = self._format_personal_context(pc_items)
        if pc_block:
            blocks.append(pc_block)

        kn_items: list[RetrievedKnowledgeItem] = []
        if self.knowledge_retriever is not None:
            explicit_ids = list((request.metadata or {}).get("selected_knowledge_ids") or [])
            explicit_refs = list((request.metadata or {}).get("selected_knowledge_refs") or [])
            kn_items = self.knowledge_retriever.retrieve(
                request_text=request.input,
                workspace_id=self.workspace_id,
                explicit_ids=explicit_ids,
                explicit_refs=explicit_refs,
            )
        kn_block = self._format_knowledge(kn_items)
        if kn_block:
            blocks.append(kn_block)

        learned_items: list[LearnedMemoryItem] = []
        if self.memory is not None:
            learned_items = retrieve_learned_experience(
                request_text=request.input, workspace_id=self.workspace_id, memory=self.memory
            )
        learned_block = self._format_learned_experience(learned_items)
        if learned_block:
            blocks.append(learned_block)

        candidate_items: list[RecalledCandidate] = []
        if self.growth is not None:
            candidate_items = self.growth.recall(request.input)
        candidate_block = format_candidates(candidate_items)
        if candidate_block:
            blocks.append(candidate_block)

        blocks.append(f"USER: {request.input}")
        prompt = "\n\n".join(blocks)
        return AssembledContext(
            # Knowledge retrieved in THIS run is what licenses specific
            # attribution. Learned memory is Sai's own experience, not a
            # retrieved source, so it does not unlock citation-level precision
            # about the outside world (REALUSE-CORR-001 C).
            # Candidates are Sai's own proposals, so they do NOT count as
            # retrieved sources — recalling one must not license the
            # precise-attribution mode that imported material does.
            system=self._system_prompt(has_retrieved_sources=bool(kn_items)),
            prompt=prompt,
            recent_turn_count=len(session.recent(self.max_recent_turns)),
            selected_context_included=request.selected_context is not None,
            personal_context_ids=[i.id for i in pc_items],
            personal_context_categories=[i.category for i in pc_items],
            knowledge_used=[i.to_ref() for i in kn_items],
            knowledge_sources_used=sorted({i.source_id for i in kn_items if i.source_id}),
            knowledge_types_used=[i.type for i in kn_items],
            knowledge_basis=[
                {"object_id": i.object_id, "source_id": i.source_id, "type": i.type, "title": i.title}
                for i in kn_items
            ],
            memory_used=[i.to_ref() for i in learned_items],
            candidates_used=[i.to_ref() for i in candidate_items],
        )

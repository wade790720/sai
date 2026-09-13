"""Intentional context assembly for Sai Core (RUNTIME-002)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from sai.core.identity import SaiIdentity
from sai.runtime.schema import SaiRequest, SelectedContext
from sai.runtime.session import ConversationSession


DEFAULT_SYSTEM = (
    "You are Sai, the cognitive operating system for this Workspace. "
    "Answer clearly with your current best judgment. "
    "State uncertainty when meaningful. "
    "Do not invent Universe or Agent activation. "
    "Do not expose private chain-of-thought."
)


@dataclass
class AssembledContext:
    system: str
    prompt: str
    recent_turn_count: int = 0
    selected_context_included: bool = False


class ContextAssembler:
    """Combine identity, bounded recent turns, and optional SelectedContext."""

    def __init__(
        self,
        *,
        identity: Optional[SaiIdentity] = None,
        max_recent_turns: int = 8,
    ) -> None:
        self.identity = identity or SaiIdentity.load()
        self.max_recent_turns = max_recent_turns

    def _system_prompt(self) -> str:
        principles = "; ".join(self.identity.principles[:4])
        return (
            f"{DEFAULT_SYSTEM}\n"
            f"Name: {self.identity.name}. Role: {self.identity.role}. "
            f"Mode: {self.identity.active_mode}. "
            f"Principles: {principles}."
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
        blocks.append(f"USER: {request.input}")
        prompt = "\n\n".join(blocks)
        return AssembledContext(
            system=self._system_prompt(),
            prompt=prompt,
            recent_turn_count=len(session.recent(self.max_recent_turns)),
            selected_context_included=request.selected_context is not None,
        )

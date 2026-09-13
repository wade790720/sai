"""Bounded in-memory conversation session (not long-term Memory)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from sai.runtime.schema import SessionTurn


@dataclass
class ConversationSession:
    """Prototype conversational continuity — in-memory only."""

    max_turns: int = 12  # user+assistant pairs roughly; stores individual turns
    turns: list[SessionTurn] = field(default_factory=list)
    session_id: str = "local"

    def append(self, role: str, text: str, *, run_id: Optional[str] = None) -> None:
        self.turns.append(SessionTurn(role=role, text=text, run_id=run_id))
        # Keep a bounded window of recent turns
        if len(self.turns) > self.max_turns:
            self.turns = self.turns[-self.max_turns :]

    def recent(self, limit: Optional[int] = None) -> list[SessionTurn]:
        n = limit if limit is not None else self.max_turns
        return list(self.turns[-n:])

    def clear(self) -> None:
        self.turns.clear()

    def turn_count(self) -> int:
        return len(self.turns)

    def to_safe_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "turn_count": self.turn_count(),
            "max_turns": self.max_turns,
            "turns": [
                {"role": t.role, "text": t.text[:500], "at": t.at, "run_id": t.run_id}
                for t in self.turns
            ],
        }

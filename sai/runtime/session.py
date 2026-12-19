"""Bounded in-memory conversation session (not long-term Memory)."""

from __future__ import annotations

from dataclasses import dataclass, field

from sai.runtime.schema import SessionTurn


@dataclass
class ConversationSession:
    max_turns: int = 12
    turns: list[SessionTurn] = field(default_factory=list)
    session_id: str = "local"

    def append(self, role: str, text: str, *, run_id: str | None = None) -> None:
        self.turns.append(SessionTurn(role=role, text=text, run_id=run_id))
        if len(self.turns) > self.max_turns:
            self.turns = self.turns[-self.max_turns :]

    def recent(self, limit: int | None = None) -> list[SessionTurn]:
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

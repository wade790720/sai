"""Typed events for one chat turn, and the phase machine that may emit them.

A streamed turn moves one phase at a time. `retrieving` and `preparing` are the
only stages. Text leaves as chunks only while generating. The answer event is
the same object a non-streaming POST /v1/chat returns, and it is sent after the
complete answer has been through citations and the rest of that work. Stopping
refuses further chunks. The stored partial answer can still be sent, then end.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from enum import Enum
from typing import Any, Literal

from sai.runtime.outward_json import encode_json


class TurnPhase(Enum):
    OPEN = "open"
    RETRIEVING = "retrieving"
    PREPARING = "preparing"
    GENERATING = "generating"
    FINALIZING = "finalizing"
    ANSWERED = "answered"
    FAILED = "failed"
    ABORTED = "aborted"
    ENDED = "ended"


class StageName(Enum):
    RETRIEVING = "retrieving"
    PREPARING = "preparing"


@dataclass(frozen=True)
class StageEvent:
    kind: Literal["stage"]
    stage: StageName
    cite_ids: tuple[str, ...] | None = None


@dataclass(frozen=True)
class ChunkEvent:
    kind: Literal["chunk"]
    text: str


@dataclass(frozen=True)
class AnswerEvent:
    kind: Literal["answer"]
    body: dict[str, Any]


@dataclass(frozen=True)
class ErrorEvent:
    kind: Literal["error"]
    body: dict[str, Any]


@dataclass(frozen=True)
class EndEvent:
    kind: Literal["end"]


TurnEvent = StageEvent | ChunkEvent | AnswerEvent | ErrorEvent | EndEvent

# The jobs stream uses this same comment line when it has nothing to send.
PING = b": ping\n\n"

current_turn_stream: ContextVar[TurnStream | None] = ContextVar("sai_turn_stream", default=None)


class TurnStreamOrder(Exception):
    """The phase machine was asked for a move it does not allow."""


class TurnStream:
    def __init__(self, emit: Callable[[TurnEvent], None]) -> None:
        self._emit = emit
        self._lock = threading.Lock()
        self.phase = TurnPhase.OPEN
        self.chunk_count = 0
        self._abort = False

    @property
    def aborted(self) -> bool:
        return self._abort

    def stopping(self) -> bool:
        return self._abort

    def abort(self) -> None:
        """The client went away, or asked to stop. A finished answer is left alone."""
        with self._lock:
            if self.phase in (TurnPhase.FINALIZING, TurnPhase.ANSWERED, TurnPhase.FAILED, TurnPhase.ENDED):
                return
            self._abort = True
            self.phase = TurnPhase.ABORTED

    def stage(self, stage: StageName, cite_ids: list[str] | tuple[str, ...] | None = None) -> None:
        with self._lock:
            if self._abort:
                return
            expect = {StageName.RETRIEVING: TurnPhase.OPEN, StageName.PREPARING: TurnPhase.RETRIEVING}[stage]
            if self.phase != expect:
                raise TurnStreamOrder(f"{self.phase.value} cannot enter {stage.value}")
            self.phase = TurnPhase.RETRIEVING if stage is StageName.RETRIEVING else TurnPhase.PREPARING
        ids = tuple(cite_ids) if cite_ids is not None else None
        self._emit(StageEvent("stage", stage, ids))

    def chunk(self, text: str) -> None:
        if not text:
            return
        with self._lock:
            if self._abort:
                return
            if self.phase not in (TurnPhase.PREPARING, TurnPhase.GENERATING):
                raise TurnStreamOrder(f"{self.phase.value} cannot take a chunk")
            self.phase = TurnPhase.GENERATING
            self.chunk_count += 1
        self._emit(ChunkEvent("chunk", text))

    def seal(self) -> None:
        """Model text is done. Later work must not emit chunks."""
        with self._lock:
            if self._abort or self.phase in (
                TurnPhase.FINALIZING,
                TurnPhase.ANSWERED,
                TurnPhase.ENDED,
                TurnPhase.FAILED,
            ):
                return
            if self.phase not in (TurnPhase.OPEN, TurnPhase.RETRIEVING, TurnPhase.PREPARING, TurnPhase.GENERATING):
                raise TurnStreamOrder(f"{self.phase.value} cannot seal")
            self.phase = TurnPhase.FINALIZING

    def answer(self, body: dict[str, Any]) -> None:
        with self._lock:
            if self.phase in (TurnPhase.FAILED, TurnPhase.ANSWERED, TurnPhase.ENDED):
                raise TurnStreamOrder(self.phase.value)
            if self.phase in (TurnPhase.OPEN, TurnPhase.RETRIEVING, TurnPhase.PREPARING, TurnPhase.GENERATING):
                self.phase = TurnPhase.FINALIZING
            if self.phase not in (TurnPhase.FINALIZING, TurnPhase.ABORTED):
                raise TurnStreamOrder(self.phase.value)
            self.phase = TurnPhase.ANSWERED
        self._emit(AnswerEvent("answer", body))

    def fail(self, body: dict[str, Any]) -> None:
        with self._lock:
            if self.phase in (TurnPhase.ANSWERED, TurnPhase.FAILED, TurnPhase.ENDED):
                raise TurnStreamOrder(self.phase.value)
            self.phase = TurnPhase.FAILED
        self._emit(ErrorEvent("error", body))

    def end(self) -> None:
        with self._lock:
            if self.phase not in (TurnPhase.ANSWERED, TurnPhase.FAILED):
                raise TurnStreamOrder(f"{self.phase.value} cannot end")
            self.phase = TurnPhase.ENDED
        self._emit(EndEvent("end"))


def encode_event(event: TurnEvent) -> bytes:
    if isinstance(event, StageEvent):
        body: dict[str, Any] = {"stage": event.stage.value}
        if event.cite_ids is not None:
            body["cite_ids"] = list(event.cite_ids)
        name, data = "stage", body
    elif isinstance(event, ChunkEvent):
        name, data = "chunk", {"text": event.text}
    elif isinstance(event, (AnswerEvent, ErrorEvent)):
        # The same bytes the JSON transport sends for this body, path filter included.
        return f"event: {event.kind}\ndata: ".encode() + encode_json(event.body) + b"\n\n"
    else:
        name, data = "end", {}
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {name}\ndata: {payload}\n\n".encode()

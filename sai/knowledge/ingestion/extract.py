"""Future extraction seam for K-003B — no model calls in K-003A."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from sai.knowledge.ingestion.models import IngestionRun, SourceSegment


@runtime_checkable
class ExtractionProvider(Protocol):
    """Provider-neutral extraction interface.

    Implementations should plan to use Sai Model Router / provider adapters.
    K-003A does not call this protocol.
    """

    def extract_from_segments(
        self,
        run: IngestionRun,
        segments: list[SourceSegment],
    ) -> dict:
        """Return structured extraction payload (schema TBD in K-003B)."""
        ...

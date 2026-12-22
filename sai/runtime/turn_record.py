"""The answer fields a turn keeps: what the response carries, the saved message stores and a replay gives back.

One table for all three, so a field added here survives a reload and a retried send.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sai.runtime.hybrid_retriever import retrieval_notice
from sai.runtime.schema import SaiResponse

#: Kept on every saved answer, with the type its empty value takes.
_ALWAYS: dict[str, type] = {
    "truncated": bool,
    "citations": list,
    "candidates_used": list,
    # The read receipts of links and attachments, shown again after a reload.
    "read_sources": list,
    "attachment_reads": list,
}

#: Kept only when set. `research` is the summary, with no page text; `error_code` lets a reload
#: explain a failed turn.
_WHEN_SET = (
    "about_you_used",
    "portrait_used",
    "retrieval",
    "source_mix",
    "follow_ups",
    "relate",
    "discovery",
    "model_switches",
    "research",
    "error_code",
    "stopped",
)


def kept_when_set(values: Mapping[str, Any]) -> dict[str, Any]:
    """The listed fields of `values` that hold something. `retrieval` leaves as the notice a person
    is shown, whether it arrives as the full trace or already as that notice."""
    shown = {**values, "retrieval": retrieval_notice(values.get("retrieval"))}
    return {name: shown[name] for name in _WHEN_SET if shown.get(name)}


def answer_fields(metadata: Mapping[str, Any]) -> dict[str, Any]:
    return {
        **{name: kind(metadata.get(name) or kind()) for name, kind in _ALWAYS.items()},
        **kept_when_set(metadata),
    }


def saved_metadata(
    response: SaiResponse, *, key: Mapping[str, Any] | None, post_turn: str, keep_job_inputs: bool
) -> dict[str, Any]:
    """The metadata of the stored assistant message. `key` names the logical turn, and the job
    inputs are what a later retry needs to enqueue a missing job with the same inputs (never served)."""
    saved: dict[str, Any] = {"status": response.status, **answer_fields(response.metadata)}
    if key:
        saved["client_turn_id"] = key["client_turn_id"]
        saved["turn_id"] = key["turn_id"]
    saved["post_turn"] = post_turn
    if keep_job_inputs:
        saved["post_turn_basis"] = list(response.metadata.get("knowledge_basis") or [])
        saved["post_turn_provider"] = response.provider
    return saved


def replayed_response(assistant: Any) -> SaiResponse:
    """The stored answer as a response, with no model call."""
    saved = assistant.metadata
    return SaiResponse(
        run_id=assistant.run_id or "",
        text=assistant.content,
        status=str(saved.get("status") or "ok"),
        metadata=answer_fields(saved),
        degraded=saved.get("status") in ("degraded", "error"),
    )

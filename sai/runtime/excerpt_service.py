"""Highlights: their view, filing, create, update and suggest.

SaiCore forwards to this service (SAI-274). It reads core state through `self.core` at call
time, so a test that swaps a core attribute or `core.handle` still takes effect.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sai.runtime import excerpts as excerpts_mod
from sai.runtime.events import RuntimeEventType
from sai.runtime.excerpts import ExcerptError

if TYPE_CHECKING:
    from sai.runtime.core import SaiCore


class ExcerptService:
    def __init__(self, core: SaiCore) -> None:
        self.core = core

    def excerpt_view(self, exc: Any, labels: dict[str, str] | None = None) -> dict[str, Any]:
        """The stored row plus read-time-only fields: the filed concept's label
        and each linked highlight's short quote."""
        labels = self.core.growth.known_concepts() if labels is None else labels
        data: dict[str, Any] = exc.to_dict()
        data["filing"] = {**data["filing"], "label": labels.get(str(data["filing"].get("concept_ref")))}
        for link in data["links"]:
            other = self.core.excerpts.get_active(link["excerpt_id"], self.core.workspace_id)
            link["quote"] = other.quote[:120] if other is not None else None
        return data

    def _excerpt_filing(self, concept_ref: Any, origin: Any = "USER") -> dict[str, Any]:
        if concept_ref is None:
            return excerpts_mod.filing_for(None)
        if not isinstance(concept_ref, str) or concept_ref not in self.core.growth.known_concepts():
            raise ExcerptError("unknown_concept")
        if origin not in excerpts_mod.FILING_ORIGINS:
            raise ExcerptError("invalid_filing_origin")
        return excerpts_mod.filing_for(concept_ref, origin)

    def create_excerpt(self, data: dict[str, Any], *, via_capture: bool = False) -> Any:
        """quote_origin, quote_hash, workspace and confirmation are derived
        here, never taken from the client. The Sai UI anchors chat messages;
        the paired extension anchors video and web captures (ADR-067)."""
        quote = excerpts_mod.clean_quote(data.get("quote"))
        note = excerpts_mod.clean_note(data.get("note"))
        intent = excerpts_mod.clean_intent(data.get("intent"))
        anchor = excerpts_mod.clean_anchor(data.get("anchor"), quote, ("video", "web") if via_capture else ("chat",))
        origin: str | None
        if anchor["kind"] != "chat":
            origin = excerpts_mod.ANCHOR_ORIGIN[anchor["kind"]]
        else:
            if self.core._visible_thread(anchor["thread_id"]) is None:
                raise ExcerptError("thread_not_found", 404)
            message = next(
                (
                    m
                    for m in self.core.conversations.list_messages(
                        anchor["thread_id"], workspace_id=self.core.workspace_id
                    )
                    if m.id == anchor["message_id"]
                ),
                None,
            )
            if message is None:
                raise ExcerptError("message_not_found", 404)
            origin = excerpts_mod.QUOTE_ORIGIN_BY_ROLE.get(str(message.role).upper())
            if origin is None:
                raise ExcerptError("message_role_not_supported")
            if not excerpts_mod.quote_in_message(quote, message.content):
                raise ExcerptError("quote_not_in_message")
        link_ids: list[Any]
        if via_capture:
            filing, link_ids, basis = excerpts_mod.filing_for(None), [], "CAPTURE_TOKEN"
        else:
            link_ids = data.get("link_ids") or []
            if not isinstance(link_ids, list) or not all(isinstance(i, str) for i in link_ids):
                raise ExcerptError("invalid_link_ids")
            filing = self._excerpt_filing(data.get("filing_ref"), data.get("filing_origin") or "USER")
            basis = "ALLOWED_ORIGIN_LOCAL_SEAM"
        excerpt = self.core.excerpts.create(
            workspace_id=self.core.workspace_id,
            quote=quote,
            note=note,
            intent=intent,
            anchor=anchor,
            quote_origin=origin,
            filing=filing,
            link_ids=link_ids[:20],
            actor_basis=basis,
        )
        self.core.note_event(excerpt.id, RuntimeEventType.HIGHLIGHT_SAVED)
        return excerpt

    def update_excerpt(self, excerpt_id: str, data: dict[str, Any]) -> Any:
        changes: dict[str, Any] = {k: data[k] for k in ("note", "intent", "remove_link") if k in data}
        if "filing_ref" in data:
            changes["filing"] = self._excerpt_filing(data["filing_ref"])
        return self.core.excerpts.update(
            excerpt_id, workspace_id=self.core.workspace_id, expected_revision=data.get("expected_revision"), **changes
        )

    def suggest_excerpt(self, data: dict[str, Any]) -> dict[str, Any]:
        """Deterministic token overlap; writes nothing."""
        text = f"{excerpts_mod.clean_quote(data.get('quote'))} {excerpts_mod.clean_note(data.get('note'))}"
        best = None
        for cid, label in self.core.growth.known_concepts().items():
            score = excerpts_mod.overlap(text, label)
            if score >= excerpts_mod.MIN_SHARED_TOKENS and (best is None or score > best[0]):
                best = (score, cid, label)
        links = []
        for exc in self.core.excerpts.list(workspace_id=self.core.workspace_id, limit=10_000):
            score = excerpts_mod.overlap(text, f"{exc.quote} {exc.note}")
            if score >= excerpts_mod.MIN_SHARED_TOKENS:
                links.append((score, exc))
        links.sort(key=lambda t: t[0], reverse=True)
        return {
            "filing": {"concept_ref": best[1], "label": best[2]} if best else None,
            "links": [
                {"excerpt_id": e.id, "quote": e.quote[:120]} for _, e in links[: excerpts_mod.MAX_SUGGESTED_LINKS]
            ],
        }

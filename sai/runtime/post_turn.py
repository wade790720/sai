"""Growth and Personal World passes that run after a turn.

SaiCore forwards to this service (SAI-274). It reads core state through `self.core` at call
time, so a test that swaps a core attribute or `core.handle` still takes effect.
"""

from __future__ import annotations

import contextvars
import logging
from typing import TYPE_CHECKING, Any

from sai.cognition.growth_engine import GrowthOutcome
from sai.models.call_log import bind_call_scope
from sai.runtime.turn_finalize import DEV_FALLBACK_PROVIDERS
from sai.runtime.world_router import WorldRouterInput, WorldRouterOutcome

if TYPE_CHECKING:
    from sai.runtime.core import SaiCore


class PostTurn:
    def __init__(self, core: SaiCore) -> None:
        self.core = core

    def _turn_growth(self, *, provider: str | None, **turn: Any) -> GrowthOutcome:
        """GROWTH-PROVIDER-BIND-001: growth uses only the provider that answered. An unknown
        provider, or a mock answer with prefer_mock off, skips growth and calls no provider."""
        reason = self._unbound_turn(provider)
        if reason:
            return GrowthOutcome(ran=False, no_change_reason=reason)
        with self.core.attachments.hold_snapshots(turn.get("knowledge_basis") or []):
            return self.core.growth.from_conversation(provider=provider, **turn)

    def _turn_world(self, routed_input: WorldRouterInput) -> WorldRouterOutcome:
        """WORLD-ROUTE-PROVIDER-BIND-001: world routing runs after the answer, so it binds
        to the provider that answered, with the same skips as `_turn_growth`."""
        reason = self._unbound_turn(routed_input.provider)
        if reason:
            return WorldRouterOutcome(ran=False, no_change_reason=reason)
        return self.core.world.route(routed_input)

    def _unbound_turn(self, provider: str | None) -> str | None:
        if not provider:
            return "provider_unknown"
        if provider in DEV_FALLBACK_PROVIDERS and not self.core.prefer_mock:
            return "skipped_mock_answer"
        return None

    def run_post_turn_cognition(
        self,
        *,
        thread_id: str,
        run_id: str,
        user_text: str,
        assistant_text: str,
        knowledge_basis: list[dict[str, Any]] | None = None,
        provider: str | None = None,
    ) -> dict[str, Any]:
        """Post-turn cognition for one run, with its model calls logged under that run."""

        def scoped() -> dict[str, Any]:
            bind_call_scope(run_id=run_id, stage="post_turn")
            return self._run_post_turn_cognition(
                thread_id=thread_id,
                run_id=run_id,
                user_text=user_text,
                assistant_text=assistant_text,
                knowledge_basis=knowledge_basis,
                provider=provider,
            )

        return contextvars.copy_context().run(scoped)

    def _run_post_turn_cognition(
        self,
        *,
        thread_id: str,
        run_id: str,
        user_text: str,
        assistant_text: str,
        knowledge_basis: list[dict[str, Any]] | None = None,
        provider: str | None = None,
    ) -> dict[str, Any]:
        """Growth runs first: DomainFormationService.evaluate_turn pairs this turn's new domain
        signals with this turn's new Knowledge. WORLD-001E.2: chat() and CognitionWorker
        both call this. Each phase contains its own failures (LIVING-003, WORLD-001A)."""
        result: dict[str, Any] = {}

        # LIVING-003: the answer is already persisted, so a growth failure must never cost the reply.
        outcome = self._turn_growth(
            thread_id=thread_id,
            run_id=run_id,
            user_text=user_text,
            assistant_text=assistant_text,
            knowledge_basis=knowledge_basis or [],
            provider=provider,
        )
        result["growth"] = outcome.to_dict()
        receipt = outcome.receipt()
        if receipt is not None:
            result["growth_receipt"] = receipt
        if outcome.created:
            self.core.note_job("grow", True, run_id, {"view": "city"})

        # WORLD-001A: a routing failure must never cost the reply either.
        world_outcome = self._turn_world(
            WorldRouterInput(
                workspace_id=self.core.workspace_id,
                thread_id=thread_id,
                run_id=run_id,
                user_text=user_text,
                assistant_text=assistant_text,
                provider=provider,
            )
        )
        result["world"] = world_outcome.to_dict()

        # WORLD-001B/C: only this turn's new signals and Knowledge, never a history rescan.
        formation_result = self.core.domain_formation.evaluate_turn(
            world_outcome, run_id=run_id, knowledge_created=outcome.created
        )
        result["domain_formation"] = formation_result.to_dict()
        try:  # ADR-074: shadow only; this method never raises
            self.core.domain_formation.shadow_place(outcome.created, formation_result, run_id=run_id)
        except Exception as exc:
            logging.getLogger("sai.runtime.core").warning("shadow placement failed (%s)", type(exc).__name__)

        return result

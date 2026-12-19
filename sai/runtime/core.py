"""Sai Core interaction runtime: owns semantics; ModelRouter owns providers."""

from __future__ import annotations

import contextvars
import logging
import os
from typing import TYPE_CHECKING, Any, Callable

from sai.attachments import AttachmentService
from sai.cognition.growth_engine import GrowthOutcome
from sai.knowledge.source_alias import SourceAliasStore
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.models.routing import ModelRouter
from sai.models.schema import ModelResponse
from sai.models.secrets import scrub_secrets
from sai.runtime import research as research_mod
from sai.runtime import search as search_mod
from sai.runtime.about_you import AboutYouRepository
from sai.runtime.capture import CaptureStore
from sai.runtime.cognition_job import CognitionJobStore
from sai.runtime.cognition_worker import CognitionWorker, Workers
from sai.runtime.context import ContextAssembler
from sai.runtime.conversation import ConversationStore
from sai.runtime.core_wiring import wire
from sai.runtime.daily import DailyStore
from sai.runtime.daily_service import DailyService
from sai.runtime.domain_candidate import DomainCandidateStore
from sai.runtime.domain_formation import DomainFormationService
from sai.runtime.domain_placement import DomainPlacementStore
from sai.runtime.events import EntityRef, RuntimeEventType
from sai.runtime.excerpt_service import ExcerptService
from sai.runtime.excerpts import ExcerptStore
from sai.runtime.growth_service import GrowthService
from sai.runtime.memory import MemoryStore
from sai.runtime.outcome import OutcomeRecord, OutcomeStore
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID, PersonalContextStore
from sai.runtime.post_turn import PostTurn
from sai.runtime.read_now import ReadNowService
from sai.runtime.research_service import ResearchService, research_summary
from sai.runtime.run_ledger import RunLedger
from sai.runtime.schema import RuntimeState, SaiRequest, SaiResponse, SaiRun, _utcnow
from sai.runtime.self_document import SelfNarrativeStore
from sai.runtime.self_portrait import PortraitService, PortraitStore
from sai.runtime.session import ConversationSession
from sai.runtime.stream import RuntimeEventPublisher
from sai.runtime.thread_service import ThreadService
from sai.runtime.turn_finalize import CLOUD_PROVIDERS, TurnFinalize
from sai.runtime.turn_reading import TurnReading
from sai.runtime.turn_service import TurnService
from sai.runtime.world_graph import PersonalWorldGraphService
from sai.runtime.world_reset import PersonalWorldResetService
from sai.runtime.world_router import PersonalWorldRouter, WorldRouterInput, WorldRouterOutcome

if TYPE_CHECKING:
    from sai.knowledge.auto_growth import AutoGrowth
    from sai.knowledge.ingestion.collection import CollectionService
    from sai.knowledge.library import Library
    from sai.knowledge.library_jobs import LibraryJobs
    from sai.knowledge.library_reorg import LibraryReorg

StateCallback = Callable[[RuntimeState, dict[str, Any]], None]


def _detect_git_commit() -> str | None:
    try:
        import subprocess

        from sai.paths import get_sai_root

        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(get_sai_root()),
            capture_output=True,
            text=True,
            timeout=1.5,
        )
        commit = result.stdout.strip()
        return commit or None
    except (OSError, subprocess.SubprocessError):
        return None


def _detect_spec_version() -> str | None:
    try:
        from sai.docs_source import load_spec
        from sai.paths import get_sai_root

        spec_path = get_sai_root() / "docs" / "source" / "SPEC.yaml"
        if not spec_path.exists():
            return None
        return load_spec(spec_path).get("system", {}).get("version")
    except Exception as exc:
        logging.getLogger(__name__).warning("spec version not read from docs/source/SPEC.yaml (%s)", type(exc).__name__)
        return None


class SaiCore:
    # core_wiring.wire assigns these; they are declared here so every caller sees their types.
    router: ModelRouter
    session: ConversationSession
    personal_context: PersonalContextStore
    knowledge: WorkspaceKnowledgeStore
    workspace_id: str
    memory: MemoryStore
    growth: GrowthService
    domain_candidates: DomainCandidateStore
    world: PersonalWorldRouter
    domain_placements: DomainPlacementStore
    domain_formation: DomainFormationService
    world_graph: PersonalWorldGraphService
    about_you: AboutYouRepository
    portrait: PortraitService
    world_reset: PersonalWorldResetService
    cognition_jobs: CognitionJobStore
    cognition_worker: CognitionWorker
    excerpts: ExcerptStore
    capture: CaptureStore
    daily: DailyStore
    narratives: SelfNarrativeStore
    source_aliases: SourceAliasStore
    assembler: ContextAssembler
    read_now: ReadNowService
    reflex: Any
    attachments: AttachmentService
    collections: CollectionService
    research: research_mod.ResearchService
    search_config: dict[str, Any]
    search_adapter: Any
    search_budget: search_mod.SearchBudget
    development_mode: bool
    prefer_mock: bool
    allow_fallback: bool
    _on_state_change: StateCallback | None
    events: RuntimeEventPublisher
    outcomes: OutcomeStore
    conversations: ConversationStore
    library: Library
    library_reorg: LibraryReorg
    library_jobs: LibraryJobs
    research_service: ResearchService
    auto_growth: AutoGrowth
    workers: Workers
    active_thread_id: str | None
    _sessions: dict[str, ConversationSession]
    state: RuntimeState
    last_run: SaiRun | None
    _pid: int
    _started_at: str
    _git_commit: str | None
    _spec_version: str | None
    _turn_service: TurnService
    _turn_finalize: TurnFinalize
    _turn_reading: TurnReading
    _thread_service: ThreadService
    _post_turn: PostTurn
    _run_ledger: RunLedger
    _daily_service: DailyService
    _excerpt_service: ExcerptService

    def __init__(
        self,
        *,
        router: ModelRouter | None = None,
        session: ConversationSession | None = None,
        assembler: ContextAssembler | None = None,
        development_mode: bool | None = None,
        prefer_mock: bool = False,
        on_state_change: StateCallback | None = None,
        allow_fallback: bool = True,
        events: RuntimeEventPublisher | None = None,
        persist_events: bool = False,
        memory: MemoryStore | None = None,
        persist_memory: bool = False,
        outcomes: OutcomeStore | None = None,
        persist_outcomes: bool = False,
        conversations: ConversationStore | None = None,
        persist_conversations: bool = False,
        personal_context: PersonalContextStore | None = None,
        persist_personal_context: bool = False,
        knowledge: WorkspaceKnowledgeStore | None = None,
        persist_knowledge: bool = False,
        growth: GrowthService | None = None,
        growth_enabled: bool | None = None,
        world: PersonalWorldRouter | None = None,
        world_enabled: bool | None = None,
        persist_world: bool = False,
        domain_candidates: DomainCandidateStore | None = None,
        domain_placements: DomainPlacementStore | None = None,
        domain_formation: DomainFormationService | None = None,
        cognition_jobs: CognitionJobStore | None = None,
        persist_cognition_jobs: bool = False,
        read_now: ReadNowService | None = None,
        persist_read_now: bool = False,
        reflex: Any | None = None,
        persist_reflex: bool = False,
        attachments: AttachmentService | None = None,
        persist_attachments: bool = False,
        research_store: "research_mod.ResearchStore" | None = None,
        persist_research: bool = False,
        search_adapter: Any | None = None,
        search_config: dict[str, Any] | None = None,
        search_budget: "search_mod.SearchBudget" | None = None,
        excerpts: ExcerptStore | None = None,
        persist_excerpts: bool = False,
        capture: CaptureStore | None = None,
        persist_capture: bool = False,
        daily: DailyStore | None = None,
        persist_daily: bool = False,
        narratives: SelfNarrativeStore | None = None,
        persist_narratives: bool = False,
        about_you: AboutYouRepository | None = None,
        persist_about_you: bool = False,
        portrait: PortraitStore | None = None,
        persist_portrait: bool = False,
        answer_then_relate: bool | None = None,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
    ) -> None:
        options = dict(locals())
        del options["self"]
        self._turn_service = TurnService(self)
        self._turn_finalize = TurnFinalize(self)
        self._turn_reading = TurnReading(self)
        self._thread_service = ThreadService(self)
        self._post_turn = PostTurn(self)
        self._run_ledger = RunLedger(self)
        self._daily_service = DailyService(self)
        self._excerpt_service = ExcerptService(self)
        wire(self, **options)
        # FOUNDATION-CORR-001 §19: tells a reviewer which process answered when several run.
        self._pid = os.getpid()
        self._started_at = _utcnow()
        self._git_commit = _detect_git_commit()
        self._spec_version = _detect_spec_version()

    def _emit_state(self, state: RuntimeState, **metadata: Any) -> None:
        self._run_ledger._emit_state(state, **metadata)

    def _emit_event(
        self,
        run: SaiRun,
        event_type: RuntimeEventType,
        *,
        status: str | None = None,
        entity_ref: EntityRef | None = None,
        **safe_metadata: Any,
    ) -> None:
        self._run_ledger._emit_event(run, event_type, status=status, entity_ref=entity_ref, **safe_metadata)

    def note_event(self, about_id: str, event_type: RuntimeEventType, **safe_metadata: Any) -> None:
        self._run_ledger.note_event(about_id, event_type, **safe_metadata)

    def note_job(self, kind: str, ok: bool, about_id: str, open_at: dict[str, Any]) -> None:
        self._run_ledger.note_job(kind, ok, about_id, open_at)

    def job_events(self, limit: int = 20) -> list[dict[str, Any]]:
        return self._run_ledger.job_events(limit)

    def watch_jobs(self, listener: Any) -> Any:
        return self._run_ledger.watch_jobs(listener)

    def handle(self, request: SaiRequest) -> SaiResponse:
        # A copied context, so the run's model-call scope (call log) ends with the turn.
        return contextvars.copy_context().run(self._turn_service._handle_turn, request)

    def search_status(self) -> dict:
        return self.research_service.search_status()

    def standing_receipt(self) -> dict | None:
        return self.research_service.standing_receipt()

    def set_standing_consent(self, grant: Any) -> tuple[str | None, dict]:
        return self.research_service.set_standing_consent(grant)

    def research_cancel(self, *, client_turn_id: str | None = None, research_run_id: str | None = None) -> dict | None:
        return self.research_service.research_cancel(client_turn_id=client_turn_id,
                                                     research_run_id=research_run_id)

    def research_claim_preview(self, research_run_id: str, claim_index: int, wording: str | None = None) -> dict | None:
        return self.research_service.research_claim_preview(research_run_id, claim_index, wording)

    def research_claim_propose(self, research_run_id: str, claim_index: int, wording: str | None = None) -> dict | None:
        return self.research_service.research_claim_propose(research_run_id, claim_index, wording)

    def _retrieval_budget(self, request: SaiRequest) -> dict[str, Any]:
        return self._turn_service._retrieval_budget(request)

    def _read_now(self, run: SaiRun, request: SaiRequest) -> list:
        return self._turn_reading._read_now(run, request)

    def _read_attachments(self, run: SaiRun, request: SaiRequest) -> list:
        return self._turn_reading._read_attachments(run, request)

    def _finalize(
        self,
        request: SaiRequest,
        run: SaiRun,
        model_resp: ModelResponse,
        started: float,
        owning_session: ConversationSession | None = None,
        relate: dict[str, Any] | None = None,
    ) -> SaiResponse:
        return self._turn_finalize._finalize(request, run, model_resp, started, owning_session, relate)

    def safe_status(self) -> dict[str, Any]:
        """Never waits on a provider probe: `available` is the router's last probe
        result (None until the first one finishes), refreshed in the background.
        """
        providers = {}
        for name, p in self.router.providers.items():
            try:
                configured = p.configured() if hasattr(p, "configured") else False
                enabled = p.enabled() if hasattr(p, "enabled") else True
                available = self.router.cached_available(name) if configured and enabled else False
            except Exception:
                configured, available, enabled = False, False, False
            entry = {
                "enabled": enabled,
                "configured": configured,
                "available": available,
                "model": getattr(p, "model", None),
            }
            if name in CLOUD_PROVIDERS and configured and available is False:
                entry["note"] = "configured_but_may_be_unavailable"
            providers[name] = entry

        derived = self._derive_core_status(self.last_run.run_id if self.last_run else None)
        core_status = derived.get("sai_core") or "READY"
        state = derived.get("state") or self.state.value
        if self.last_run and self.last_run.development_fallback:
            core_status = "DEGRADED"
        if not derived.get("from_events"):
            core_status = (
                "DEGRADED"
                if self.development_mode or self.state == RuntimeState.DEGRADED
                else "READY"
            )
            if self.last_run and self.last_run.development_fallback:
                core_status = "DEGRADED"
            state = self.state.value

        return scrub_secrets(
            {
                "sai_core": core_status,
                "state": state,
                "development_mode": self.development_mode,
                "prefer_mock": self.prefer_mock,
                "conversation_turns": self.session.turn_count(),
                "providers": providers,
                "last_run": self.last_run.to_safe_dict() if self.last_run else None,
                "derived_from_events": bool(derived.get("from_events")),
                "last_event_type": derived.get("last_event_type"),
                **self._workspace_store_status(),
                "runtime_identity": {
                    "pid": self._pid,
                    "started_at": self._started_at,
                    "git_commit": self._git_commit,
                    "spec_version": self._spec_version,
                    "workspace_id": self.workspace_id,
                },
            }
        )

    def _workspace_store_status(self) -> dict[str, Any]:
        return self._run_ledger._workspace_store_status()

    def get_events_for_run(self, run_id: str) -> list[dict[str, Any]]:
        return self._run_ledger.get_events_for_run(run_id)

    def recent_events(self, limit: int = 100) -> list[dict[str, Any]]:
        return self._run_ledger.recent_events(limit)

    def run_summary(self, run_id: str | None = None) -> dict[str, Any]:
        return self._run_ledger.run_summary(run_id)

    def record_outcome(
        self,
        run_id: str,
        *,
        outcome_type: str,
        feedback: str = "",
        result: str | None = None,
        rating: float | None = None,
        user_confirmed: bool = False,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self._run_ledger.record_outcome(
            run_id,
            outcome_type=outcome_type,
            feedback=feedback,
            result=result,
            rating=rating,
            user_confirmed=user_confirmed,
            metadata=metadata,
        )

    def get_outcome(self, run_id: str) -> dict[str, Any] | None:
        return self._run_ledger.get_outcome(run_id)

    def run_workspace_id(self, run_id: str) -> str | None:
        return self._run_ledger.run_workspace_id(run_id)

    def _owns(self, owner: str | None) -> bool:
        return self._run_ledger._owns(owner)

    def key_resolver(self) -> Any:
        return self._run_ledger.key_resolver()

    def staging_run_visible(self, run_id: str) -> bool:
        return self._run_ledger.staging_run_visible(run_id)

    def _derive_core_status(self, run_id: str | None) -> dict[str, Any]:
        return self._run_ledger._derive_core_status(run_id)

    def _visible_thread(self, thread_id: str):
        return self._thread_service._visible_thread(thread_id)

    def chat(
        self,
        request: SaiRequest,
        *,
        thread_id: str | None = None,
        async_cognition: bool = False,
        client_turn_id: str | None = None,
        attachment_records: list[Any] | None = None,
    ) -> tuple[SaiResponse, dict[str, Any]]:
        return self._thread_service.chat(
            request,
            thread_id=thread_id,
            async_cognition=async_cognition,
            client_turn_id=client_turn_id,
            attachment_records=attachment_records,
        )

    def turn_status(self, client_turn_id: str, thread_id: str | None = None) -> dict[str, Any] | None:
        return self._thread_service.turn_status(client_turn_id, thread_id)

    def _referenced_snapshots(self) -> set[tuple[str, str]]:
        return self._turn_reading._referenced_snapshots()

    def _turn_growth(self, *, provider: str | None, **turn: Any) -> GrowthOutcome:
        return self._post_turn._turn_growth(provider=provider, **turn)

    def _turn_world(self, routed_input: WorldRouterInput) -> WorldRouterOutcome:
        return self._post_turn._turn_world(routed_input)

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
        return self._post_turn.run_post_turn_cognition(
            thread_id=thread_id,
            run_id=run_id,
            user_text=user_text,
            assistant_text=assistant_text,
            knowledge_basis=knowledge_basis,
            provider=provider,
        )

    def list_threads(
        self, *, status: str | None = None, limit: int = 50, include_empty: bool = False
    ) -> list[dict[str, Any]]:
        return self._thread_service.list_threads(status=status, limit=limit, include_empty=include_empty)

    def get_thread(self, thread_id: str, *, include_messages: bool = True) -> dict[str, Any] | None:
        return self._thread_service.get_thread(thread_id, include_messages=include_messages)

    def list_thread_messages(self, thread_id: str, *, limit: int | None = None) -> list[dict[str, Any]] | None:
        return self._thread_service.list_thread_messages(thread_id, limit=limit)

    def open_thread(self, thread_id: str) -> dict[str, Any] | None:
        return self._thread_service.open_thread(thread_id)

    def update_thread(self, thread_id: str, *, title: str | None = None, status: str | None = None) -> dict[str, Any]:
        return self._thread_service.update_thread(thread_id, title=title, status=status)

    def delete_thread(self, thread_id: str) -> dict[str, Any]:
        return self._thread_service.delete_thread(thread_id)

    def excerpt_view(self, exc: Any, labels: dict[str, str] | None = None) -> dict[str, Any]:
        return self._excerpt_service.excerpt_view(exc, labels)

    def create_excerpt(self, data: dict[str, Any], *, via_capture: bool = False) -> Any:
        return self._excerpt_service.create_excerpt(data, via_capture=via_capture)

    def update_excerpt(self, excerpt_id: str, data: dict[str, Any]) -> Any:
        return self._excerpt_service.update_excerpt(excerpt_id, data)

    def suggest_excerpt(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._excerpt_service.suggest_excerpt(data)

    def daily_sources(self) -> dict[str, Any]:
        return self._daily_service.daily_sources()

    def daily_view(self, day: str) -> dict[str, Any]:
        return self._daily_service.daily_view(day)

    def daily_draft(self, day: str) -> dict[str, Any]:
        return self._daily_service.daily_draft(day)

    def save_daily_plan(self, day: str, data: dict[str, Any]) -> dict[str, Any]:
        return self._daily_service.save_daily_plan(day, data)

    def set_daily_item_done(self, day: str, item_id: str, data: dict[str, Any]) -> dict[str, Any]:
        return self._daily_service.set_daily_item_done(day, item_id, data)

    def record_review_outcome(self, review_id: str, learned: str) -> OutcomeRecord:
        return self._daily_service.record_review_outcome(review_id, learned)

    def save_daily_review(self, day: str, data: dict[str, Any]) -> dict[str, Any]:
        return self._daily_service.save_daily_review(day, data)

    def together(self, offset_minutes: int) -> dict[str, Any]:
        return self._daily_service.together(offset_minutes)

    def daily_review_case(self, day: str) -> dict[str, Any]:
        return self._daily_service.daily_review_case(day)

    @staticmethod
    def _tz_offset(value: Any) -> int:
        return DailyService._tz_offset(value)

    def daily_recall(self, day: str, offset_minutes: Any = 0) -> dict[str, Any]:
        return self._daily_service.daily_recall(day, offset_minutes)

    def answer_daily_recall(self, day: str, data: dict[str, Any]) -> dict[str, Any]:
        return self._daily_service.answer_daily_recall(day, data)

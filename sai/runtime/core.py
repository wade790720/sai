"""Sai Core interaction runtime — owns semantics; ModelRouter owns providers."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import replace
from typing import Any, Callable, Optional

from sai.errors import PersistenceError
from sai.cognition.universe import UniverseRef, universe_id_for_workspace
from sai.models.routing import ModelRouter
from sai.models.schema import DEFAULT_MAX_OUTPUT_TOKENS, ModelRequest, ModelResponse
from sai.models.secrets import scrub_secrets
from sai.runtime.classify import classify_capability
from sai.runtime.citations import finalize_citations
from sai.runtime.context import ContextAssembler
from sai.knowledge.source_alias import SourceAliasStore
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.events import EntityRef, RuntimeEventType
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.query_rewrite import QueryRewriter
from sai.runtime.question_type import answer_then_relate_from_config
from sai.runtime import learning, librarian, self_review
from sai.runtime.growth_service import GrowthService
from sai.runtime.domain_signal import DomainSignalStore
from sai.runtime.domain_candidate import DomainCandidateStore
from sai.runtime.domain_placement import DomainPlacementStore
from sai.runtime.domain_formation import DomainFormationService
from sai.runtime import turns
from sai.runtime.cognition_job import JOB_PENDING, JOB_RUNNING, CognitionJobStore
from sai.runtime.cognition_worker import CognitionWorker
from sai.runtime.world_graph import PersonalWorldGraphService
from sai.runtime.world_reset import PersonalWorldResetService
from sai.runtime.world_router import PersonalWorldRouter, WorldRouterInput, world_enabled_from_config
from sai.runtime.conversation import (
    TITLE_MAX_CHARS,
    ConversationStore,
    MessageRole,
    ThreadStatus,
    derive_title,
)
from sai.runtime.memory import MemoryStore
from sai.runtime import excerpts as excerpts_mod
from sai.runtime.capture import CaptureStore
from sai.runtime.excerpts import ExcerptError, ExcerptStore
from sai.runtime import daily as daily_mod
from sai.runtime.daily import DailyStore
from sai.runtime import skills as skills_mod
from sai.runtime.skills import SkillError, SkillStore
from sai.runtime.outcome import ORIGIN_DAILY_REVIEW, OutcomeRecord, OutcomeStore, OutcomeType
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID, PersonalContextStore
from sai.runtime.self_document import SelfNarrativeStore, narrative_in_context_from_config
from sai.runtime.proposal import ProposalStore
from sai.attachments import AttachmentError, AttachmentService
from sai.attachments import reading as file_reading
from sai.runtime.read_now import ReadNowService, find_urls, link_kind, read_now_config, youtube_transcript_setting
from sai.runtime import research as research_mod
from sai.runtime import search as search_mod
from sai.runtime.review import SelfReviewStore
from sai.runtime.schema import (
    RuntimeState,
    SaiRequest,
    SaiResponse,
    SaiRun,
    _utcnow,
)
from sai.runtime.session import ConversationSession
from sai.runtime.stream import RuntimeEventPublisher

StateCallback = Callable[[RuntimeState, dict[str, Any]], None]

CLOUD_PROVIDERS = frozenset({"anthropic", "openai", "cloud_openai_compatible"})
DEV_FALLBACK_PROVIDERS = frozenset({"mock"})


def _detect_git_commit() -> Optional[str]:
    """Best-effort, computed once per process — never blocks startup."""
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
    except Exception:  # noqa: BLE001 — version visibility must never break startup
        return None


def _detect_spec_version() -> Optional[str]:
    try:
        from sai.paths import load_yaml

        spec = load_yaml("docs/source/SPEC.yaml")
        return spec.get("system", {}).get("version")
    except Exception:  # noqa: BLE001
        return None


def _claim_source(rec: dict, cite: Any) -> Optional[dict]:
    """LIVING-004D / OQ-028: the immutable, finalized ref of an eligible
    current-run source for this cite — or None (forged cite, historical /
    recalled / unacquired source, or no stable identity)."""
    from sai.cognition.candidates import CLAIM_SOURCE_MODES

    idx = (rec.get("citations") or {}).get(cite) if isinstance(cite, str) else None
    srcs = rec.get("sources") or []
    if isinstance(idx, bool) or not isinstance(idx, int) or not 0 <= idx < len(srcs):
        return None
    s = srcs[idx]
    if (s.get("cite_id") != cite or s.get("state") != "ACQUIRED_CURRENT_RUN"
            or s.get("acquisition_mode") not in CLAIM_SOURCE_MODES
            or not (s.get("source_ref") or s.get("content_hash")) or not s.get("included_at")):
        return None
    return {k: s.get(k) for k in ("cite_id", "source_ref", "content_hash", "url", "host", "acquisition_mode",
                                  "fetched_at", "included_at")}


#: ADR-065: serialises check-then-create of Daily Sync observations.
_INFERENCE_LOCK = threading.Lock()
#: ADR-068 N4: serialises check-then-create of a review's Case.
_REVIEW_CASE_LOCK = threading.Lock()


class SaiCore:
    """Reusable conversation/task loop foundation for Sai Core UI + CLI."""

    def __init__(
        self,
        *,
        router: Optional[ModelRouter] = None,
        session: Optional[ConversationSession] = None,
        assembler: Optional[ContextAssembler] = None,
        development_mode: Optional[bool] = None,
        prefer_mock: bool = False,
        on_state_change: Optional[StateCallback] = None,
        allow_fallback: bool = True,
        events: Optional[RuntimeEventPublisher] = None,
        persist_events: bool = False,
        memory: Optional[MemoryStore] = None,
        persist_memory: bool = False,
        outcomes: Optional[OutcomeStore] = None,
        persist_outcomes: bool = False,
        reviews: Optional[SelfReviewStore] = None,
        persist_reviews: bool = False,
        proposals: Optional[ProposalStore] = None,
        persist_proposals: bool = False,
        conversations: Optional[ConversationStore] = None,
        persist_conversations: bool = False,
        personal_context: Optional[PersonalContextStore] = None,
        persist_personal_context: bool = False,
        knowledge: Optional[WorkspaceKnowledgeStore] = None,
        persist_knowledge: bool = False,
        growth: Optional[GrowthService] = None,
        growth_enabled: Optional[bool] = None,
        world: Optional[PersonalWorldRouter] = None,
        world_enabled: Optional[bool] = None,
        persist_world: bool = False,
        domain_candidates: Optional[DomainCandidateStore] = None,
        domain_placements: Optional[DomainPlacementStore] = None,
        domain_formation: Optional[DomainFormationService] = None,
        cognition_jobs: Optional[CognitionJobStore] = None,
        persist_cognition_jobs: bool = False,
        read_now: Optional[ReadNowService] = None,
        persist_read_now: bool = False,
        reflex: Optional[Any] = None,
        persist_reflex: bool = False,
        attachments: Optional[AttachmentService] = None,
        persist_attachments: bool = False,
        research_store: Optional["research_mod.ResearchStore"] = None,
        persist_research: bool = False,
        search_adapter: Optional[Any] = None,
        search_config: Optional[dict[str, Any]] = None,
        search_budget: Optional["search_mod.SearchBudget"] = None,
        excerpts: Optional[ExcerptStore] = None,
        persist_excerpts: bool = False,
        capture: Optional[CaptureStore] = None,
        persist_capture: bool = False,
        daily: Optional[DailyStore] = None,
        persist_daily: bool = False,
        skills: Optional[SkillStore] = None,
        persist_skills: bool = False,
        narratives: Optional[SelfNarrativeStore] = None,
        persist_narratives: bool = False,
        narrative_in_context: Optional[bool] = None,
        answer_then_relate: Optional[bool] = None,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
    ) -> None:
        if development_mode is None:
            development_mode = os.environ.get("SAI_DEV_MODE", "1").strip() not in {
                "0",
                "false",
                "False",
                "no",
            }
        self.router = router or ModelRouter()
        self.session = session or ConversationSession()
        self.personal_context = (
            personal_context
            if personal_context is not None
            else PersonalContextStore(persist=persist_personal_context)
        )
        self.knowledge = knowledge if knowledge is not None else WorkspaceKnowledgeStore(persist=persist_knowledge)
        self.workspace_id = workspace_id
        self.memory = memory if memory is not None else MemoryStore(persist=persist_memory)
        # Live Knowledge Growth (LIVING-003). Owns its own candidate and growth
        # stores and borrows this runtime's router, so a growth pass costs a
        # model call on the same routing rules as everything else.
        self.growth = (
            growth
            if growth is not None
            else GrowthService(
                workspace_id=self.workspace_id,
                knowledge=self.knowledge,
                router=self.router,
                # Development mode answers with a canned mock, and a mock
                # cannot produce a knowledge proposal — a growth pass there
                # spends a model call to fail parsing. Off unless asked for
                # explicitly, which keeps the test suite from paying for it
                # on every single turn.
                enabled=(
                    growth_enabled
                    if growth_enabled is not None
                    else (None if not prefer_mock else False)
                ),
                persist=persist_knowledge,
            )
        )
        # Domain Formation (WORLD-001B) — turns Domain Signals into
        # conservative, PROVISIONAL DomainCandidates. Shares self.world's own
        # enabled flag: one kill switch for the whole Personal World pipeline
        # (world.enabled in config/sai.yaml), not a second one to keep in
        # sync. domain_candidates gets its own store (own JSONL file), same
        # persist_world flag as domain_signals below. Built before self.world
        # so PersonalWorldRouter can hold a read-only reference to it
        # (WORLD-001E: existing-label dedup in the routing prompt).
        self.domain_candidates = (
            domain_candidates if domain_candidates is not None else DomainCandidateStore(persist=persist_world)
        )
        # Personal World Router (WORLD-001A) — Self items + Domain signals
        # from a completed turn, reusing this runtime's PersonalContextStore
        # and router exactly the way GrowthService reuses them above. Off by
        # default (world.enabled in config/sai.yaml) — see
        # world_enabled_from_config's own docstring for why.
        self.world = (
            world
            if world is not None
            else PersonalWorldRouter(
                workspace_id=self.workspace_id,
                personal_context=self.personal_context,
                domain_signals=DomainSignalStore(persist=persist_world),
                domain_candidates=self.domain_candidates,
                router=self.router,
                enabled=(
                    world_enabled if world_enabled is not None else world_enabled_from_config()
                ),
            )
        )
        # WORLD-001C: the many-to-many Knowledge<->Domain bridge. Its own
        # store, same persist_world flag as its Personal-World siblings.
        self.domain_placements = (
            domain_placements if domain_placements is not None else DomainPlacementStore(persist=persist_world)
        )
        self.domain_formation = (
            domain_formation
            if domain_formation is not None
            else DomainFormationService(
                workspace_id=self.workspace_id,
                personal_context=self.personal_context,
                domain_signals=self.world.domain_signals,
                domain_candidates=self.domain_candidates,
                knowledge_candidates=self.growth.candidates,
                domain_placements=self.domain_placements,
                enabled=self.world.enabled,
            )
        )
        # WORLD-001C: read-only projection combining Self + Domains +
        # Knowledge + Placements — the one thing a future UI should read
        # instead of five raw stores.
        self.world_graph = PersonalWorldGraphService(
            workspace_id=self.workspace_id,
            personal_context=self.personal_context,
            domain_candidates=self.domain_candidates,
            domain_placements=self.domain_placements,
            knowledge_candidates=self.growth.candidates,
        )
        # WORLD-001E.1: the one safe way to restart Personal World formation
        # if early real-use data becomes polluted. Read-only construction —
        # no filesystem write happens until an actual snapshot/reset/
        # restore call, so building a SaiCore with persist_world=False
        # (every test's default) never leaves a stray directory behind.
        self.world_reset = PersonalWorldResetService(
            workspace_id=self.workspace_id,
            personal_context=self.personal_context,
            domain_signals=self.world.domain_signals,
            domain_candidates=self.domain_candidates,
            domain_placements=self.domain_placements,
            growth_candidates=self.growth.candidates,
            growth_events=self.growth.growth,
            knowledge=self.knowledge,
        )
        # WORLD-001E.2: durable post-turn cognition job ledger. Constructing
        # this never starts a worker — see CognitionWorker's own docstring
        # for why activation is a separate, explicit step the live server
        # alone takes, same "construction != activation" discipline as
        # world_reset above.
        self.cognition_jobs = (
            cognition_jobs
            if cognition_jobs is not None
            else CognitionJobStore(persist=persist_cognition_jobs)
        )
        # The worker itself — owns the background thread that actually
        # processes cognition_jobs. Constructing it does nothing (no thread,
        # no I/O); only the live server's own startup code ever calls
        # .start(), matching cognition_jobs' own construction-vs-activation
        # split above.
        self.cognition_worker = CognitionWorker(core=self)
        # TRACK-A A10: a running worker is paused around a world reset/restore.
        self.world_reset.worker = self.cognition_worker
        # Wire source-activated growth to domain formation too, unless the
        # caller already configured self.growth's own (e.g. a test wanting
        # them kept apart) — never clobber an explicit choice.
        if self.growth.domain_formation is None:
            self.growth.domain_formation = self.domain_formation
        # SAI-V4-PRODUCTION-M2 (ADR-064): the person's highlights.
        self.excerpts = excerpts if excerpts is not None else ExcerptStore(persist=persist_excerpts)
        # SAI-V4-PRODUCTION-M5 (ADR-067): extension pairing and person-sent transcripts.
        self.capture = capture if capture is not None else CaptureStore(persist=persist_capture)
        # SAI-V4-PRODUCTION-M4 (ADR-065): Daily Sync plans and reviews.
        self.daily = daily if daily is not None else DailyStore(persist=persist_daily)
        # SAI-V4-PRODUCTION-M6b (ADR-068): the person's Skills (instruction-only).
        self.skills = skills if skills is not None else SkillStore(persist=persist_skills)
        # SELF-DOCUMENT-001: Sai's narratives about the person (its own file; not a Self item).
        self.narratives = narratives if narratives is not None else SelfNarrativeStore(persist=persist_narratives)
        # ADR-061: one alias store shared by search and chat. The supplier is
        # set on the write route, never taken from the client.
        self.source_aliases = SourceAliasStore(persist=persist_knowledge)
        self.assembler = assembler or ContextAssembler(
            personal_context=self.personal_context,
            knowledge_retriever=KnowledgeRetriever(self.knowledge, aliases=self.source_aliases),
            memory=self.memory,
            workspace_id=self.workspace_id,
            growth=self.growth,
            excerpts=self.excerpts,
            skills=self.skills,
            # ADR-071: off under prefer_mock (the test default), like Read-Now.
            query_rewriter=None if prefer_mock else QueryRewriter(self.router),
            narratives=self.narratives,
            narrative_in_context=(narrative_in_context if narrative_in_context is not None
                                  else narrative_in_context_from_config()),
            # RUNTIME-ANSWER-THEN-RELATE-001: config runtime.answer_then_relate, default ON.
            answer_then_relate=(answer_then_relate if answer_then_relate is not None
                                else answer_then_relate_from_config()),
        )
        # RUNTIME-CHAT-002: Read-Now. Off under prefer_mock (the test
        # default) so no test ever touches the network by accident; the live
        # server reads config/sai.yaml read_now.
        if read_now is None:
            cfg = read_now_config()
            read_now = ReadNowService(
                enabled=bool(cfg.get("enabled", True)) and not prefer_mock,
                # RUNTIME-SETTINGS-003: Settings > config > default ON
                model_transcript=youtube_transcript_setting(getattr(self.router, "settings", None), cfg)[0],
                persist=persist_read_now,
            )
        self.read_now = read_now
        # ADR-073: Reflex shadow (R-001). Logs a provider's decision beside ours and
        # never changes behaviour. Off under prefer_mock and unless the person turns it on.
        if reflex is None:
            from sai.runtime import reflex as reflex_mod

            reflex = reflex_mod.ReflexShadow(settings=getattr(self.router, "settings", None),
                                             allowed=not prefer_mock,
                                             path=reflex_mod.default_path() if persist_reflex else None)
        self.reflex = reflex
        self.domain_formation.reflex = reflex  # ADR-074 shadow placement (own switch)
        # RUNTIME-CHAT-003A: attachment intake (handles to stored bytes only).
        self.attachments = attachments if attachments is not None else AttachmentService(persist=persist_attachments)
        # INTAKE-COLLECTION-001: folder / zip / multi-file intake, staged through K-003A.
        from sai.knowledge.ingestion.collection import CollectionService

        self.collections = CollectionService(persist=persist_attachments)
        # LIVING-004B: ResearchRun history. Constructing it closes any run a
        # previous process left unfinished — research never resumes by itself.
        self.research = research_mod.ResearchService(research_store, persist=persist_research)
        # LIVING-004C (ADR-054): governed web search. Off unless config enables it, the
        # Workspace permits it, a key is configured AND the person consents per run.
        self.search_config = dict(search_config) if search_config is not None else search_mod.search_config()
        cfg = self.search_config
        self.search_adapter = search_adapter if search_adapter is not None else search_mod.build_adapter(cfg)
        if search_budget is None:
            from sai.paths import get_data_dir

            search_budget = search_mod.SearchBudget(
                get_data_dir() / "research" / "search_budget.jsonl" if persist_research else None,
                monthly_limit=float(cfg["monthly_budget"]), cost_per_search=float(cfg["cost_per_search"]),
                unit=str(cfg["budget_unit"]), provider=str(cfg["provider"]), workspace_id=self.workspace_id)
        self.search_budget = search_budget
        # KNOWLEDGE-TRUST-002: background growth checks SOURCE_GROUNDED claims
        # against the text Read-Now actually acquired.
        if self.growth.material_resolver is None:
            self.growth.material_resolver = self.read_now.store.text_for
        # RUNTIME-CHAT-003B: …and against the attachment excerpts a turn showed.
        if self.growth.attachment_resolver is None:
            self.growth.attachment_resolver = lambda b: self.attachments.material_for(b, self.workspace_id)
        # RUNTIME-CHAT-003E: snapshot cleanup asks what durable state still
        # rests on a snapshot (Candidates of every status, unfinished jobs).
        self.attachments.lifecycle.snapshot_protectors.append(self._referenced_snapshots)
        # RUNTIME-CHAT-003C: images are read through the router's declared
        # vision routes (config vision:); none declared -> images stay unread.
        # Off under prefer_mock (the test default), like Read-Now: no test may
        # send an image to a real provider by accident.
        if (self.attachments.vision is None and not prefer_mock
                and (self.router.config.get("vision") or {}).get("enabled")):
            from sai.attachments.vision import VisionExtractor

            self.attachments.vision = VisionExtractor(self.router)
        self.development_mode = bool(development_mode)
        self.prefer_mock = prefer_mock
        self.allow_fallback = allow_fallback
        self._on_state_change = on_state_change
        self.events = events if events is not None else RuntimeEventPublisher(persist=persist_events)
        self.outcomes = outcomes if outcomes is not None else OutcomeStore(persist=persist_outcomes)
        self.reviews = reviews if reviews is not None else SelfReviewStore(persist=persist_reviews)
        self.proposals = proposals if proposals is not None else ProposalStore(persist=persist_proposals)
        self.conversations = (
            conversations if conversations is not None else ConversationStore(persist=persist_conversations)
        )
        from sai.knowledge.ingestion.pipeline import default_staging_root
        from sai.knowledge.library import Library

        self.library = Library(
            self.workspace_id,
            root=self.knowledge.root,
            knowledge=self.knowledge,
            placements=self.domain_placements,
            domains=self.domain_candidates,
            candidates=getattr(self.growth, "candidates", None),
            conversations=self.conversations,
            staging_root=default_staging_root(),
        )
        self.collections.library = self.library
        self.library.aliases = self.source_aliases
        from sai.knowledge.library_reorg import LibraryReorg

        # LIBRARY-REORG-001: proposals only; the Owner accepts.
        self.library_reorg = LibraryReorg(self.library, router=getattr(self, "router", None))
        from sai.knowledge.library_jobs import LibraryJobs

        # LIBRARY-JOBS-001: jobs under an Owner grant. Recovery only reads and marks rows;
        # the worker starts from a library route, never here.
        self.library_jobs = LibraryJobs(self.library_reorg)
        try:
            self.library_jobs.recover()
        except Exception:  # noqa: BLE001 — a damaged jobs file must not stop the runtime
            import logging

            logging.getLogger(__name__).exception("library job recovery failed")
        # The thread the in-memory ConversationSession currently mirrors.
        self.active_thread_id: Optional[str] = None
        # AUDIT-CORR-001 F01: model context is owned by a thread, not by
        # "whatever is active when a request happens to finish". One session
        # object per thread means a late completion appends to the session it
        # started with, even if the user has since opened another thread.
        self._sessions: dict[str, ConversationSession] = {}
        self.state = RuntimeState.IDLE
        self.last_run: Optional[SaiRun] = None
        # Runtime identity (FOUNDATION-CORR-001 §19) — lets a reviewer tell
        # which process they're actually hitting when several are running.
        self._pid = os.getpid()
        self._started_at = _utcnow()
        self._git_commit = _detect_git_commit()
        self._spec_version = _detect_spec_version()

    def _emit_state(self, state: RuntimeState, **metadata: Any) -> None:
        self.state = state
        if self._on_state_change is not None:
            self._on_state_change(state, scrub_secrets(metadata))

    def _emit_event(
        self,
        run: SaiRun,
        event_type: RuntimeEventType,
        *,
        status: Optional[str] = None,
        entity_ref: Optional[EntityRef] = None,
        **safe_metadata: Any,
    ) -> None:
        self.events.emit(
            run_id=run.run_id,
            event_type=event_type,
            request_id=run.request_id,
            status=status,
            entity_ref=entity_ref,
            # AUDIT-CORR-001 F03: a run had no owner of its own, so any
            # workspace could claim any run_id. Stamping the workspace makes
            # ownership derivable from history, including after a restart.
            safe_metadata={**safe_metadata, "workspace_id": self.workspace_id},
            source="sai.runtime.SaiCore",
        )

    def read_source(self, url: str) -> dict[str, Any]:
        """VIDEO-URL-ENTRY: read one link into Sources with no conversation. The same
        read events a chat read emits, so Home sees it; never the page text."""
        if self.read_now is None:
            raise ValueError("read_now is off")
        source = self.read_now.read(url, workspace_id=self.workspace_id)
        failed = source.status == "FAILED"
        self.note_event(source.ref or source.host, RuntimeEventType.SOURCE_READ_FAILED if failed else RuntimeEventType.SOURCE_READ_COMPLETED,
                        kind=source.kind, host=source.host, read_status=source.status, failure_code=source.failure_code,
                        chars=len(source.text), truncated=source.truncated, transcript=bool(source.transcript))
        return source.summary()

    def note_event(self, about_id: str, event_type: RuntimeEventType, **safe_metadata: Any) -> None:
        """ACTIVITY-REAL-EVENTS: a fact outside any chat run (a highlight, a plan, a
        review, a growth pass) on the same feed Home reads. The id it is about
        stands as its run id; the workspace stamp keeps it visible to its owner only.
        shortcut: these ids show up in list_runs() as runs of their own, filter them there when History grows a feed of its own."""
        self.events.emit(run_id=about_id, event_type=event_type, status="ok", source="sai.runtime.SaiCore",
                         safe_metadata={**safe_metadata, "workspace_id": self.workspace_id})

    def clear_session(self) -> None:
        self.session.clear()
        self._emit_state(RuntimeState.IDLE, event="session_cleared")

    def handle(self, request: SaiRequest) -> SaiResponse:
        """Execute one Sai Core turn and emit ordered RuntimeEvents."""
        # Ownership is captured up front, not resolved at completion time (F01).
        owning_session = self.session
        run = SaiRun(request_id=request.request_id, status=RuntimeState.RECEIVING.value)
        started = time.perf_counter()
        self.last_run = run

        try:
            self._emit_state(RuntimeState.RECEIVING, request_id=request.request_id)
            run.state_trace.append(RuntimeState.RECEIVING.value)
            self._emit_event(
                run,
                RuntimeEventType.CORE_REQUEST_RECEIVED,
                status="ok",
                entity_ref=EntityRef(type="core_module", id="core.sai"),
                input_chars=len(request.input or ""),
                has_selected_context=request.selected_context is not None,
            )

            if not (request.input or "").strip():
                run.status = RuntimeState.ERROR.value
                run.completed_at = _utcnow()
                run.errors.append("empty input")
                self._emit_event(
                    run,
                    RuntimeEventType.CORE_RUN_FAILED,
                    status="error",
                    error="empty input",
                )
                self._emit_state(RuntimeState.ERROR, run_id=run.run_id)
                return SaiResponse(
                    run_id=run.run_id,
                    text="",
                    status="error",
                    errors=list(run.errors),
                    run=run,
                )

            self._emit_state(RuntimeState.UNDERSTANDING, request_id=request.request_id)
            run.state_trace.append(RuntimeState.UNDERSTANDING.value)

            capability = classify_capability(request.input, explicit=request.capability)
            run.selected_capability = capability
            self.reflex.model_route(request.input, capability, run_id=run.run_id)
            self._emit_event(
                run,
                RuntimeEventType.CORE_CAPABILITY_SELECTED,
                status="ok",
                entity_ref=EntityRef(type="core_module", id="core.sai"),
                capability=capability,
                explicit=bool(request.capability),
            )

            # LIVING-004B: an explicitly requested research turn plans, then reads
            # up to 8 of the person's links instead of Read-Now's 2.
            research = self._research_begin(run, request)
            if research is not None:
                # attachments first: their text feeds the search Gateway's private-term check
                file_reads = self._read_attachments(run, request)
                read_sources = self._research_acquire(research, run, request, file_reads)
            else:
                read_sources = self._read_now(run, request)
                file_reads = self._read_attachments(run, request)
            assembled = self.assembler.assemble(request, self.session, read_sources=read_sources,
                                                file_reads=file_reads)
            run.read_sources = list(assembled.read_sources)
            run.attachment_reads = list(assembled.attachment_reads)
            run.personal_context_used = list(assembled.personal_context_ids)
            run.knowledge_used = list(assembled.knowledge_used)
            run.knowledge_sources_used = list(assembled.knowledge_sources_used)
            run.knowledge_types_used = list(assembled.knowledge_types_used)
            run.knowledge_basis = list(assembled.knowledge_basis)
            run.citation_catalog = list(assembled.citation_catalog)
            run.memory_used = list(assembled.memory_used)
            run.candidates_used = list(assembled.candidates_used)
            run.excerpts_used = list(assembled.excerpts_used)
            run.skills_used = list(getattr(assembled, "skills_used", None) or [])
            if run.skills_used:
                self._emit_event(run, RuntimeEventType.SKILL_USED, status="ok", count=len(run.skills_used))
            if research is not None:
                self._research_ledger(research, run, assembled, read_sources)
            self._emit_event(
                run,
                RuntimeEventType.CORE_CONTEXT_ASSEMBLED,
                status="ok",
                entity_ref=EntityRef(type="core_module", id="core.sai"),
                recent_turn_count=assembled.recent_turn_count,
                selected_context_included=assembled.selected_context_included,
                prompt_chars=len(assembled.prompt),
                personal_context_ids=assembled.personal_context_ids,
                personal_context_categories=assembled.personal_context_categories,
                knowledge_used=assembled.knowledge_used,
                knowledge_sources_used=assembled.knowledge_sources_used,
                knowledge_types_used=assembled.knowledge_types_used,
                memory_used=assembled.memory_used,
                query_rewrite=assembled.query_rewrite,
                **({"question_type": assembled.question_type} if getattr(assembled, "question_type", None) else {}),
                read_sources=[
                    {"kind": s["kind"], "status": s["status"], "host": s["host"]} for s in assembled.read_sources
                ],
                attachment_reads=[
                    {"kind": a["kind"], "status": a["status"], "reused": a["reused"],
                     "pages_shown": len(a["pages_shown"]), "chars_shown": a["chars_shown"]}
                    for a in assembled.attachment_reads
                ],
            )

            self._emit_state(
                RuntimeState.ROUTING,
                capability=capability,
                prefer_mock=self.prefer_mock or self.development_mode,
            )
            run.state_trace.append(RuntimeState.ROUTING.value)

            provider_hint: Optional[str] = None
            # Explicit request provider always wins (e.g. UI asks for openai)
            if request.metadata.get("provider"):
                provider_hint = str(request.metadata["provider"])
            elif self.prefer_mock:
                provider_hint = "mock"

            self._emit_event(
                run,
                RuntimeEventType.MODEL_ROUTING_STARTED,
                status="ok",
                entity_ref=EntityRef(type="core_module", id="models.router"),
                capability=capability,
                preferred_hint=provider_hint or "auto",
            )

            model_req = ModelRequest(
                prompt=assembled.prompt,
                system=assembled.system,
                capability=capability,
                max_tokens=request.max_tokens or DEFAULT_MAX_OUTPUT_TOKENS,
                metadata={
                    "sai_request_id": request.request_id,
                    "sai_run_id": run.run_id,
                    "selected_context": bool(assembled.selected_context_included),
                },
            )

            self._emit_state(RuntimeState.WAITING_MODEL, provider=provider_hint or "auto")
            run.state_trace.append(RuntimeState.WAITING_MODEL.value)

            def on_attempt(info: dict[str, Any]) -> None:
                phase = info.get("phase")
                pname = str(info.get("provider") or "unknown")
                pref = EntityRef(type="model_provider", id=f"provider.{pname}")
                if phase == "start":
                    self._emit_event(
                        run,
                        RuntimeEventType.MODEL_PROVIDER_SELECTED,
                        status="ok",
                        entity_ref=pref,
                        provider=pname,
                        model=info.get("model"),
                        preferred_provider=info.get("preferred_provider"),
                        capability=capability,
                        # MODEL-CHAIN-001: the move from the previous model of this provider.
                        **({"model_switch": info["model_switch"]} if info.get("model_switch") else {}),
                    )
                    self._emit_event(
                        run,
                        RuntimeEventType.MODEL_REQUEST_STARTED,
                        status="ok",
                        entity_ref=pref,
                        provider=pname,
                        model=info.get("model"),
                        capability=capability,
                    )
                elif phase == "end":
                    if info.get("ok"):
                        self._emit_event(
                            run,
                            RuntimeEventType.MODEL_REQUEST_COMPLETED,
                            status="ok",
                            entity_ref=pref,
                            provider=pname,
                            model=info.get("model"),
                            latency_ms=info.get("latency_ms"),
                            capability=capability,
                        )
                    else:
                        self._emit_event(
                            run,
                            RuntimeEventType.MODEL_REQUEST_FAILED,
                            status="error",
                            entity_ref=pref,
                            provider=pname,
                            model=info.get("model"),
                            error_code=info.get("error_code"),
                            latency_ms=info.get("latency_ms"),
                            capability=capability,
                        )

            if research is not None:
                # LIVING-004B.1: synthesis is inside the research deadline too.
                def live_attempt(info: dict[str, Any]) -> None:
                    if not research.abandoned:  # an abandoned call reports nothing afterwards
                        on_attempt(info)

                model_resp = self._research_answer(research, request, lambda: self.router.generate_request(
                    model_req, provider=provider_hint, allow_fallback=self.allow_fallback, on_attempt=live_attempt))
                self._research_finish(research, request, model_resp)
            else:
                model_resp = self.router.generate_request(
                    model_req,
                    provider=provider_hint,
                    allow_fallback=self.allow_fallback,
                    on_attempt=on_attempt,
                )
            # RUNTIME-ANSWER-THEN-RELATE-001 §5: after the answer, before finalize.
            relate = None if research is not None else self._relate(request, assembled, model_resp, provider_hint)
            response = self._finalize(request, run, model_resp, started, owning_session, relate=relate)
            if research is not None:
                response.metadata["research"] = self._research_summary(research, response)
            return response

        except Exception as exc:  # noqa: BLE001
            from sai.models.secrets import redact

            run.status = RuntimeState.ERROR.value
            run.completed_at = _utcnow()
            run.timing_ms = (time.perf_counter() - started) * 1000
            run.errors.append(redact(str(exc)))
            run.state_trace.append(RuntimeState.ERROR.value)
            self._emit_event(
                run,
                RuntimeEventType.CORE_RUN_FAILED,
                status="error",
                error=run.errors[-1],
            )
            self._emit_state(RuntimeState.ERROR, run_id=run.run_id, error=run.errors[-1])
            return SaiResponse(
                run_id=run.run_id,
                text="",
                status="error",
                errors=list(run.errors),
                run=run,
            )

    def _relate(self, request: SaiRequest, assembled: Any, model_resp: ModelResponse,
                provider_hint: Optional[str]) -> Optional[dict[str, Any]]:
        """The Librarian for one turn, or None with the flag off. PERSONAL: always
        (an empty catalogue needs no call). WORLD: only on a strong hit (§7 P2)."""
        qtype = getattr(assembled, "question_type", None)
        if not qtype:
            return None
        catalog = list(getattr(assembled, "relate_catalog", None) or [])
        if model_resp.status != "ok" or not (model_resp.text or "").strip():
            result = librarian.skipped("no_answer", len(catalog))
        elif qtype == "WORLD" and not getattr(assembled, "relate_strong", False):
            result = librarian.skipped("world_not_strong", len(catalog))
        else:
            result = librarian.judge(self.router, request.input, model_resp.text, catalog,
                                     provider=provider_hint, allow_fallback=self.allow_fallback)
        return {"question_type": qtype, **result}

    def relate_run(self, run_id: str) -> dict[str, Any]:
        """RUNTIME-ANSWER-THEN-RELATE-001 §5, the "跟我有關嗎" button: run the
        Librarian for an answered turn of this Workspace. The catalogue is
        recomputed deterministically from the question. The
        result is kept on the answer message (an annotation row; the transcript
        itself stays append-only). Raises PermissionError for a foreign
        or unknown run."""
        self._assert_run_owned(run_id)
        answer = next((m for m in self.conversations.all_messages(self.workspace_id)
                       if m.run_id == run_id and str(m.role).upper() == "ASSISTANT"), None)
        if answer is None or self._visible_thread(answer.thread_id) is None:
            raise PermissionError("run not found")
        msgs = self.conversations.list_messages(answer.thread_id, workspace_id=self.workspace_id)
        idx = next(i for i, m in enumerate(msgs) if m.id == answer.id)
        question = next((m for m in reversed(msgs[:idx]) if str(m.role).upper() == "USER"), None)
        if question is None:
            raise PermissionError("run not found")
        catalog, _strong = self.assembler.relate_catalog(question.content)
        qtype = (answer.metadata.get("relate") or {}).get("question_type") or "WORLD"
        result = librarian.judge(self.router, question.content, answer.content, catalog,
                                 provider="mock" if self.prefer_mock else None, allow_fallback=self.allow_fallback)
        relate = {"question_type": qtype, "manual": True, **result}
        # Decision 8: kept on that turn's message, so a reload shows the block, not the button.
        self.conversations.annotate_message(answer.id, workspace_id=self.workspace_id, metadata={"relate": relate})
        return relate

    # -- LIVING-004B research -------------------------------------------------

    def _research_emit(self, run: SaiRun, event: RuntimeEventType, **md: Any) -> None:
        self._emit_event(run, event, status="ok", entity_ref=EntityRef(type="core_module", id="research"), **md)

    def _research_begin(self, run: SaiRun, request: SaiRequest) -> Optional[Any]:
        md = request.metadata or {}
        standing = self.standing_receipt()
        trig = research_mod.research_trigger(request.input or "", md, standing=standing is not None)
        if trig is None:
            return None
        origin, ui = trig
        hint = str(md["provider"]) if md.get("provider") else ("mock" if self.prefer_mock else None)
        rec = research_mod.new_run(
            workspace_id=self.workspace_id, thread_id=md.get("_thread_id"),
            client_turn_id=md.get("_client_turn_id"), sai_run_id=run.run_id,
            trigger_origin=origin, ui_mode=ui, request_text=request.input or "",
        )
        coord = research_mod.ResearchCoordinator(
            self.research.store, rec, router=self.router, provider_hint=hint,
            allow_fallback=self.allow_fallback, emit=lambda ev, **kw: self._research_emit(run, ev, **kw),
        )
        coord.state("CREATED")
        self._research_emit(run, RuntimeEventType.RESEARCH_STARTED, research_run_id=rec["research_run_id"],
                            trigger_origin=origin)
        raw = md.get("_search_consent")
        if origin == "AUTO_STANDING_CONSENT":
            # ADR-066: the standing receipt stands in for the per-run grant, same route and cap
            raw = {"granted": True, "provider": standing["provider"], "egress_host": standing["egress_host"],
                   "max_searches": standing["max_searches_per_run"]}
            coord.run["search"]["standing_receipt"] = {k: standing.get(k) for k in (
                "granted_at", "provider", "egress_host", "max_searches_per_run")}
        self._search_gate(coord, raw, request)
        data, planned = None, False
        if coord.enter("PLANNING"):
            urls = find_urls(request.input or "")
            prompt = "REQUEST:\n" + (request.input or "") + "\n\nUSER-SUPPLIED LINKS (not yet read):\n" + (
                "\n".join(urls[: research_mod.BUDGET["max_urls"]]) or "(none)")
            system = research_mod.PLAN_SYSTEM
            if coord.search_consent is not None:
                n = coord.search_consent.max_searches
                system = research_mod.PLAN_SYSTEM_WITH_SEARCH.format() + research_mod.PLAN_SEARCH.format(n=n)
            try:
                data = coord.call("plan", system, prompt, structured=True)
                planned = True
                if data is None:
                    coord.fail("MODEL_FAILURE", "plan: the model gave no usable plan")
            except research_mod.Stop as stop:
                coord.stop_reason = stop.reason
        coord.run["plan"] = research_mod.clean_plan(data, request.input or "")
        if coord.search_consent is not None:
            coord.planned_queries = research_mod.plan_queries(data, coord.search_consent.max_searches)
        coord.save()
        if planned:  # events only for stages that actually ran
            self._research_emit(run, RuntimeEventType.RESEARCH_PLAN_COMPLETED,
                                research_run_id=rec["research_run_id"], planned=data is not None)
        return coord

    def _research_record(self, coord: Any, **fields: Any) -> dict:
        entry = {"index": len(coord.run["sources"]), "state": "FAILED", "failure_code": None, "cite_id": None,
                 "included_at": None, **fields}
        coord.run["sources"].append(entry)
        return entry

    def _research_acquire(self, coord: Any, run: SaiRun, request: SaiRequest, file_reads: Optional[list] = None) -> list:
        from sai.runtime.read_now import READ, ReadSource, link_key

        md = request.metadata or {}
        coord.enter("ACQUIRING")
        for rid in [r for r in (md.get("research_references") or []) if isinstance(r, str)][:8]:
            old = self.research.store.get(rid)
            if old and old.get("workspace_id") == self.workspace_id:
                coord.run["historical_references"].append({
                    "research_run_id": rid, "request": old.get("request"), "terminal_at": old.get("terminal_at"),
                    "state": "HISTORICAL_REFERENCE"})
        seen: set[str] = set()
        urls = []
        for u in find_urls(request.input or ""):
            if link_key(u) not in seen:
                seen.add(link_key(u))
                urls.append(u)
        items = [("reinclude", r) for r in (md.get("research_reinclude") or []) if isinstance(r, dict)]
        items += [("url", u) for u in urls]
        leads = self._research_search(coord, run, request, file_reads or [])
        room = max(research_mod.BUDGET["max_urls"] - len(items), 0)
        coord.run["planned_sources"] = min(len(items), research_mod.BUDGET["max_urls"]) + min(len(leads), room)
        out = []
        hard = research_mod.HARD_STOPS
        for i, (kind, item) in enumerate(items):
            base = {"url": item} if kind == "url" else {
                "acquisition_mode": "CACHE_REINCLUSION", "original_research_run_id": item.get("research_run_id"),
                "content_hash": item.get("content_hash")}
            if kind == "url":
                base.update(host=_host_of(item), acquisition_mode="FRESH_FETCH")
            if i >= research_mod.BUDGET["max_urls"]:
                self._research_record(coord, **base, failure_code="URL_LIMIT")
                coord.fail("URL_LIMIT", f"more than {research_mod.BUDGET['max_urls']} links; the rest were not read")
                continue
            if coord.stop_reason in hard:
                self._research_record(coord, **base, failure_code=coord.stop_reason)
                continue
            try:
                coord.check()
            except research_mod.Stop as stop:
                coord.stop_reason = stop.reason
                self._research_record(coord, **base, failure_code=stop.reason)
                continue
            now = research_mod._now()
            if kind == "reinclude":
                src = self._research_reinclude(item)
                if src is None:
                    self._research_record(coord, **base, failure_code="SNAPSHOT_UNAVAILABLE")
                    coord.fail("SOURCE_FAILURE", "an earlier source's stored snapshot is no longer available")
                    continue
                old_src, text = src
                rs = ReadSource(url=old_src.get("url") or "", kind=old_src.get("kind") or "web", status=READ,
                                host=old_src.get("host") or "", ref=old_src.get("source_ref"),
                                final_url=old_src.get("url"), title=old_src.get("title"), text=text,
                                total_chars=len(text), fetched_at=old_src.get("fetched_at"),
                                content_hash=item.get("content_hash"),
                                authority=old_src.get("authority") or "UNKNOWN", extraction="cache")
                self._research_record(coord, **base, state="ACQUIRED_CURRENT_RUN", url=rs.url, host=rs.host,
                                      kind=rs.kind, title=rs.title, source_ref=rs.ref, authority=rs.authority,
                                      fetched_at=rs.fetched_at, original_fetched_at=old_src.get("fetched_at"),
                                      included_at=now)
                out.append(rs)
                continue
            if not self.read_now.enabled:
                # read_now.enabled off (or prefer_mock) means no link is fetched —
                # research follows the same switch as ordinary Read-Now.
                self._research_record(coord, **base, failure_code="READING_DISABLED")
                coord.fail("SOURCE_FAILURE", f"{base['host']}: link reading is turned off")
                continue
            self._research_emit(run, RuntimeEventType.RESEARCH_SOURCE_ACQUIRE_STARTED,
                                research_run_id=coord.run["research_run_id"], host=base["host"])
            try:
                src = coord.bounded("fetch", lambda: self.read_now.read(item, run_id=run.run_id,
                                                                        workspace_id=self.workspace_id))
            except research_mod.Stop as stop:
                coord.stop_reason = stop.reason
                self._research_record(coord, **base, failure_code=stop.reason, abandoned=True)
                self._research_emit(run, RuntimeEventType.RESEARCH_SOURCE_ACQUIRE_FAILED,
                                    research_run_id=coord.run["research_run_id"], host=base["host"],
                                    failure_code=stop.reason)
                coord.save()
                continue
            if src.status == "FAILED":
                state = "UNSUPPORTED" if src.failure_code in research_mod._UNSUPPORTED_CODES else "FAILED"
                self._research_record(coord, **base, state=state, failure_code=src.failure_code,
                                      failure=(src.failure or "")[:200], kind=src.kind)
                coord.fail("UNSUPPORTED_CONTENT" if state == "UNSUPPORTED" else "SOURCE_FAILURE",
                           f"{base['host']}: {src.failure_code}")
                self._research_emit(run, RuntimeEventType.RESEARCH_SOURCE_ACQUIRE_FAILED,
                                    research_run_id=coord.run["research_run_id"], host=base["host"],
                                    failure_code=src.failure_code)
            else:
                self._research_record(coord, **base, state="ACQUIRED_CURRENT_RUN", kind=src.kind, title=src.title,
                                      source_ref=src.ref, authority=src.authority, content_hash=src.content_hash,
                                      fetched_at=src.fetched_at, included_at=now, read_status=src.status)
                out.append(src)
                self._research_emit(run, RuntimeEventType.RESEARCH_SOURCE_ACQUIRE_COMPLETED,
                                    research_run_id=coord.run["research_run_id"], host=base["host"],
                                    read_status=src.status)
            coord.save()
        self._research_leads(coord, run, leads, room, seen, out)
        coord.save()
        return out

    # -- LIVING-004C search --------------------------------------------------

    def search_status(self) -> dict:
        """What Settings and the consent card show. Never the key itself."""
        cfg = self.search_config
        settings = getattr(self.router, "settings", None)
        allowed = bool(settings is not None and hasattr(settings, "research_search_allowed")
                       and settings.research_search_allowed(self.workspace_id))
        configured = bool(self.search_adapter is not None and self.search_adapter.configured())
        reading = bool(getattr(self.read_now, "enabled", False))
        return {
            "available": bool(cfg.get("enabled")) and allowed and configured and reading,
            "enabled": bool(cfg.get("enabled")), "workspace_allowed": allowed, "key_configured": configured,
            "reading_enabled": reading, "provider": cfg["provider"], "egress_host": cfg["egress_host"],
            "max_searches_per_run": int(cfg["max_searches_per_run"]),
            # the provider's own unit (Tavily: credits); never mixed with model usage
            "budget_unit": str(cfg["budget_unit"]), "cost_per_search": float(cfg["cost_per_search"]),
            "monthly_budget": float(cfg["monthly_budget"]), "spent_this_month": self.search_budget.spent(),
            "key_env": str(cfg["key_env"]),  # the variable NAME, never its value
            "standing_consent": self._standing_view(),
        }

    def _stored_receipt(self) -> Optional[dict]:
        """The stored receipt; one for another route or without the Workspace
        permission is revoked here (ADR-066), so it can never re-arm by itself."""
        settings = getattr(self.router, "settings", None)
        rec = settings.standing_consent(self.workspace_id) if hasattr(settings, "standing_consent") else None
        if rec is None:
            return None
        cfg = self.search_config
        if ((rec.get("provider"), rec.get("egress_host")) != (cfg.get("provider"), cfg.get("egress_host"))
                or not settings.research_search_allowed(self.workspace_id)):
            settings.set_standing_consent(workspace_id=self.workspace_id, receipt=None)
            return None
        return rec

    def _standing_view(self) -> Optional[dict]:
        rec = self._stored_receipt()
        if rec is None:
            return None
        return {"active": self.standing_receipt() is not None,
                **{k: rec.get(k) for k in ("granted_at", "provider", "egress_host", "max_searches_per_run")}}

    def standing_receipt(self) -> Optional[dict]:
        """ADR-066: the Workspace's standing web-search receipt, only while search is
        available on the exact route it was granted for; otherwise None."""
        rec = self._stored_receipt()
        if rec is None or not self._search_available():
            return None
        cap = int(self.search_config.get("max_searches_per_run") or 0)
        return {**rec, "max_searches_per_run": min(int(rec.get("max_searches_per_run") or 0), cap)}

    def _search_available(self) -> bool:
        settings = getattr(self.router, "settings", None)
        allowed = bool(settings is not None and hasattr(settings, "research_search_allowed")
                       and settings.research_search_allowed(self.workspace_id))
        return (bool(self.search_config.get("enabled")) and allowed and bool(getattr(self.read_now, "enabled", False))
                and self.search_adapter is not None and self.search_adapter.configured())

    def set_standing_consent(self, grant: Any) -> tuple[Optional[str], dict]:
        """The person's explicit Settings action only. (error_code or None, status view)."""
        if not isinstance(grant, bool):
            return "STANDING_CONSENT_NOT_BOOLEAN", self.search_status()
        settings = self.router.settings
        if not grant:
            settings.set_standing_consent(workspace_id=self.workspace_id, receipt=None)  # revoking always works
            return None, self.search_status()
        st = self.search_status()
        if not st["available"]:
            why = ("SEARCH_DISABLED" if not st["enabled"] else "WORKSPACE_NOT_PERMITTED" if not st["workspace_allowed"]
                   else "READING_DISABLED" if not st["reading_enabled"] else "NOT_CONFIGURED")
            return why, st
        settings.set_standing_consent(workspace_id=self.workspace_id, receipt={
            "granted_at": search_mod._now().isoformat(timespec="seconds"), "provider": st["provider"],
            "egress_host": st["egress_host"], "max_searches_per_run": st["max_searches_per_run"]})
        return None, self.search_status()

    def _search_gate(self, coord: Any, raw: Any, request: SaiRequest) -> None:
        """Turn a per-run grant into a consent receipt, or record why not. Fail closed."""
        s = coord.run["search"]
        if raw is None:
            return
        s["requested"] = True
        st = self.search_status()
        why = ("SEARCH_DISABLED" if not st["enabled"] else "WORKSPACE_NOT_PERMITTED" if not st["workspace_allowed"]
               else "READING_DISABLED" if not st["reading_enabled"] else "NOT_CONFIGURED" if not st["key_configured"]
               else None)
        consent = None if why else search_mod.consent_from_request(
            raw, config=self.search_config, research_run_id=coord.run["research_run_id"],
            client_turn_id=str(coord.run.get("client_turn_id") or ""), scope=request.input or "")
        if why is None and consent is None:
            why = "CONSENT_INVALID"
        if (self.search_adapter.provider, self.search_adapter.egress_host) != (
                self.search_config["provider"], self.search_config["egress_host"]):
            consent, why = None, why or "CONSENT_INVALID"
        s["refused"] = why
        if consent is not None:
            from dataclasses import asdict

            s["consent"] = {k: v for k, v in asdict(consent).items() if k != "scope"}
            coord.search_consent = consent
        coord.save()

    def _private_search_texts(self, request: SaiRequest, file_reads: list) -> list[str]:
        """Everything a query term must NOT come from (unless the person wrote it now)."""
        texts: list[str] = []
        try:
            texts += [f"{i.title} {i.content}" for i in self.personal_context.list_active(workspace_id=self.workspace_id)]
        except Exception:  # noqa: BLE001
            pass
        try:
            texts += [f"{m.title} {m.content}" for m in self.memory.list_recent(500, workspace_id=self.workspace_id)]
        except Exception:  # noqa: BLE001
            pass
        try:
            names = []
            for b in self.knowledge.list_bundles():
                stack = [b.model_dump()]
                while stack:
                    cur = stack.pop()
                    if isinstance(cur, dict):
                        for k, v in cur.items():
                            if k in ("title", "name", "canonical_name", "label") and isinstance(v, str):
                                names.append(v)
                            elif k == "aliases" and isinstance(v, list):
                                names += [str(x) for x in v]
                            elif isinstance(v, (dict, list)):
                                stack.append(v)
                    elif isinstance(cur, list):
                        stack.extend(cur)
            texts += names
        except Exception:  # noqa: BLE001
            pass
        if self.growth is not None:
            try:
                texts += [c.title for c in self.growth.candidates.list(owner=self.growth.ref, limit=2000)]
            except Exception:  # noqa: BLE001
                pass
        texts += [str(r.get("request") or "") for r in self.research.store.list(workspace_id=self.workspace_id, limit=500)
                  if r.get("client_turn_id") != (request.metadata or {}).get("_client_turn_id")]
        for fr in file_reads:
            snap = getattr(fr, "snapshot", None)
            if snap is not None:
                texts.append(f"{getattr(snap, 'text', '')} {getattr(snap, 'description', '')}")
        return texts

    def _research_search(self, coord: Any, run: SaiRun, request: SaiRequest, file_reads: list) -> list:
        """Run the consented searches. Returns TRANSIENT (url, audit_row) leads."""
        s = coord.run["search"]
        consent = coord.search_consent
        if consent is None or not coord.planned_queries or not coord.enter("SEARCHING"):
            return []

        def stop() -> Optional[str]:
            try:
                coord.check()
                return None
            except research_mod.Stop as exc:
                coord.stop_reason = exc.reason
                return exc.reason

        def invoke(fn: Callable[[], Any]) -> Any:
            try:
                return coord.bounded("search", fn)
            except research_mod.Stop:
                raise search_mod.Abandoned() from None

        denied = search_mod.private_terms(self._private_search_texts(request, file_reads), request.input or "")
        session = search_mod.SearchSession(consent=consent, budget=self.search_budget, stop=stop, invoke=invoke,
                                           audit=s["audit"], denied_terms=denied)
        rid = coord.run["research_run_id"]
        # 1) deterministic Gateway first, so nothing private reaches even the grounding check
        candidates = []
        for query, origin in coord.planned_queries:
            out, why = search_mod.check_query(query, origin, denied_terms=denied, question=request.input or "")
            if out is None:
                session.refuse(origin, f"GATEWAY_{why}")
                self._research_emit(run, RuntimeEventType.RESEARCH_SEARCH_REFUSED, research_run_id=rid,
                                    reason=f"GATEWAY_{why}")
            else:
                candidates.append((out, origin))
        # 2) NORMALIZED / RESEARCH_DERIVED must pass an independent grounding check (fail closed)
        need = [i for i, (_, o) in enumerate(candidates) if o != "USER_ORIGIN"]
        if need:
            verdicts = self._search_grounding(coord, request.input or "", [candidates[i][0] for i in need])
            drop = {i for k, i in enumerate(need) if verdicts is None or not verdicts[k]}
            for i in sorted(drop):
                reason = "GATEWAY_UNGROUNDED" if verdicts is not None else "GATEWAY_UNVERIFIED"
                session.refuse(candidates[i][1], reason)
                self._research_emit(run, RuntimeEventType.RESEARCH_SEARCH_REFUSED, research_run_id=rid, reason=reason)
            candidates = [c for i, c in enumerate(candidates) if i not in drop]
        leads: list = []
        for query, origin in candidates:
            try:
                got, why = session.search(self.search_adapter, query, origin)
            except search_mod.Abandoned:
                # the request WAS sent; Sai stopped waiting (ABANDONED_NOT_TERMINATED)
                coord.stop_reason = "TIME_BUDGET"
                s["calls"] = coord.run["usage"]["search_calls"] = session.calls
                s["cost"] = round(sum(r.get("cost") or 0 for r in s["audit"]), 6)
                s["unit"] = self.search_budget.unit
                self._research_emit(run, RuntimeEventType.RESEARCH_SEARCH_FAILED, research_run_id=rid,
                                    provider=consent.provider, reason="ABANDONED")
                coord.save()
                break
            s["calls"] = coord.run["usage"]["search_calls"] = session.calls
            s["cost"] = round(sum(r.get("cost") or 0 for r in s["audit"]), 6)
            s["unit"] = self.search_budget.unit
            if why is None:
                row = s["audit"][-1]
                leads += [(lead.url, row) for lead in got]
                self._research_emit(run, RuntimeEventType.RESEARCH_SEARCH_COMPLETED, research_run_id=rid,
                                    provider=consent.provider, leads=len(got))
            elif why == "PROVIDER_FAILURE":
                coord.fail("SEARCH_FAILURE", "a web search failed")
                self._research_emit(run, RuntimeEventType.RESEARCH_SEARCH_FAILED, research_run_id=rid,
                                    provider=consent.provider, reason="PROVIDER_ERROR")
            else:
                self._research_emit(run, RuntimeEventType.RESEARCH_SEARCH_REFUSED, research_run_id=rid, reason=why)
                if why == "MONTHLY_BUDGET":
                    s["refused"] = why
                if not why.startswith("GATEWAY_"):
                    break  # cancel, deadline, run cap or budget: no further search
            coord.save()
        return leads

    def _search_grounding(self, coord: Any, question: str, queries: list[str]) -> Optional[list[bool]]:
        """One model call that sees only the question and the candidate queries.
        Any failure, stop or malformed answer returns None: the caller refuses."""
        if coord.stop_reason in research_mod.HARD_STOPS:
            return None
        prompt = "QUESTION:\n" + question + "\n\nCANDIDATE QUERIES:\n" + "\n".join(
            f"Q{i + 1}: {q}" for i, q in enumerate(queries))
        try:
            data = coord.call("query_check", research_mod.QUERY_CHECK_SYSTEM, prompt, structured=True, max_tokens=300)
        except research_mod.Stop as stop:
            coord.stop_reason = stop.reason
            return None
        return research_mod.parse_verdicts(data, len(queries))

    def _research_leads(self, coord: Any, run: SaiRun, leads: list, room: int, seen: set, out: list) -> None:
        """Search leads fill the link slots the person's own links left. A lead is
        persisted ONLY as the Source Sai fetched itself; one that is skipped or
        fails leaves no URL behind (Brave terms: results are transient)."""
        from sai.runtime.read_now import link_key

        s = coord.run["search"]
        rid = coord.run["research_run_id"]
        for url, row in leads:
            key = link_key(url)
            if key in seen:
                continue
            seen.add(key)
            if room <= 0 or link_kind(url) != "web" or coord.stop_reason in research_mod.HARD_STOPS:
                s["skipped_leads"] += 1  # no fetch: YouTube leads would mean model transcription
                continue
            try:
                coord.check()
            except research_mod.Stop as stop:
                coord.stop_reason = stop.reason
                s["skipped_leads"] += 1
                continue
            room -= 1
            self._research_emit(run, RuntimeEventType.RESEARCH_SOURCE_ACQUIRE_STARTED, research_run_id=rid,
                                via="search")
            try:
                src = coord.bounded("fetch", lambda u=url: self.read_now.read(
                    u, run_id=run.run_id, workspace_id=self.workspace_id, record_failures=False))
            except research_mod.Stop as stop:
                coord.stop_reason = stop.reason
                src = None
            if src is None or src.status == "FAILED":
                s["unfetched_leads"] += 1
                self._research_emit(run, RuntimeEventType.RESEARCH_SOURCE_ACQUIRE_FAILED, research_run_id=rid,
                                    via="search", failure_code=getattr(src, "failure_code", None) or "TIME_BUDGET")
                continue
            final = src.final_url or src.url
            self._research_record(coord, url=final, host=_host_of(final), acquisition_mode="SEARCH_DISCOVERY",
                                  state="ACQUIRED_CURRENT_RUN", kind=src.kind, title=src.title, source_ref=src.ref,
                                  authority=src.authority, content_hash=src.content_hash, fetched_at=src.fetched_at,
                                  included_at=research_mod._now(), read_status=src.status)
            row["source_refs"].append(src.ref or src.content_hash)
            out.append(src)
            self._research_emit(run, RuntimeEventType.RESEARCH_SOURCE_ACQUIRE_COMPLETED, research_run_id=rid,
                                via="search", host=_host_of(final), read_status=src.status)
            coord.save()

    def _research_reinclude(self, item: dict) -> Optional[tuple[dict, str]]:
        """I2: an earlier run's source, re-registered in THIS run from its immutable
        content-addressed snapshot — same stored material, not freshly verified."""
        rid, content_hash = item.get("research_run_id"), item.get("content_hash")
        old = self.research.store.get(rid) if isinstance(rid, str) else None
        if not old or old.get("workspace_id") != self.workspace_id or not isinstance(content_hash, str):
            return None
        src = next((s for s in old.get("sources") or []
                    if s.get("content_hash") == content_hash and s.get("state") == "ACQUIRED_CURRENT_RUN"), None)
        text = self.read_now.store.text_for(content_hash) if src else None
        return (src, text) if src and text else None

    def _research_ledger(self, coord: Any, run: SaiRun, assembled: Any, read_sources: list) -> None:
        from sai.cognition.grounding import SourceMaterial, bounded_materials

        rec = coord.run
        catalog = list(run.citation_catalog or [])
        now = research_mod._now()
        by_hash = {s.get("content_hash"): s for s in rec["sources"] if s.get("content_hash")}
        included: dict[str, str] = {}
        for entry in catalog:
            if entry.get("excerpt"):
                continue  # ADR-064: a highlight is never a research source
            cite = entry["cite_id"]
            src = by_hash.get(entry.get("content_hash")) if entry.get("read_now") else None
            if src is None:
                mode = "WORKSPACE_KNOWLEDGE" if entry.get("source_type") != "ATTACHMENT" and not entry.get(
                    "attachment") else "ATTACHMENT"
                src = self._research_record(coord, state="ACQUIRED_CURRENT_RUN", acquisition_mode=mode,
                                            title=entry.get("title"), source_ref=entry.get("source_ref"),
                                            authority=entry.get("authority"), included_at=now)
            src["cite_id"] = cite
            src["verification_state"] = entry.get("verification_state")
            src["group"] = research_mod.independence_group(entry)
            rec["citations"][cite] = src["index"]
            included[cite] = src.get("included_at") or now
        for ref in getattr(assembled, "candidates_used", None) or []:
            cand = self.growth.candidates.get(ref.get("id")) if self.growth is not None else None
            if cand is not None:
                # B4: its own trust class and governance status; never a cite id,
                # never its revised_from quote or page (lineage, not support).
                trust = research_mod.candidate_trust(cand)
                self._research_record(
                    coord, acquisition_mode="CANDIDATE_RECALL", title=cand.title, candidate_id=cand.id,
                    trust=trust, candidate_status=getattr(cand.status, "value", cand.status),
                    state="UNVERIFIED_LEGACY" if trust == "UNVERIFIED_LEGACY" else "HISTORICAL_REFERENCE")
        failures = [s for s in rec["sources"] if s["state"] in ("FAILED", "UNSUPPORTED")]
        srch = rec["search"]
        searched = bool(srch.get("consent")) and srch.get("calls", 0) > 0
        blocked = bool(srch.get("consent")) and not srch.get("calls") and any(
            r.get("status") == "REFUSED" for r in srch.get("audit") or [])
        limits = ["SEARCH_LEADS_ONLY" if searched else
                  "SEARCH_NOT_AVAILABLE" if srch.get("requested") and srch.get("refused") else
                  "SEARCH_QUERIES_BLOCKED" if blocked else "NO_SEARCH"]
        if any(r.get("status") in ("ERROR", "ABANDONED") for r in srch.get("audit") or []):
            limits.append("SEARCH_FAILED")
        if any(s.get("failure_code") == "UNSUPPORTED_CONTENT_TYPE" or str(s.get("url") or "").lower().endswith(".pdf")
               for s in failures):
            limits.append("PDF_UNSUPPORTED")
        if any(s.get("acquisition_mode") == "CACHE_REINCLUSION" and s["state"] == "ACQUIRED_CURRENT_RUN"
               for s in rec["sources"]):
            limits.append("CACHE_REINCLUDED")
        rec["limitations"] = limits
        if catalog and coord.enter("ANALYZING"):
            self._research_emit(run, RuntimeEventType.RESEARCH_EVIDENCE_STARTED, research_run_id=rec["research_run_id"],
                                sources=len(catalog))
            texts = {s.content_hash: s.text for s in read_sources if getattr(s, "content_hash", None)}
            materials = bounded_materials([
                SourceMaterial(id=e["cite_id"], ref=str(e.get("source_ref") or e["cite_id"]),
                               title=str(e.get("title") or ""), authority=str(e.get("authority") or "UNKNOWN"),
                               kind="web" if e.get("read_now") else "workspace",
                               text=(texts.get(e.get("content_hash")) if e.get("read_now") else None)
                               or str(e.get("snippet") or ""))
                for e in catalog])
            plan = rec.get("plan") or {}
            prompt = ("RESEARCH QUESTION: " + str(plan.get("research_question") or "") +
                      "\nCLAIMS TO EXAMINE: " + "; ".join(plan.get("claims_to_examine") or []) +
                      "\n\nSOURCE MATERIAL:\n" + "\n\n".join(
                          f"[{m.id}] {m.title} (authority={m.authority})\n<<<{m.id}\n{m.text}\n{m.id}>>>"
                          for m in materials))
            data, analysed = None, False
            try:
                data = coord.call("ledger", research_mod.LEDGER_SYSTEM, prompt, structured=True, max_tokens=1800)
                analysed = True
                if data is None:
                    coord.fail("MODEL_FAILURE", "ledger: the model gave no usable ledger")
            except research_mod.Stop as stop:
                coord.stop_reason = stop.reason
            rows, claims = research_mod.evaluate_ledger(data, catalog, materials, included)
            rec["ledger"], rec["claims"] = rows, claims
            for r in rows:
                if r.get("quote_found"):
                    self.reflex.evidence(r["claim_text"], r["quote"], r["relation"], run_id=run.run_id)
            if analysed:
                self._research_emit(run, RuntimeEventType.RESEARCH_LEDGER_COMPLETED,
                                    research_run_id=rec["research_run_id"], entries=len(rows), claims=len(claims))
        block = research_mod.ledger_block(rec["claims"], [{"host": s.get("host"), "url": s.get("url"),
                                                          "failure_code": s.get("failure_code")} for s in failures],
                                          limits)
        marker = "\n\nUSER: "
        cut = assembled.prompt.rfind(marker)
        assembled.prompt = (assembled.prompt[:cut] + "\n\n" + block + assembled.prompt[cut:]) if cut >= 0 else (
            assembled.prompt + "\n\n" + block)
        assembled.system = assembled.system + "\n\n" + (
            research_mod.SYNTHESIS_RULES_SEARCH if searched else research_mod.SYNTHESIS_RULES)
        coord.save()

    def _research_answer(self, coord: Any, request: SaiRequest, generate: Any) -> ModelResponse:
        """Synthesis only while the deadline, the call budget and no cancel allow
        it; otherwise (or when the call outlives the deadline) a deterministic,
        explicitly incomplete answer in the request's language."""
        if (coord.stop_reason not in research_mod.HARD_STOPS
                and coord.run["usage"]["model_calls"] >= research_mod.BUDGET["max_model_calls"]):
            coord.stop_reason = "MODEL_CALL_LIMIT"
        if coord.enter("SYNTHESIZING"):
            coord.emit(RuntimeEventType.RESEARCH_SYNTHESIS_STARTED, research_run_id=coord.run["research_run_id"])
            try:
                resp = coord.model("answer", generate)
                coord.synthesized = True
                return resp
            except research_mod.Stop as stop:
                coord.stop_reason = stop.reason
        text = research_mod.early_answer_text(coord.run, coord.stop_reason,
                                              research_mod.answer_is_zh(request.input or ""))
        return ModelResponse(text=text, provider="sai-research", model=None)

    def _research_finish(self, coord: Any, request: SaiRequest, model_resp: ModelResponse) -> None:
        rec = coord.run
        synthesized = coord.synthesized
        if coord.abandoned and "INFLIGHT_ABANDONED" not in rec["limitations"]:
            rec["limitations"].append("INFLIGHT_ABANDONED")
        stop = coord.stop_reason
        if stop == "CANCELLED":
            terminal = "CANCELLED"
            rec["cancellation_outcome"] = "HONORED_BETWEEN_STAGES"
        elif stop == "TIME_BUDGET":
            terminal = "TIMED_OUT"
        elif synthesized and (model_resp.status != "ok" or model_resp.error):
            terminal, stop = "FAILED", "MODEL_FAILURE"
        elif stop:
            terminal = "PARTIAL"
        else:
            terminal, stop = "COMPLETED", "COMPLETED"
        rec["stop_reason"] = stop
        rec["state"] = terminal
        rec["terminal_at"] = research_mod._now()
        if model_resp.status == "ok" and not model_resp.error:
            # a deterministic answer already says why it stopped
            model_resp.text = (model_resp.text or "") + research_mod.limitation_footer(
                rec, research_mod.answer_is_zh(request.input or ""), include_stop=synthesized)
        event = {"COMPLETED": RuntimeEventType.RESEARCH_COMPLETED, "PARTIAL": RuntimeEventType.RESEARCH_PARTIAL,
                  "CANCELLED": RuntimeEventType.RESEARCH_CANCELLED, "TIMED_OUT": RuntimeEventType.RESEARCH_TIMED_OUT,
                  "FAILED": RuntimeEventType.RESEARCH_FAILED}[terminal]
        self.events.emit(run_id=rec["sai_run_id"], event_type=event, request_id=None, status="ok",
                         entity_ref=EntityRef(type="core_module", id="research"),
                         safe_metadata={"research_run_id": rec["research_run_id"], "stop_reason": stop,
                                        "workspace_id": self.workspace_id},
                         source="sai.runtime.SaiCore")
        coord.save()

    def _research_summary(self, coord: Any, response: SaiResponse) -> dict:
        rec = coord.run
        rec["citations_used"] = [c.get("cite_id") for c in response.metadata.get("citations") or [] if c.get("cite_id")]
        coord.save()
        return research_summary(rec)

    def research_cancel(self, *, client_turn_id: Optional[str] = None,
                        research_run_id: Optional[str] = None) -> Optional[dict]:
        """Cooperative and idempotent. A terminal run is returned unchanged."""
        store = self.research.store
        rec = (store.get(research_run_id) if research_run_id
               else store.by_turn(workspace_id=self.workspace_id, client_turn_id=client_turn_id or ""))
        if rec is None or rec.get("workspace_id") != self.workspace_id:
            return None
        before = rec.get("cancellation_requested_at")
        rec = store.request_cancel(rec["research_run_id"]) or rec
        if not before and rec.get("cancellation_requested_at") and rec.get("sai_run_id"):
            self.events.emit(run_id=rec["sai_run_id"], event_type=RuntimeEventType.RESEARCH_CANCEL_REQUESTED,
                             request_id=None, status="ok", entity_ref=EntityRef(type="core_module", id="research"),
                             safe_metadata={"research_run_id": rec["research_run_id"],
                                            "workspace_id": self.workspace_id},
                             source="sai.runtime.SaiCore")
        return rec

    def research_claim_preview(self, research_run_id: str, claim_index: int,
                               wording: Optional[str] = None) -> Optional[dict]:
        """LIVING-004D: what proposing this claim as Knowledge would mean — read-only.

        Everything trusted is derived here from the server-side ResearchRun
        record, never from the client (which sends only the wording): run
        eligibility, which current-run sources count as evidence, the search
        consent that applied. research_claim_propose saves (OQ-028 / ADR-057).
        A materially edited wording is the person's own statement
        (USER_STATEMENT); the checked quote and sources stay as lineage
        (revised_from), never as support for the new words. Confirming would
        mean the person adopted it — never external verification."""
        from sai.cognition.candidates import claim_text_key

        rec = self.research.store.get(research_run_id)
        if rec is None or rec.get("workspace_id") != self.workspace_id:
            return None
        claims = rec.get("claims") or []
        if isinstance(claim_index, bool) or not isinstance(claim_index, int) or not 0 <= claim_index < len(claims):
            return None
        c = claims[claim_index]
        search = rec.get("search") or {}
        consent = search.get("consent") if search.get("calls") else "NOT_APPLICABLE"
        reasons = []
        # v0.1: only a cleanly COMPLETED, finalized run; anything else fails closed
        # (PARTIAL / CANCELLED / FAILED / TIMED_OUT / running / ambiguous / a sent
        # search without its consent receipt).
        if (rec.get("state") != "COMPLETED" or rec.get("stop_reason") != "COMPLETED"
                or not rec.get("terminal_at") or not consent):
            reasons.append("RUN_NOT_ELIGIBLE")
        sources: dict[str, dict] = {}

        def eligible(rows: Any) -> list[dict]:
            out = []
            for e in rows or []:
                src = _claim_source(rec, e.get("cite_id")) if e.get("quote_found") else None
                if src is not None:
                    sources.setdefault(src["cite_id"], src)
                    out.append(e)
            return out

        supporting = eligible(c.get("supporting"))
        challenging, context = eligible(c.get("challenging")), eligible(c.get("context"))
        if not supporting:
            reasons.append("NO_ELIGIBLE_EVIDENCE")
        text = " ".join(str(wording).split())[:300] if isinstance(wording, str) and wording.strip() else c["claim"]
        edited = claim_text_key(text) != claim_text_key(c["claim"])
        ordered = sorted(sources.values(), key=lambda x: rec["citations"][x["cite_id"]])
        refs = [s["source_ref"] or s["content_hash"] for s in ordered]
        support = supporting[0]["quote"] if supporting else None
        if edited:
            provenance = {"origin": "USER_STATEMENT", "research_run_id": research_run_id,
                          "revised_from": {"claim": c["claim"], "support": support, "source_refs": refs}}
        else:
            provenance = {"origin": "SOURCE_GROUNDED" if supporting else "MODEL_INFERENCE",
                          "research_run_id": research_run_id, "support": support, "source_refs": refs}
        existing = (self.growth.find_claim(self.workspace_id, research_run_id, claim_index, text)
                    if self.growth is not None else None)
        can_save = not reasons and self.growth is not None
        return {
            "research_run_id": research_run_id, "claim_index": claim_index, "claim": c["claim"],
            "wording": text, "edited": edited, "status": c.get("status"),
            "evidence_scope": "ORIGINAL_CLAIM_ONLY" if edited else "CURRENT_WORDING",
            "supporting": supporting, "challenging": challenging, "context": context, "sources": ordered,
            "limitations": c.get("limitations") or [], "unresolved": c.get("unresolved") or [],
            "relation_origin": "MODEL_DERIVED", "external_verification": "NOT_PERFORMED",
            "confirmation_means": "USER_ADOPTION", "consent": {"search": consent or "NOT_APPLICABLE",
                                                               "knowledge_write": "EXPLICIT_USER_PROPOSAL"},
            "provenance": provenance, "would_be": {"kind": "CLAIM", "status": "CANDIDATE"},
            "eligible": not reasons, "reasons": reasons, "can_save": can_save,
            "save_blocked": None if can_save or reasons else "KNOWLEDGE_UNAVAILABLE",
            "proposed_candidate_id": existing.id if existing is not None else None,
        }

    def research_claim_propose(self, research_run_id: str, claim_index: int,
                               wording: Optional[str] = None) -> Optional[dict]:
        """LIVING-004D / OQ-028: save the previewed claim as a CLAIM Knowledge
        Candidate — only for the person's explicit action on the allowed-origin
        local seam (the same authority KNOWLEDGE-GOV-001 confirm/revise use; the
        actor is assigned here, never taken from the request). None when the
        run/claim is not this Workspace's; ValueError(reason) when not eligible."""
        p = self.research_claim_preview(research_run_id, claim_index, wording)
        if p is None:
            return None
        if p["reasons"]:
            raise ValueError(p["reasons"][0])
        if self.growth is None or not self.growth.ref.matches(UniverseRef.for_workspace(self.workspace_id)):
            raise ValueError("KNOWLEDGE_UNAVAILABLE")
        return self.growth.propose_claim(p, workspace_id=self.workspace_id)

    def _read_now(self, run: SaiRun, request: SaiRequest) -> list:
        """RUNTIME-CHAT-002: fetch the link(s) the user asked Sai to read.

        Events are emitted only around a real fetch attempt, so the runtime
        circuit lights "source reading" exactly when the network was touched
        — a link merely mentioned emits nothing. Safe metadata only: host,
        kind, status, sizes, timings; never the page text.
        """
        if self.read_now is None:
            return []
        intent = self.read_now.detect(request.input or "")
        if not intent.should_read:
            return []
        sources = []
        for url in intent.urls:
            kind = link_kind(url)
            ref = EntityRef(type="source", id=f"read.{kind}")
            self._emit_event(
                run,
                RuntimeEventType.SOURCE_READ_STARTED,
                status="ok",
                entity_ref=ref,
                kind=kind,
                intent=intent.reason,
            )
            source = self.read_now.read(url, run_id=run.run_id, workspace_id=self.workspace_id)
            failed = source.status == "FAILED"
            self._emit_event(
                run,
                RuntimeEventType.SOURCE_READ_FAILED if failed else RuntimeEventType.SOURCE_READ_COMPLETED,
                status="error" if failed else "ok",
                entity_ref=ref,
                kind=source.kind,
                host=source.host,
                read_status=source.status,
                failure_code=source.failure_code,
                chars=len(source.text),
                truncated=source.truncated,
                transcript=bool(source.transcript),
                authority=source.authority,
                elapsed_ms=source.elapsed_ms,
            )
            sources.append(source)
        return sources

    def _read_attachments(self, run: SaiRun, request: SaiRequest) -> list:
        """RUNTIME-CHAT-003B: the attachments on this message, as sources.

        Each id is resolved again here (scope, state), whoever called. Text
        comes from the snapshot cache when these bytes were already
        extracted; otherwise it is extracted now, and only then are
        source.extract.* emitted — the circuit never shows work that did not
        run in this turn. Events carry kind, status, sizes and timing; never
        a file name or any of its text.
        """
        reads = []
        for summary in (request.metadata or {}).get("attachments") or []:
            try:
                rec = self.attachments.resolve(summary.get("attachment_id"), self.workspace_id)
            except AttachmentError as exc:
                reads.append(file_reading.unavailable(summary, exc.code))
                continue
            if not self.attachments.readable(rec):
                reads.append(file_reading.file_read(rec, None, reused=False, image=True))
                continue
            snap = self.attachments.cached_snapshot(rec)
            reused = snap is not None
            if snap is None and self.attachments.is_image(rec):
                reads.append(self._read_image(run, rec, request))
                continue
            if snap is None:
                ref = EntityRef(type="source", id=f"extract.{rec.kind}")
                self._emit_event(run, RuntimeEventType.SOURCE_EXTRACT_STARTED, status="ok", entity_ref=ref,
                                 kind=rec.kind, size=rec.size)
                snap = self.attachments.extract(rec)
                ok = snap.status == "READY"
                self._emit_event(
                    run,
                    RuntimeEventType.SOURCE_EXTRACT_COMPLETED if ok else RuntimeEventType.SOURCE_EXTRACT_FAILED,
                    status="ok" if ok else "error",
                    entity_ref=ref,
                    kind=rec.kind,
                    extract_status=snap.status,
                    failure_code=snap.failure_code,
                    method=snap.method,
                    chars=len(snap.text),
                    page_count=snap.page_count,
                    truncated=snap.truncated,
                    elapsed_ms=snap.elapsed_ms,
                )
            reads.append(file_reading.file_read(rec, snap, reused=reused))
        return reads

    def _read_image(self, run: SaiRun, rec: Any, request: SaiRequest) -> Any:
        """RUNTIME-CHAT-003C: send one image to the declared vision route.
        No eligible route -> an honest unread image, and no event (nothing
        ran). Events name the provider, model and egress host that received
        the image — never its bytes, EXIF or a path."""
        egress = self.attachments.vision.disclosure()
        if egress is None:
            return file_reading.file_read(rec, None, reused=False, failure="VISION_PROVIDER_UNAVAILABLE")
        # RUNTIME-CHAT-003D: the image leaves this machine only for a route the
        # person approved for this message (provider + model + host). No
        # approval, or one for a route that has since changed: nothing is
        # sent, nothing runs, no event.
        consent = (request.metadata or {}).get("vision_consent")
        approved = self.attachments.vision.approved_routes(self.attachments.vision.eligible(), consent)
        if not approved:
            code = "VISION_ROUTE_CHANGED" if consent else "VISION_CONSENT_REQUIRED"
            return file_reading.file_read(rec, None, reused=False, failure=code)
        egress = approved[0]
        ref = EntityRef(type="source", id=f"vision.{rec.kind}")
        self._emit_event(run, RuntimeEventType.IMAGE_EXTRACT_STARTED, status="ok", entity_ref=ref,
                         kind=rec.kind, size=rec.size, **egress)
        snap = self.attachments.extract(rec, approved=approved)
        ok = snap.status == "READY"
        v = snap.vision or {}
        self._emit_event(
            run,
            RuntimeEventType.IMAGE_EXTRACT_COMPLETED if ok else RuntimeEventType.IMAGE_EXTRACT_FAILED,
            status="ok" if ok else "error",
            entity_ref=ref,
            kind=rec.kind,
            provider=v.get("provider") or egress["provider"],
            model=v.get("model") or egress["model"],
            egress_hosts=sorted({a["egress_host"] for a in v.get("attempts") or [] if a.get("sent")}),
            failure_code=snap.failure_code,
            image_kind=v.get("image_kind"),
            ocr_state=v.get("ocr_state"),
            ocr_chars=len(snap.text),
            description_chars=len(snap.description),
            sanitized_bytes=(v.get("sanitized") or {}).get("bytes"),
            elapsed_ms=snap.elapsed_ms,
        )
        return file_reading.file_read(rec, snap, reused=False)

    def _finalize(
        self,
        request: SaiRequest,
        run: SaiRun,
        model_resp: ModelResponse,
        started: float,
        owning_session: Optional[ConversationSession] = None,
        relate: Optional[dict[str, Any]] = None,
    ) -> SaiResponse:
        meta = dict(model_resp.metadata or {})
        preferred = meta.get("preferred_provider")
        final = model_resp.provider
        degraded = bool(meta.get("degraded")) or bool(model_resp.mock)
        development_fallback = False
        warnings: list[str] = []

        if model_resp.mock or final in DEV_FALLBACK_PROVIDERS:
            development_fallback = True
            degraded = True
            warnings.append(
                "Development fallback active — mock output is not a real cloud model answer."
            )

        if preferred and preferred in CLOUD_PROVIDERS and final in DEV_FALLBACK_PROVIDERS:
            degraded = True
            warnings.append(
                "Configured cloud providers are currently unavailable; using development fallback."
            )

        if model_resp.status != "ok" or model_resp.error:
            # #25: the development rescue must respect the same provider pin
            # as the router, including the implicit mock pin from prefer_mock.
            provider_pinned = not self.allow_fallback and bool(request.metadata.get("provider") or self.prefer_mock)
            if self.development_mode and not provider_pinned and final not in DEV_FALLBACK_PROVIDERS:
                mock = self.router.providers.get("mock")
                if mock is not None:
                    # Emit explicit fallback attempt
                    self._emit_event(
                        run,
                        RuntimeEventType.MODEL_PROVIDER_SELECTED,
                        status="ok",
                        entity_ref=EntityRef(type="model_provider", id="provider.mock"),
                        provider="mock",
                        model="mock-v0",
                        development_fallback=True,
                        capability=run.selected_capability,
                    )
                    self._emit_event(
                        run,
                        RuntimeEventType.MODEL_REQUEST_STARTED,
                        status="ok",
                        entity_ref=EntityRef(type="model_provider", id="provider.mock"),
                        provider="mock",
                        development_fallback=True,
                    )
                    model_resp = mock.generate_request(
                        ModelRequest(
                            prompt=request.input,
                            system="You are Sai (development mock).",
                            capability=run.selected_capability or "GENERAL",
                            max_tokens=256,
                        )
                    )
                    preferred = preferred or final
                    final = "mock"
                    development_fallback = True
                    degraded = True
                    warnings.append(
                        "Configured cloud providers are currently unavailable; "
                        "using development fallback."
                    )
                    # The router's account of why every real route failed
                    # survives the hop to mock (RUNTIME-SETTINGS-002) — it is
                    # the only thing that explains a mock answer.
                    carried = {
                        k: meta[k]
                        for k in ("attempts", "attempted_providers", "failure_code", "failed_provider")
                        if k in meta
                    }
                    meta = {**dict(model_resp.metadata or {}), **carried}
                    meta["preferred_provider"] = preferred
                    meta["final_provider"] = "mock"
                    meta["degraded"] = True
                    meta["development_fallback"] = True
                    model_resp.metadata = meta
                    self._emit_event(
                        run,
                        RuntimeEventType.MODEL_REQUEST_COMPLETED,
                        status="ok",
                        entity_ref=EntityRef(type="model_provider", id="provider.mock"),
                        provider="mock",
                        model=model_resp.model,
                        development_fallback=True,
                    )

        run.preferred_provider = preferred or final
        run.selected_provider = model_resp.provider
        run.selected_model = model_resp.model
        run.degraded = degraded
        run.development_fallback = development_fallback
        run.warnings = list(warnings)
        run.timing_ms = (time.perf_counter() - started) * 1000
        run.completed_at = _utcnow()
        run.metadata = scrub_secrets(
            {
                "router_metadata": meta,
                "attempted_providers": meta.get("attempted_providers"),
                "attempts": meta.get("attempts"),
                "failure_code": meta.get("failure_code"),
                "failed_provider": meta.get("failed_provider"),
                "mock": bool(model_resp.mock),
                **({"model_switches": meta["model_switches"]} if meta.get("model_switches") else {}),
            }
        )

        if model_resp.status != "ok" and not development_fallback:
            run.status = RuntimeState.ERROR.value
            if model_resp.error:
                run.errors.append(model_resp.error)
            self._emit_event(
                run,
                RuntimeEventType.CORE_RUN_FAILED,
                status="error",
                entity_ref=EntityRef(type="core_module", id="core.sai"),
                provider=model_resp.provider,
                model=model_resp.model,
                error_code=model_resp.error_code,
                error=model_resp.error,
            )
            self._emit_state(RuntimeState.ERROR, run_id=run.run_id)
            return SaiResponse(
                run_id=run.run_id,
                text="",
                status="error",
                provider=model_resp.provider,
                model=model_resp.model,
                capability=run.selected_capability,
                degraded=True,
                development_fallback=False,
                errors=list(run.errors),
                warnings=warnings,
                metadata=scrub_secrets(
                    {
                        "error_code": model_resp.error_code,
                        "personal_context_used": run.personal_context_used,
                        "knowledge_basis": run.knowledge_basis,
                        "memory_used": run.memory_used,
                        "candidates_used": run.candidates_used,
                    }
                ),
                run=run,
            )

        self._emit_state(RuntimeState.RESPONDING, provider=model_resp.provider)
        run.state_trace.append(RuntimeState.RESPONDING.value)
        self._emit_event(
            run,
            RuntimeEventType.CORE_RESPONSE_STARTED,
            status="ok",
            entity_ref=EntityRef(type="core_module", id="core.sai"),
            provider=model_resp.provider,
            model=model_resp.model,
            development_fallback=development_fallback,
        )

        text = model_resp.text or ""
        # RUNTIME-CHAT-001: provenance stays on knowledge_basis; citations are
        # presentation. Rewrite [S#] → [n], drop fabricated ids, strip leaked
        # [SOURCE | …] so the stored transcript and the UI never show RAG syntax.
        # RUNTIME-CHAT-003B: a PDF page citation must name the page the
        # claim's figures are on (conservative; see repoint_page_citations).
        text, repointed = file_reading.repoint_page_citations(
            text, list(run.citation_catalog or []),
            lambda e: self.attachments.material_for(e, self.workspace_id),
        )
        if repointed:
            warnings.append(
                "re-pointed page citation(s): "
                + ", ".join(f"{m['from']}(p.{m['page_from']})->{m['to']}(p.{m['page_to']})" for m in repointed[:8])
            )
        text, citations, rejected_cites = finalize_citations(
            text, list(run.citation_catalog or [])
        )
        if rejected_cites:
            warnings.append(
                "dropped unknown citation marker(s): " + ", ".join(rejected_cites[:8])
            )

        # Append to the session captured when this run began (F01). Using
        # self.session here would write into whichever thread the user has
        # since opened, leaking one conversation's turns into another.
        session = owning_session if owning_session is not None else self.session
        session.append("user", request.input, run_id=run.run_id)
        session.append("assistant", text, run_id=run.run_id)

        self._emit_event(
            run,
            RuntimeEventType.CORE_RESPONSE_COMPLETED,
            status="ok",
            entity_ref=EntityRef(type="core_module", id="core.sai"),
            provider=model_resp.provider,
            model=model_resp.model,
            response_chars=len(text),
            development_fallback=development_fallback,
            degraded=degraded,
        )

        if degraded:
            self._emit_event(
                run,
                RuntimeEventType.CORE_RUN_DEGRADED,
                status="degraded",
                entity_ref=EntityRef(type="core_module", id="core.sai"),
                provider=model_resp.provider,
                model=model_resp.model,
                development_fallback=development_fallback,
                preferred_provider=run.preferred_provider,
                failure_code=meta.get("failure_code"),
                degraded=True,
            )

        self._emit_event(
            run,
            RuntimeEventType.CORE_RUN_COMPLETED,
            status="degraded" if degraded else "ok",
            entity_ref=EntityRef(type="core_module", id="core.sai"),
            provider=model_resp.provider,
            model=model_resp.model,
            capability=run.selected_capability,
            development_fallback=development_fallback,
            degraded=degraded,
            timing_ms=run.timing_ms,
            **({"answer_then_relate": librarian.summary(relate, relate.get("question_type"))} if relate else {}),
        )

        final_state = RuntimeState.DEGRADED if degraded else RuntimeState.COMPLETED
        run.status = final_state.value
        run.state_trace.append(final_state.value)
        self._emit_state(final_state, run_id=run.run_id, development_fallback=development_fallback)

        # REALUSE-CORR-001: an answer the provider cut off is not a normal
        # completion. The runtime must not present an output-budget
        # termination as a finished reply — the user asked for five sections
        # and got one, with nothing on screen saying so.
        if model_resp.truncated:
            warnings.append(
                "回答因長度限制中止 — the model reached its output budget before finishing."
            )

        status_label = "degraded" if degraded else "ok"
        from sai.runtime.discovery import safe_collect

        _discovery = safe_collect(
            self, request.input or "", list(getattr(run, "knowledge_basis", None) or []),
        )
        return SaiResponse(
            run_id=run.run_id,
            text=text,
            status=status_label,
            provider=model_resp.provider,
            model=model_resp.model,
            capability=run.selected_capability,
            degraded=degraded,
            development_fallback=development_fallback,
            warnings=warnings,
            metadata=scrub_secrets(
                {
                    "preferred_provider": run.preferred_provider,
                    "final_provider": model_resp.provider,
                    "error_code": model_resp.error_code,
                    "latency_ms": model_resp.latency_ms,
                    "usage": model_resp.usage,
                    # Enough to debug a future truncation report without
                    # storing anything the user did not see.
                    "finish_reason": model_resp.finish_reason,
                    "truncated": bool(model_resp.truncated),
                    "max_tokens": request.max_tokens or DEFAULT_MAX_OUTPUT_TOKENS,
                    "development_fallback": development_fallback,
                    "personal_context_used": run.personal_context_used,
                    "knowledge_basis": run.knowledge_basis,
                    "memory_used": run.memory_used,
                    "candidates_used": run.candidates_used,
                    "excerpts_used": run.excerpts_used,
                    "skills_used": run.skills_used,
                    "citations": citations,
                    "read_sources": run.read_sources,
                    "attachment_reads": run.attachment_reads,
                    # RUNTIME-ANSWER-THEN-RELATE-001: the "related to you" layer, kept apart
                    # from `citations` (those are the model's own [S#] in the answer).
                    **({"relate": relate} if relate else {}),
                    # TRIGGERED-DISCOVERY-001: at most two cross-domain hints. No model call.
                    **({"discovery": _discovery} if _discovery else {}),
                    # MODEL-CHAIN-001: {provider, from, to, reason} for each model switch this turn.
                    **({"model_switches": run.metadata["model_switches"]} if run.metadata.get("model_switches") else {}),
                }
            ),
            run=run,
        )

    def safe_status(self) -> dict[str, Any]:
        """Safe runtime status — prefer derivation from RuntimeEvents when available."""
        providers = {}
        for name, p in self.router.providers.items():
            try:
                configured = p.configured() if hasattr(p, "configured") else False
                available = p.available() if hasattr(p, "available") else False
                enabled = p.enabled() if hasattr(p, "enabled") else True
            except Exception:  # noqa: BLE001
                configured, available, enabled = False, False, False
            entry = {
                "enabled": enabled,
                "configured": configured,
                "available": available,
                "model": getattr(p, "model", None),
            }
            if name in CLOUD_PROVIDERS and configured and not available:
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
        """OQ-031: record counts of THIS Workspace only, filtered before counting.
        The shared files' line/file counters span every Workspace, so they are
        omitted; store health is the single `degraded` flag."""
        ws, every = self.workspace_id, 10**9

        def health(stats: dict[str, Any], **counts: Any) -> dict[str, Any]:
            bad = any(int(stats.get(k) or 0) for k in ("skipped_lines", "write_errors", "skipped_files"))
            return {"persistent": bool(stats.get("persistent", True)), "degraded": bad, **counts}

        runs = [r for r in self.events.store.list_run_ids(None) if self._run_visible(r)]
        integrity = [self.events.history_integrity(r)["status"] for r in runs]
        proposals = self.proposals.list_recent(every, workspace_id=ws)
        threads = self.conversations.list_threads(workspace_id=ws, limit=every)
        bundles = self.knowledge.list_bundles(scope_id=ws)
        history = self.events.store.stats()
        return {
            "runtime_history": {
                **health(history, runs_indexed=len(runs)),
                "history_persistence_degraded": bool(history.get("history_persistence_degraded")),
                "integrity_supported": True,
                "incomplete_runs": integrity.count("INCOMPLETE"),
                "unknown_runs": integrity.count("UNKNOWN"),
            },
            "memory_store": health(self.memory.stats(), records=len(self.memory.list_recent(every, workspace_id=ws))),
            "outcomes": health(self.outcomes.stats(), outcomes=len(self.outcomes.list_recent(every, workspace_id=ws))),
            "self_reviews": health(self.reviews.stats(), total=len(self.reviews.list_recent(every, workspace_id=ws))),
            "adjustment_proposals": health(
                self.proposals.stats(), total=len(proposals),
                **{s: sum(1 for p in proposals if p.status.lower() == s)
                   for s in ("proposed", "approved", "rejected", "applied")}),
            "conversations": health(
                self.conversations.stats(), threads=len(threads),
                messages=sum(len(self.conversations.list_messages(t.id, workspace_id=ws)) for t in threads)),
            "personal_context": health(
                self.personal_context.stats(),
                active_items=len(self.personal_context.list_active(workspace_id=ws, limit=every))),
            "workspace_knowledge": health(
                self.knowledge.stats(), bundles=len(bundles), sources=sum(len(b.sources) for b in bundles)),
            "highlights": health(self.excerpts.stats(),
                                 active=len(self.excerpts.list(workspace_id=ws, limit=every))),
            "daily": health(self.daily.stats(), plans=len(self.daily.list_plans(ws)),
                            reviews=len(self.daily.list_reviews(ws))),
            "skills": health(self.skills.stats(), skills=len(self.skills.list(ws))),
            "capture": health(self.capture.stats(), paired=self.capture.pairing(ws) is not None),
        }

    def get_events_for_run(self, run_id: str) -> list[dict[str, Any]]:
        if not self._run_visible(run_id):
            return []
        return [e.to_safe_dict() for e in self.events.get_events_for_run(run_id)]

    def recent_events(self, limit: int = 100) -> list[dict[str, Any]]:
        """The recent feed, this Workspace's runs only — filtered before the limit."""
        return [e.to_safe_dict() for e in self._visible_recent_events()[-limit:]]

    def run_summary(self, run_id: Optional[str] = None) -> dict[str, Any]:
        rid = run_id or (self.last_run.run_id if self.last_run else None)
        if not rid:
            return {}
        if not self._run_visible(rid):
            # A foreign run reads exactly like one that never existed ("" has no events).
            return {**self.events.run_summary(""), "run_id": rid}
        return self.events.run_summary(rid)

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        """Compact, safe summaries of recent runs — history drill-down stays at run_summary()."""
        run_ids = [r for r in self.events.store.list_run_ids(None) if self._run_visible(r)]
        return [self.events.run_summary(r) for r in run_ids[:limit]]

    # --- MVP-004: Outcome capture -> trust-gated Case/Pattern learning -----

    def record_outcome(
        self,
        run_id: str,
        *,
        outcome_type: str,
        feedback: str = "",
        result: Optional[str] = None,
        rating: Optional[float] = None,
        user_confirmed: bool = False,
        metadata: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Persist an Outcome for `run_id`, then attempt trust-gated learning.

        The Outcome is always stored, even when the run's history turns out
        to be untrustworthy — only learning generation (CASE/PATTERN) stops
        in that case (MVP-004 §4/§21).
        """
        self._assert_run_owned(run_id)
        outcome_type = str(outcome_type).strip().upper() or "SUCCESS"
        record = OutcomeRecord(
            run_id=run_id,
            workspace_id=self.workspace_id,
            outcome_type=outcome_type,
            result=result if result is not None else outcome_type,
            feedback=feedback or "",
            rating=rating,
            user_confirmed=bool(user_confirmed),
            metadata=dict(metadata or {}),
        )
        self.outcomes.append(record)  # PersistenceError propagates — caller must not report false success

        history = self.events.history_integrity(run_id)
        trustworthy = history["status"] == "COMPLETE"
        run_summary = self.events.run_summary(run_id) if trustworthy else {}
        try:
            result_payload = learning.generate_learning_from_outcome(
                outcome=record,
                trustworthy=trustworthy,
                history_status=history["status"],
                run_summary=run_summary,
                memory=self.memory,
            )
        except PersistenceError as exc:
            # TRACK-A A9: the outcome is stored; the learning it owes is
            # recorded as pending on the same id, never silently dropped.
            reason = f"learning persistence failed: {type(exc).__name__}"
            try:
                record = self.outcomes.append(replace(record, metadata={**record.metadata, "learning_pending": True}))
            except PersistenceError:
                reason = "outcome stored; pending flag not persisted"  # the same disk — still never a raise
            result_payload = {"learning_status": "PENDING", "reason": reason, "case_id": None, "pattern_id": None}
        return {"outcome": record.to_safe_dict(), **result_payload}

    def get_outcome(self, run_id: str) -> Optional[dict[str, Any]]:
        # Reading across workspaces is a leak too — report as simply absent.
        record = self.outcomes.get_latest_for_run(run_id, workspace_id=self.workspace_id)
        return record.to_safe_dict() if record else None

    def list_outcomes(self, limit: int = 20) -> list[dict[str, Any]]:
        return [o.to_safe_dict() for o in self.outcomes.list_recent(limit, workspace_id=self.workspace_id)]

    def confirm_memory(self, record_id: str, status: str) -> dict[str, Any]:
        """MVP-004 §16 — the only allowed status transition seam. Raises
        KeyError (not found) / ValueError (bad status or kind); caller maps
        those to 404/400."""
        existing = self.memory.get(record_id)
        if existing is None:  # missing and foreign answer before the status is validated
            raise KeyError(record_id)
        self._assert_record_owned(existing, kind=f"memory record {record_id}")
        record = learning.confirm_or_reject_memory(self.memory, record_id, status)
        return record.to_safe_dict()

    # --- PHASE2: persistent conversation transcript -----------------------

    # --- AUDIT-CORR-001 F03: ownership validation --------------------------

    def run_workspace_id(self, run_id: str) -> Optional[str]:
        """Which workspace a run belongs to, or None for a run that predates
        ownership stamping (legacy data must keep loading)."""
        for event in self.events.get_events_for_run(run_id):
            metadata = event.get("safe_metadata") if isinstance(event, dict) else event.safe_metadata
            owner = (metadata or {}).get("workspace_id")
            if owner:
                return str(owner)
        return None

    def _run_exists(self, run_id: str) -> bool:
        """A writable run has events: they carry its owner stamp. A finalization record
        alone has no owner, so a run whose events were all lost fails closed for every
        Workspace (MVP-004's untrustworthy-history Outcome still holds while events remain)."""
        return bool(self.events.get_events_for_run(run_id))

    def _assert_run_owned(self, run_id: str) -> None:
        """OQ-030: write only to an existing run of this Workspace. A missing and a
        foreign run raise the same error, so a write never reveals that a run exists."""
        if not self._run_visible(run_id):
            raise PermissionError("run not found")

    def _assert_record_owned(self, record: Any, *, kind: str) -> None:
        """An id existing globally is not proof of ownership."""
        if not self._owns(getattr(record, "workspace_id", None)):
            raise PermissionError(f"{kind.split()[0]} not found")

    # --- CORE-WORKSPACE-READ-ISOLATION-001: read-side ownership ---------------

    def _owns(self, owner: Optional[str]) -> bool:
        """Read and write (OQ-030). Unstamped legacy data belongs to the default
        Workspace (conversation.py's row mapping), so any other one never sees it."""
        return (owner or DEFAULT_WORKSPACE_ID) == self.workspace_id

    def _run_visible(self, run_id: str) -> bool:
        """Reads and writes. Only surviving events prove a run and its owner; a run with
        none (an ownerless integrity record at most) is hidden from every Workspace (B1)."""
        return self._run_exists(run_id) and self._owns(self.run_workspace_id(run_id))

    def staging_run_visible(self, run_id: str) -> bool:
        """OQ-030 for K-003A staging runs: the owner is the manifest's requested
        workspace destination; a pack destination or no manifest counts as unstamped."""
        import json

        from sai.knowledge.ingestion.pipeline import default_staging_root

        if not run_id or run_id in (".", "..") or any(c in run_id for c in "/\\:"):
            return False
        owner = None
        try:
            manifest = json.loads((default_staging_root() / run_id / "manifest.json").read_text(encoding="utf-8"))
            scope = manifest.get("requested_destination_scope") or {}
            if scope.get("kind") == "workspace":
                owner = scope.get("id")
        except (OSError, ValueError, AttributeError):
            pass
        return self._owns(owner)

    def _visible_recent_events(self) -> list[Any]:
        visible: dict[str, bool] = {}
        out = []
        for event in self.events.recent(None):
            if event.run_id not in visible:
                visible[event.run_id] = self._run_visible(event.run_id)
            if visible[event.run_id]:
                out.append(event)
        return out

    def _derive_core_status(self, run_id: Optional[str]) -> dict[str, Any]:
        """derive_core_status without its global recent-feed fallback: with no
        run of our own, read our latest visible run, never another Workspace's."""
        if run_id is None:
            own = self._visible_recent_events()
            if not own:
                return {"sai_core": "IDLE", "state": "IDLE", "from_events": False}
            run_id = own[-1].run_id
        return self.events.derive_core_status(run_id=run_id)

    def _visible_thread(self, thread_id: str):
        """A thread this workspace may act on, or None.

        Foreign-workspace and deleted threads are both reported as simply
        absent, so the API leaks no existence information either way.
        """
        thread = self.conversations.get_thread(thread_id)
        if thread is None or thread.workspace_id != self.workspace_id:
            return None
        if thread.status == ThreadStatus.DELETED.value:
            return None
        return thread

    def _sync_session_to_thread(self, thread_id: str, *, exclude_message_id: Optional[str] = None) -> None:
        """Rebuild the bounded ConversationSession from a thread's recent tail.

        The visible transcript may be arbitrarily long; the model's active
        context stays bounded by ConversationSession.max_turns. Only the tail
        is replayed — never the whole lifetime of the thread.
        """
        # A resumed turn (RUNTIME-DURABILITY-001) rebuilds without its own
        # already-saved user message, which handle() adds back exactly once.
        if self.active_thread_id == thread_id and exclude_message_id is None:
            return
        session = self._sessions.get(thread_id)
        if session is None:
            session = ConversationSession(max_turns=self.session.max_turns)
            self._sessions[thread_id] = session
        session.clear()
        recent = self.conversations.list_messages(
            thread_id, workspace_id=self.workspace_id, limit=session.max_turns
        )
        for message in recent:
            if message.id == exclude_message_id:
                continue
            role = "user" if message.role == MessageRole.USER.value else "assistant"
            session.append(role, message.content, run_id=message.run_id)
        # Rebinding (not mutating) is what keeps an in-flight request's own
        # session reference intact.
        self.session = session
        self.active_thread_id = thread_id

    def chat(
        self,
        request: SaiRequest,
        *,
        thread_id: Optional[str] = None,
        async_cognition: bool = False,
        client_turn_id: Optional[str] = None,
        attachment_records: Optional[list[Any]] = None,
    ) -> tuple[SaiResponse, dict[str, Any]]:
        """Run one turn inside a persistent thread.

        Without `thread_id` a new thread is started. With one, the thread is
        reopened: its recent tail rebuilds the session, then the turn is
        appended. Raises KeyError for an unknown or foreign-workspace thread
        so the caller can 404 rather than silently starting a new one.

        WORLD-001E.2: `async_cognition` defaults to False, so every existing
        caller (tests, the CLI) gets EXACTLY today's synchronous behavior —
        this parameter changes nothing unless a caller explicitly opts in.
        The live HTTP server is the one caller that passes True: instead of
        running run_post_turn_cognition() inline (which is what made a real
        turn take ~40s median — see ADR), it durably enqueues a
        CognitionJob and returns immediately. response.metadata["cognition"]
        then carries {job_id, status} instead of {growth, world,
        domain_formation}; a background CognitionWorker (started once at
        server startup, not per-request) processes the queue.

        RUNTIME-DURABILITY-001: with `client_turn_id`, every retry of the same
        send converges on one logical turn (sai.runtime.turns): an answer
        already saved is replayed with no model call and no new messages; a
        saved user message without an answer is resumed, never re-appended; a
        missing cognition job is enqueued once. A different payload under the
        same key raises TurnConflict. Without a key: exactly the old behavior.
        """
        if thread_id and self._visible_thread(thread_id) is None:
            raise KeyError(thread_id)
        if not client_turn_id:
            return self._run_turn(request, thread_id=thread_id, async_cognition=async_cognition,
                                  attachment_records=attachment_records)
        fp = turns.fingerprint(request)
        with turns.turn_lock(self.workspace_id, client_turn_id):
            user, assistant = turns.find_turn(self.conversations, self.workspace_id, client_turn_id, thread_id)
            if user is None:
                key = {"client_turn_id": client_turn_id, "turn_id": turns.new_turn_id(),
                       "turn_fingerprint": fp, "turn_new_thread": not thread_id}
                return self._run_turn(request, thread_id=thread_id, async_cognition=async_cognition,
                                      attachment_records=attachment_records, key=key)
            if user.metadata.get("turn_fingerprint") != fp:
                raise turns.TurnConflict()
            if self._visible_thread(user.thread_id) is None:
                raise KeyError(user.thread_id)  # the turn's thread was deleted since
            if assistant is None:
                return self._run_turn(request, thread_id=user.thread_id, async_cognition=async_cognition,
                                      attachment_records=attachment_records, resume=user)
            return self._replay_turn(user, assistant, async_cognition=async_cognition,
                                     attachment_records=attachment_records)

    def _run_turn(
        self,
        request: SaiRequest,
        *,
        thread_id: Optional[str],
        async_cognition: bool,
        attachment_records: Optional[list[Any]] = None,
        key: Optional[dict[str, Any]] = None,
        resume: Optional[Any] = None,
    ) -> tuple[SaiResponse, dict[str, Any]]:
        if thread_id:
            thread = self._visible_thread(thread_id)
            if thread is None:
                raise KeyError(thread_id)
        else:
            thread = self.conversations.create_thread(
                workspace_id=self.workspace_id, title=derive_title(request.input)
            )

        if resume is not None:
            user = resume
            key = {k: user.metadata.get(k) for k in ("client_turn_id", "turn_id")}
            self._sync_session_to_thread(thread.id, exclude_message_id=user.id)
        else:
            self._sync_session_to_thread(thread.id)
            attachments = (request.metadata or {}).get("attachments") or []
            user = self.conversations.append_message(
                thread_id=thread.id,
                role=MessageRole.USER.value,
                content=request.input,
                workspace_id=self.workspace_id,
                # RUNTIME-CHAT-003A: safe summaries only — no bytes, no paths.
                metadata={**({"attachments": attachments} if attachments else {}), **(key or {})},
            )
        if attachment_records:
            # The saved user message references them now; idempotent on resume/replay.
            self.attachments.mark_referenced(attachment_records, thread.id)

        # LIVING-004B: which thread / send a research run belongs to (internal
        # keys; the HTTP layer strips any client-supplied "_" key).
        request.metadata["_thread_id"] = thread.id
        if key:
            request.metadata["_client_turn_id"] = key.get("client_turn_id")
        response = self.handle(request)

        # LIVING-004D: research findings never flow into Knowledge on their own —
        # a research turn runs no post-turn growth; proposing is an explicit act.
        research_turn = bool(response.metadata.get("research"))
        async_post = async_cognition and response.status != "error" and not research_turn
        try:
            assistant = self.conversations.append_message(
                thread_id=thread.id,
                role=MessageRole.ASSISTANT.value,
                content=response.text,
                workspace_id=self.workspace_id,
                run_id=response.run_id,
                metadata={
                    "status": response.status,
                    "truncated": bool(response.metadata.get("truncated")),
                    "citations": list(response.metadata.get("citations") or []),
                    "candidates_used": list(response.metadata.get("candidates_used") or []),
                    "excerpts_used": list(response.metadata.get("excerpts_used") or []),
                    "skills_used": list(response.metadata.get("skills_used") or []),
                    # RUNTIME-CHAT-002: what was (or could not be) read, so the
                    # message keeps its read receipt after a reload.
                    "read_sources": list(response.metadata.get("read_sources") or []),
                    # RUNTIME-CHAT-003B: the attachment read receipt, kept on reload.
                    "attachment_reads": list(response.metadata.get("attachment_reads") or []),
                    **({"relate": response.metadata["relate"]} if response.metadata.get("relate") else {}),
                    **({"discovery": response.metadata["discovery"]} if response.metadata.get("discovery") else {}),
                    **({"model_switches": response.metadata["model_switches"]} if response.metadata.get("model_switches") else {}),
                    # LIVING-004B: the research summary (states and refs, no page text).
                    **({"research": response.metadata["research"]} if response.metadata.get("research") else {}),
                    # RUNTIME-DURABILITY-001: the turn's key, and what a later retry
                    # needs to enqueue a missing job with the same inputs (never served).
                    **({"client_turn_id": key["client_turn_id"], "turn_id": key["turn_id"]} if key else {}),
                    "post_turn": "async" if async_post else ("skipped_research" if research_turn else "inline"),
                    **({"post_turn_basis": list(response.metadata.get("knowledge_basis") or [])}
                       if key and async_post else {}),
                },
            )
        except PersistenceError as exc:
            # TRACK-A A8: handle() already emitted core.run.completed, so no
            # further RuntimeEvent (it would break the integrity counts);
            # the finalized integrity record is annotated instead. The caller
            # still gets the error (HTTP 500, durable False).
            self.events.integrity_store.annotate(response.run_id, transcript_persisted=False)  # never raises
            raise
        # From here on the answer is durable: nothing below may turn it into
        # "the send failed" (audit H5).
        try:
            thread = self.conversations.update_thread(thread.id)
        except PersistenceError:
            pass  # only updated_at; the transcript itself is written

        job = None
        enqueue_failed = False
        if response.status != "error" and not research_turn:
            if async_cognition:
                try:
                    job = self.cognition_jobs.enqueue(
                        run_id=response.run_id,
                        thread_id=thread.id,
                        workspace_id=self.workspace_id,
                        universe_id=universe_id_for_workspace(self.workspace_id),
                        user_text=request.input,
                        assistant_text=response.text,
                        knowledge_basis=response.metadata.get("knowledge_basis") or [],
                    )
                    response.metadata["cognition"] = {"job_id": job.id, "status": job.status}
                except PersistenceError:
                    enqueue_failed = True
                    response.metadata["cognition"] = {"job_id": None, "status": "ENQUEUE_FAILED"}
            else:
                cognition = self.run_post_turn_cognition(
                    thread_id=thread.id,
                    run_id=response.run_id,
                    user_text=request.input,
                    assistant_text=response.text,
                    knowledge_basis=response.metadata.get("knowledge_basis") or [],
                )
                response.metadata.update(cognition)

        if key:
            response.metadata["turn"] = turns.turn_view(user, assistant, job, replayed=False,
                                                        enqueue_failed=enqueue_failed)
        return response, thread.to_safe_dict()

    def _replay_turn(
        self, user: Any, assistant: Any, *, async_cognition: bool, attachment_records: Optional[list[Any]] = None
    ) -> tuple[SaiResponse, dict[str, Any]]:
        """The saved answer, as it was — no model call, no new message, no
        runtime events (nothing ran). Only a missing cognition job is made up."""
        thread = self._visible_thread(user.thread_id)
        if attachment_records:
            self.attachments.mark_referenced(attachment_records, thread.id)
        md = assistant.metadata
        tracked = md.get("post_turn") == "async" and md.get("status") != "error"
        job = None
        reused = False
        enqueue_failed = False
        if tracked:
            job = self.cognition_jobs.get_for_run(assistant.run_id, workspace_id=self.workspace_id)
            reused = job is not None
            if job is None and async_cognition:
                try:
                    job = self.cognition_jobs.enqueue(
                        run_id=assistant.run_id,
                        thread_id=thread.id,
                        workspace_id=self.workspace_id,
                        universe_id=universe_id_for_workspace(self.workspace_id),
                        user_text=user.content,
                        assistant_text=assistant.content,
                        knowledge_basis=list(md.get("post_turn_basis") or []),
                    )
                except PersistenceError:
                    enqueue_failed = True
        metadata: dict[str, Any] = {
            "truncated": bool(md.get("truncated")),
            "citations": list(md.get("citations") or []),
            "candidates_used": list(md.get("candidates_used") or []),
            "excerpts_used": list(md.get("excerpts_used") or []),
            "skills_used": list(md.get("skills_used") or []),
            "read_sources": list(md.get("read_sources") or []),
            "attachment_reads": list(md.get("attachment_reads") or []),
            **({"relate": md["relate"]} if md.get("relate") else {}),
            **({"discovery": md["discovery"]} if md.get("discovery") else {}),
            **({"model_switches": md["model_switches"]} if md.get("model_switches") else {}),
            **({"research": md["research"]} if md.get("research") else {}),
            "turn": turns.turn_view(user, assistant, job, replayed=True, job_reused=reused,
                                    enqueue_failed=enqueue_failed),
        }
        if tracked:
            metadata["cognition"] = {"job_id": job.id if job else None,
                                     "status": job.status if job else "ENQUEUE_FAILED"}
        response = SaiResponse(run_id=assistant.run_id or "", text=assistant.content,
                               status=str(md.get("status") or "ok"), metadata=metadata,
                               degraded=md.get("status") in ("degraded", "error"))
        return response, thread.to_safe_dict()

    def turn_status(self, client_turn_id: str, thread_id: Optional[str] = None) -> Optional[dict[str, Any]]:
        """Read-only: where one logical turn stands (None if unknown here)."""
        if thread_id and self._visible_thread(thread_id) is None:
            return None
        user, assistant = turns.find_turn(self.conversations, self.workspace_id, client_turn_id, thread_id)
        if user is None or self._visible_thread(user.thread_id) is None:
            return None
        job = None
        if assistant is not None and assistant.run_id:
            job = self.cognition_jobs.get_for_run(assistant.run_id, workspace_id=self.workspace_id)
        return turns.turn_view(user, assistant, job, replayed=False)

    def _referenced_snapshots(self) -> set[tuple[str, str]]:
        """(blob sha256, snapshot version) of every attachment snapshot that a
        durable Candidate's provenance or an unfinished cognition job needs.
        Computed from the stores themselves each pass — no second index."""
        records = self.attachments.store.records
        # Durable snapshots judged by a throwaway candidate/job store (a core
        # built without persist_knowledge / persist_cognition_jobs) would all
        # look unreferenced: refuse, and the lifecycle then keeps everything.
        if self.attachments.store.persist and not (
            getattr(self.growth.candidates, "_persist", True) and getattr(self.cognition_jobs, "_persist", True)
        ):
            raise RuntimeError("snapshot references cannot be judged from in-memory stores")
        refs: list[tuple[Any, Any]] = []
        for c in self.growth.candidates.list(limit=1_000_000):
            snap = (c.provenance or {}).get("source_snapshot") or {}
            refs.append((snap.get("attachment_id"), snap.get("snapshot_version")))
        for job in self.cognition_jobs.list_recent(limit=1_000_000):
            if job.status in (JOB_PENDING, JOB_RUNNING):
                refs += [(b.get("attachment_id"), b.get("snapshot_version"))
                         for b in job.knowledge_basis if b.get("attachment")]
        out: set[tuple[str, str]] = set()
        for attachment_id, version in refs:
            rec = records.get(str(attachment_id or ""))
            if rec is not None and version:
                out.add((rec.sha256, str(version)))
        return out

    def run_post_turn_cognition(
        self,
        *,
        thread_id: str,
        run_id: str,
        user_text: str,
        assistant_text: str,
        knowledge_basis: Optional[list[dict[str, Any]]] = None,
    ) -> dict[str, Any]:
        """Knowledge Growth -> Personal World routing -> Domain formation +
        placement, in that order — an existing semantic dependency, not an
        arbitrary one: DomainFormationService.evaluate_turn cross-products
        THIS turn's freshly-written domain signals against THIS turn's
        newly-grown Knowledge, so growth must finish first.

        Extracted verbatim from chat()'s own former inline body (WORLD-001E.2)
        so both the synchronous default path (chat(async_cognition=False),
        every existing caller) and CognitionWorker's background path call
        the exact same code — behavior is identical either way, only the
        TIMING relative to the HTTP response differs. Never raises: each
        phase already contains its own failures (LIVING-003 / WORLD-001A's
        established discipline) — an exception escaping this method would be
        a bug in one of those phases, not an expected outcome here.
        """
        result: dict[str, Any] = {}

        # LIVING-003: growth runs AFTER the answer is persisted, and its
        # failure is a footnote rather than an error. The person already has a
        # correct reply; losing it because knowledge extraction fell over
        # would be the worst trade this product could make.
        outcome = self.growth.from_conversation(
            thread_id=thread_id,
            run_id=run_id,
            user_text=user_text,
            assistant_text=assistant_text,
            knowledge_basis=knowledge_basis or [],
        )
        result["growth"] = outcome.to_dict()
        receipt = outcome.receipt()
        if receipt is not None:
            result["growth_receipt"] = receipt

        # WORLD-001A: same failure containment as growth above — the
        # answer is already persisted, so a routing failure is a footnote.
        world_outcome = self.world.route(
            WorldRouterInput(
                workspace_id=self.workspace_id,
                thread_id=thread_id,
                run_id=run_id,
                user_text=user_text,
                assistant_text=assistant_text,
            )
        )
        result["world"] = world_outcome.to_dict()

        # WORLD-001B/C: consumes only THIS turn's freshly-written signals
        # — never a history rescan. Same failure containment as above.
        # `outcome.created` (WORLD-001C) is this SAME turn's newly grown
        # Knowledge — the shared-run placement bridge (see
        # DomainFormationService.evaluate_turn's own docstring).
        formation_result = self.domain_formation.evaluate_turn(
            world_outcome, run_id=run_id, knowledge_created=outcome.created
        )
        result["domain_formation"] = formation_result.to_dict()
        try:  # ADR-074: shadow only; this method never raises
            self.domain_formation.shadow_place(outcome.created, formation_result, run_id=run_id)
        except Exception:  # noqa: BLE001
            pass

        return result

    def new_thread(self, *, title: str = "") -> dict[str, Any]:
        """Start a fresh conversation, with its own empty bounded session.

        Personal Context, Knowledge and long-term Memory are untouched.
        """
        thread = self.conversations.create_thread(
            workspace_id=self.workspace_id, title=title or "New conversation"
        )
        # AUDIT-CORR-001-C F01: bind through the same canonical per-thread
        # path every other entry point uses. This used to call
        # `self.session.clear()` — mutating whichever thread's session was
        # bound, i.e. the previous one — and then set active_thread_id
        # without registering a session for the new thread. The next
        # _sync_session_to_thread(new) therefore early-returned and left the
        # PREVIOUS thread's session bound, so a request still in flight
        # finalized into it and the new conversation's first prompt was
        # assembled from another conversation's turns.
        self._sync_session_to_thread(thread.id)
        self._emit_state(RuntimeState.IDLE, event="thread_created")
        return thread.to_safe_dict()

    def list_threads(
        self, *, status: Optional[str] = None, limit: int = 50, include_empty: bool = False
    ) -> list[dict[str, Any]]:
        """Conversations that actually contain something.

        A thread with no messages is not a conversation the user had — it is
        an artifact of something having called create_thread. Listing those
        turns the history into a pile of identical "New conversation" rows,
        so an empty thread stays out of the list until it has a first message
        (the behaviour people expect from every other chat product).

        `include_empty` exists for diagnostics; the UI never asks for it.
        """
        # Widen until the page is full or the store is exhausted.
        #
        # This used to over-fetch by a fixed 4x, which is a guess about how
        # many empty threads sit in front of the real ones. Clicking "new
        # conversation" without typing leaves an empty thread every time, so
        # the guess fails exactly when someone uses the product normally — and
        # then history silently drops conversations that exist. A latent
        # version of this passed only because a test created everything inside
        # one timestamp second.
        wanted = limit or 0
        fetch = max(wanted * 4, 20) if wanted else 0
        seen = 0
        while True:
            threads = self.conversations.list_threads(
                workspace_id=self.workspace_id, status=status, limit=fetch
            )
            out: list[dict[str, Any]] = []
            for t in threads:
                count = self.conversations.message_count(t.id)
                if count == 0 and not include_empty:
                    continue
                out.append({**t.to_safe_dict(), "message_count": count})
                if wanted and len(out) >= wanted:
                    return out
            # Page is short: either there is genuinely nothing more, or the
            # window was too narrow to see past the empties.
            if not wanted or len(threads) <= seen or len(threads) < fetch:
                return out
            seen = len(threads)
            fetch *= 4

    def get_thread(self, thread_id: str, *, include_messages: bool = True) -> Optional[dict[str, Any]]:
        thread = self._visible_thread(thread_id)
        if thread is None:
            return None
        payload: dict[str, Any] = {
            **thread.to_safe_dict(),
            "message_count": self.conversations.message_count(thread_id),
        }
        if include_messages:
            payload["messages"] = [
                m.to_public_dict()
                for m in self.conversations.list_messages(thread_id, workspace_id=self.workspace_id)
            ]
        return payload

    def list_thread_messages(
        self, thread_id: str, *, limit: Optional[int] = None
    ) -> Optional[list[dict[str, Any]]]:
        thread = self._visible_thread(thread_id)
        if thread is None:
            return None
        return [
            m.to_public_dict()
            for m in self.conversations.list_messages(
                thread_id, workspace_id=self.workspace_id, limit=limit
            )
        ]

    def open_thread(self, thread_id: str) -> Optional[dict[str, Any]]:
        """Reopen a thread: rebuild the bounded session from its tail."""
        thread = self._visible_thread(thread_id)
        if thread is None:
            return None
        self.active_thread_id = None  # force a rebuild even if ids match
        self._sync_session_to_thread(thread_id)
        return self.get_thread(thread_id)

    def update_thread(
        self, thread_id: str, *, title: Optional[str] = None, status: Optional[str] = None
    ) -> dict[str, Any]:
        if self._visible_thread(thread_id) is None:
            raise KeyError(thread_id)
        if title is not None:
            title = " ".join(title.split())[:TITLE_MAX_CHARS]
            if not title:
                raise ValueError("title must not be empty")
        updated = self.conversations.update_thread(
            thread_id, title=title, status=status, touch=False
        )
        return updated.to_safe_dict()

    def delete_thread(self, thread_id: str) -> dict[str, Any]:
        """Tombstone a thread so nothing can reach it again.

        The rows stay on disk (append-only store, and learned memory may still
        cite this thread's run_ids), but every read path treats a DELETED
        thread as absent. If it was the open thread, the bounded session is
        cleared too — the model must not keep talking about a conversation the
        user just deleted.
        """
        if self._visible_thread(thread_id) is None:
            raise KeyError(thread_id)
        # ADR-064: the highlights stay, marked SOURCE_DELETED; the anchor is kept for the record.
        # Marked first: if that write fails the thread is not gone yet, so nothing points at a missing source.
        self.excerpts.mark_source_deleted(thread_id, workspace_id=self.workspace_id)
        updated = self.conversations.update_thread(
            thread_id, status=ThreadStatus.DELETED.value, touch=False
        )
        if self.active_thread_id == thread_id:
            self.session.clear()
            self.active_thread_id = None
        return updated.to_safe_dict()

    # --- SAI-V4-PRODUCTION-M2: the person's highlights ---------------------

    def excerpt_view(self, exc: Any, labels: Optional[dict[str, str]] = None) -> dict[str, Any]:
        """The stored row plus read-time-only fields: the filed concept's label
        and each linked highlight's short quote."""
        labels = self.growth.known_concepts() if labels is None else labels
        data = exc.to_dict()
        data["filing"] = {**data["filing"], "label": labels.get(str(data["filing"].get("concept_ref")))}
        for link in data["links"]:
            other = self.excerpts.get_active(link["excerpt_id"], self.workspace_id)
            link["quote"] = other.quote[:120] if other is not None else None
        return data

    def _excerpt_filing(self, concept_ref: Any, origin: Any = "USER") -> dict[str, Any]:
        if concept_ref is None:
            return excerpts_mod.filing_for(None)
        if not isinstance(concept_ref, str) or concept_ref not in self.growth.known_concepts():
            raise ExcerptError("unknown_concept")
        if origin not in excerpts_mod.FILING_ORIGINS:
            raise ExcerptError("invalid_filing_origin")
        return excerpts_mod.filing_for(concept_ref, origin)

    def create_excerpt(self, data: dict[str, Any], *, via_capture: bool = False) -> Any:
        """quote_origin, quote_hash, workspace and confirmation are derived
        here, never taken from the client. The Sai UI anchors chat messages
        and in-Sai video transcripts; the paired extension anchors video and
        web captures (ADR-067)."""
        quote = excerpts_mod.clean_quote(data.get("quote"))
        note = excerpts_mod.clean_note(data.get("note"))
        intent = excerpts_mod.clean_intent(data.get("intent"))
        anchor = excerpts_mod.clean_anchor(data.get("anchor"), quote,
                                           ("video", "web") if via_capture else ("chat", "video"))
        if anchor["kind"] != "chat":
            origin = excerpts_mod.ANCHOR_ORIGIN[anchor["kind"]]
            if anchor["kind"] == "video" and not via_capture:
                stored = self.capture.transcript(self.workspace_id, anchor["source_ref"].removeprefix("youtube:"))
                if stored is None:
                    raise ExcerptError("transcript_not_found", 404)
                if not excerpts_mod.quote_in_transcript(quote, anchor, stored):
                    raise ExcerptError("quote_not_in_transcript")
        else:
            if self._visible_thread(anchor["thread_id"]) is None:
                raise ExcerptError("thread_not_found", 404)
            message = next((m for m in self.conversations.list_messages(anchor["thread_id"],
                                                                        workspace_id=self.workspace_id)
                            if m.id == anchor["message_id"]), None)
            if message is None:
                raise ExcerptError("message_not_found", 404)
            origin = excerpts_mod.QUOTE_ORIGIN_BY_ROLE.get(str(message.role).upper())
            if origin is None:
                raise ExcerptError("message_role_not_supported")
            if not excerpts_mod.quote_in_message(quote, message.content):
                raise ExcerptError("quote_not_in_message")
        if via_capture:
            # A capture token proves the paired extension, not a person filing or linking in Sai.
            filing, link_ids, basis = excerpts_mod.filing_for(None), [], "CAPTURE_TOKEN"
        else:
            link_ids = data.get("link_ids") or []
            if not isinstance(link_ids, list) or not all(isinstance(i, str) for i in link_ids):
                raise ExcerptError("invalid_link_ids")
            filing = self._excerpt_filing(data.get("filing_ref"), data.get("filing_origin") or "USER")
            basis = "ALLOWED_ORIGIN_LOCAL_SEAM"
        excerpt = self.excerpts.create(
            workspace_id=self.workspace_id, quote=quote, note=note, intent=intent, anchor=anchor,
            quote_origin=origin, filing=filing, link_ids=link_ids[:20], actor_basis=basis,
        )
        self.note_event(excerpt.id, RuntimeEventType.HIGHLIGHT_SAVED)
        return excerpt

    def update_excerpt(self, excerpt_id: str, data: dict[str, Any]) -> Any:
        changes = {k: data[k] for k in ("note", "intent", "remove_link") if k in data}
        if "filing_ref" in data:
            changes["filing"] = self._excerpt_filing(data["filing_ref"])
        return self.excerpts.update(excerpt_id, workspace_id=self.workspace_id,
                                    expected_revision=data.get("expected_revision"), **changes)

    def suggest_excerpt(self, data: dict[str, Any]) -> dict[str, Any]:
        """Deterministic token overlap; writes nothing."""
        text = f"{excerpts_mod.clean_quote(data.get('quote'))} {excerpts_mod.clean_note(data.get('note'))}"
        best = None
        for cid, label in self.growth.known_concepts().items():
            score = excerpts_mod.overlap(text, label)
            if score >= excerpts_mod.MIN_SHARED_TOKENS and (best is None or score > best[0]):
                best = (score, cid, label)
        links = []
        for exc in self.excerpts.list(workspace_id=self.workspace_id, limit=10_000):
            score = excerpts_mod.overlap(text, f"{exc.quote} {exc.note}")
            if score >= excerpts_mod.MIN_SHARED_TOKENS:
                links.append((score, exc))
        links.sort(key=lambda t: t[0], reverse=True)
        return {
            "filing": {"concept_ref": best[1], "label": best[2]} if best else None,
            "links": [{"excerpt_id": e.id, "quote": e.quote[:120]} for _, e in links[: excerpts_mod.MAX_SUGGESTED_LINKS]],
        }

    # --- SAI-V4-PRODUCTION-M4: Daily Sync (ADR-065) ------------------------

    def _daily_projects(self) -> list[Any]:
        """Active PROJECT items the person stands behind: DECLARED, or a
        CONFIRMED inference whose confirmation still holds."""
        return [i for i in self.personal_context.list_by_category("PROJECT", workspace_id=self.workspace_id,
                                                                  limit=10_000)
                if i.origin == "DECLARED" or (i.lifecycle == "CONFIRMED" and not i.needs_reconfirmation)]

    def _daily_source(self, kind: str, ref: str) -> Any:
        """The eligible PROJECT item or ACTIVE highlight of this workspace, else None."""
        if kind == "PROJECT":
            # An edit archives the item and creates a successor (`supersedes`): follow it to the live one.
            succ = {i.supersedes: i.id for i in self.personal_context.list_by_category(
                "PROJECT", workspace_id=self.workspace_id, active_only=False, limit=10**9) if i.supersedes}
            seen = {ref}
            while ref in succ and succ[ref] not in seen:
                ref = succ[ref]
                seen.add(ref)
            return next((p for p in self._daily_projects() if p.id == ref), None)
        return self.excerpts.get_active(ref, self.workspace_id)

    def daily_sources(self) -> dict[str, Any]:
        """Sources a person may pick for a plan item; writes nothing."""
        return {"sources": daily_mod.pickable_sources(
            self._daily_projects(), self.excerpts.list(workspace_id=self.workspace_id, limit=daily_mod.MAX_SOURCES))}

    def daily_view(self, day: str) -> dict[str, Any]:
        daily_mod.parse_date(day)
        plan, review = self.daily.get_plan(self.workspace_id, day), self.daily.get_review(self.workspace_id, day)
        return {"plan": plan.to_dict() if plan else None, "review": review.to_dict() if review else None}

    def daily_draft(self, day: str) -> dict[str, Any]:
        """Deterministic proposal; writes nothing."""
        daily_mod.parse_date(day)
        apply = [e for e in self.excerpts.list(workspace_id=self.workspace_id, limit=10_000) if e.intent == "APPLY"]
        items = daily_mod.draft_items(daily_mod.active_projects(self._daily_projects(), now=_utcnow()), apply)
        return {"plan": {"items": items}} if items else {"plan": None, "reason": "NO_SOURCES"}

    def save_daily_plan(self, day: str, data: dict[str, Any]) -> dict[str, Any]:
        daily_mod.parse_date(day)
        status = data.get("status")
        stored = self.daily.get_plan(self.workspace_id, day)
        items = daily_mod.clean_plan_items(data.get("items") if "items" in data else [], status, self._daily_source,
                                           stored.items if stored else ())
        plan = self.daily.save_plan(self.workspace_id, day, items=items, status=status,
                                    expected_revision=data.get("expected_revision"))
        if plan.status == "CONFIRMED" and (stored is None or stored.status != "CONFIRMED"):
            self.note_event(plan.id, RuntimeEventType.DAILY_PLAN_CONFIRMED)  # a later edit is not a new confirmation
        return {"plan": plan.to_dict()}

    def set_daily_item_done(self, day: str, item_id: str, data: dict[str, Any]) -> dict[str, Any]:
        daily_mod.parse_date(day)
        plan = self.daily.set_item_done(self.workspace_id, day, item_id, done=data.get("done"),
                                        expected_revision=data.get("expected_revision"))
        return {"plan": plan.to_dict()}

    def record_review_outcome(self, review_id: str, learned: str) -> OutcomeRecord:
        """ADR-065: a review's learned sentence as a REFLECTION Outcome. No run,
        so no run ownership check and never run-based learning."""
        return self.outcomes.append(OutcomeRecord(
            run_id="", workspace_id=self.workspace_id, outcome_type=OutcomeType.REFLECTION.value,
            result=learned, user_confirmed=True, origin=ORIGIN_DAILY_REVIEW, review_id=review_id))

    def save_daily_review(self, day: str, data: dict[str, Any]) -> dict[str, Any]:
        daily_mod.parse_date(day)
        fields = daily_mod.clean_review(data)
        review = self.daily.save_review(self.workspace_id, day, fields,
                                        expected_revision=data.get("expected_revision"),
                                        record_learned=lambda rid, text: self.record_review_outcome(rid, text).id)
        if review.revision == 1:
            self.note_event(review.id, RuntimeEventType.DAILY_REVIEW_SAVED)  # edits keep the first save's event
        try:
            inferences, pending = self._recompute_daily_inferences(), False
        except PersistenceError:
            inferences, pending = [], True  # the review is stored; the observations wait for the next review
        return {"review": review.to_dict(), "inferences": inferences, "inferences_pending": pending}

    def _recompute_daily_inferences(self) -> list[dict[str, Any]]:
        """Write or refresh at most two observations as INFERRED CANDIDATE
        Personal Context items. One the person confirmed, edited, rejected or
        deleted is never written again."""
        ws, pc = self.workspace_id, self.personal_context
        plans = {p.date: p for p in self.daily.list_plans(ws)}
        out = []
        for obs in daily_mod.observations(self.daily.list_reviews(ws), plans):
            meta = {"inference_key": obs["inference_key"], "sources": obs["sources"], "counts": obs["counts"],
                    "inferred_by": "daily_sync"}
            # One lock: two review saves at once must not create two versions of one observation.
            with _INFERENCE_LOCK:
                versions = pc.with_inference_key(ws, obs["inference_key"])
                if not versions:
                    item = pc.create(category="PROFILE", title=obs["title"], content=obs["content"], origin="INFERRED",
                                     provenance="future_inference_proposal", workspace_id=ws, metadata=meta)
                elif len(versions) == 1 and (versions[0].content, versions[0].metadata) == (obs["content"], meta):
                    # Unchanged: report it only while it is still live (a deleted or rejected one stays gone).
                    live = versions[0].status == "active" and versions[0].lifecycle != "REJECTED"
                    item = versions[0] if live else None
                elif len(versions) == 1:
                    item = pc.refresh_candidate(versions[0].id, content=obs["content"], metadata=meta)
                else:
                    item = None
            if item is not None:
                out.append(item.to_safe_dict())
        return out

    def activity_year(self, days: int, offset_minutes: int) -> list[dict[str, Any]]:
        """Derived from stored timestamps; offset_minutes is local time minus UTC (Taipei = 480)."""
        from datetime import datetime as _dt, timedelta as _td, timezone as _tz

        today = (_dt.now(_tz.utc) + _td(minutes=offset_minutes)).date()
        return daily_mod.activity(
            today=today, days=days, offset_minutes=offset_minutes, plans=self.daily.list_plans(self.workspace_id),
            reviews=self.daily.list_reviews(self.workspace_id),
            capture_times=[e.created_at for e in self.excerpts.list(workspace_id=self.workspace_id, limit=100_000)])

    # --- SAI-V4-PRODUCTION-M6b: growth loop (ADR-068) -----------------------

    def memory_list(self, *, kind: Optional[str], status: Optional[str], limit: int) -> list[dict[str, Any]]:
        """N1: read-only, this Workspace, newest first, bounded content."""
        kinds = [kind] if kind else [k.value for k in learning.MemoryRecordKind]
        rows = [r for k in kinds for r in self.memory.list_by_kind(k, workspace_id=self.workspace_id, limit=100_000)]
        if status:
            rows = [r for r in rows if r.status.upper() == status.upper()]
        rows.sort(key=lambda r: r.created_at, reverse=True)
        out = []
        for r in rows[:limit]:
            md = r.metadata or {}
            evidence = md.get("evidence_case_ids")
            out.append({"id": r.id, "kind": r.kind, "status": r.status, "title": r.title[:200],
                        "content": learning._truncate(r.content, 1000), "source_run_ids": list(r.source_run_ids),
                        "independence_keys": learning.independence_keys(r),
                        "evidence_count": len(evidence) if isinstance(evidence, list) else 1,
                        "created_at": r.created_at,
                        # A12: the allow-listed summary data only; every other metadata key stays inside.
                        "metadata": {k: md[k] for k in learning.SUMMARY_KEYS if k in md}})
        return out

    def daily_review_case(self, day: str) -> dict[str, Any]:
        """N4: the person turns that day's review into one CASE. Idempotent per review revision."""
        daily_mod.parse_date(day)
        review = self.daily.get_review(self.workspace_id, day)
        if review is None:
            raise daily_mod.DailyError("review_not_found", 404)
        if not (review.learned or review.blocked or review.done):
            raise daily_mod.DailyError("review_has_no_content")
        with _REVIEW_CASE_LOCK:
            case = learning.review_case(self.memory, review)
            if case is not None:
                return {"case": case.to_safe_dict(), "created": False, "pattern_id": None}
            made = learning.generate_case_from_review(review=review, memory=self.memory)
        return {"case": made["case"].to_safe_dict(), "created": True, "pattern_id": made["pattern_id"]}

    def north_star(self) -> dict[str, Any]:
        """Counts only, over this Workspace's ACTIVE highlights."""
        from datetime import datetime as _dt, timedelta as _td, timezone as _tz

        active = {e.id: e for e in self.excerpts.list(workspace_id=self.workspace_id, limit=1_000_000)}
        recalled, decided = self._highlight_recalls(active.keys())
        cutoff = (_dt.now(_tz.utc) - _td(days=60)).isoformat(timespec="seconds")
        stale = [e for i, e in active.items() if i not in recalled and e.created_at < cutoff]
        return {"recalled": len(recalled), "used_in_decision": len(decided), "not_recalled_60d": len(stale)}

    def _highlight_recalls(self, active: Any, offset_minutes: int = 0) -> tuple[dict[str, str], set[str]]:
        """The north-star fields: {highlight id -> last LOCAL date (YYYY-MM-DD, `offset_minutes` =
        local minus UTC) it was recalled}
        and the ids used in a decision. Recalled = in an answer's excerpts_used (M6b) or
        answered USED / NOT_USED in an evening review (DAILY-RECALL-001); used in a decision =
        recalled in a run whose latest outcome is ACCEPTED, or answered USED."""
        last: dict[str, str] = {}
        decided: set[str] = set()

        def seen(i: str, day: str) -> None:
            last[i] = max(last.get(i, ""), day)

        for m in self.conversations.all_messages(self.workspace_id):
            if str(m.role).upper() != MessageRole.ASSISTANT.value:
                continue
            ids = {u.get("excerpt_id") for u in (m.metadata or {}).get("excerpts_used") or []
                   if isinstance(u, dict)} & set(active)
            if not ids:
                continue
            at = daily_mod.local_date(str(m.created_at), offset_minutes)
            for i in ids:
                seen(i, at.isoformat() if at else "")
            latest = self.outcomes.get_latest_for_run(m.run_id, workspace_id=self.workspace_id) if m.run_id else None
            if latest is not None and latest.outcome_type == "ACCEPTED":
                decided |= ids
        for r in self.daily.list_recalls(self.workspace_id):
            if r["recall_id"] in active and r["answer"] in daily_mod.RECALLED_ANSWERS:
                seen(r["recall_id"], r["date"])
                if r["answer"] == "USED":
                    decided.add(r["recall_id"])
        return last, decided

    def _recall_candidate(self, day: str, offset_minutes: int) -> Any:
        highlights = self.excerpts.list(workspace_id=self.workspace_id, limit=1_000_000)
        last, _ = self._highlight_recalls({e.id for e in highlights}, offset_minutes)
        plan = self.daily.get_plan(self.workspace_id, day)
        items = plan.items if plan else []
        refs = {i["source"].get("ref") for i in items if i["source"].get("kind") == "EXCERPT"}
        # The word-overlap link only reaches today's plan items and projects active in the last 30 days.
        projects = daily_mod.active_projects(self._daily_projects(), now=_utcnow(), limit=10_000)
        texts = [i["text"] for i in items] + [f"{p.title} {p.content}" for p in projects]
        return daily_mod.pick_recall(highlights, day=daily_mod.parse_date(day), last_recalled=last,
                                     plan_refs=refs, link_texts=texts, offset_minutes=offset_minutes)

    @staticmethod
    def _tz_offset(value: Any) -> int:
        if value is None:
            return 0
        if not (isinstance(value, int) and not isinstance(value, bool) and -840 <= value <= 840):
            raise daily_mod.DailyError("invalid_tz_offset")
        return value

    def daily_recall(self, day: str, offset_minutes: Any = 0) -> dict[str, Any]:
        """DAILY-RECALL-001: that day's one highlight to ask about, or null once the day was answered.
        `day` and every date compared with it are the person's local dates."""
        daily_mod.parse_date(day)
        offset_minutes = self._tz_offset(offset_minutes)
        if self.daily.get_recall(self.workspace_id, day) is not None:
            return {"recall": None}
        exc = self._recall_candidate(day, offset_minutes)
        if exc is None:
            return {"recall": None}
        a = exc.anchor
        if a.get("kind") == "web":
            from urllib.parse import urlsplit

            label = a.get("title") or urlsplit(str(a.get("url") or "")).hostname
        elif a.get("kind") == "chat":
            thread = self._visible_thread(str(a.get("thread_id")))
            label = thread.title if thread is not None else None
        else:
            label = None
        return {"recall": {"recall_id": exc.id, "quote": exc.quote, "note": exc.note, "created_at": exc.created_at,
                           "source": {"kind": a.get("kind"), "label": label or None}}}

    def answer_daily_recall(self, day: str, data: dict[str, Any]) -> dict[str, Any]:
        """DAILY-RECALL-001: USED / NOT_USED / NOT_NEEDED. NOT_NEEDED deletes the highlight first
        (the existing tombstone; no archived state), so a failed delete records nothing and can be retried."""
        daily_mod.parse_date(day)
        offset_minutes = self._tz_offset(data.get("tz_offset_minutes"))
        answer = data.get("answer")
        if answer not in daily_mod.RECALL_ANSWERS:
            raise daily_mod.DailyError("invalid_answer")
        if self.daily.get_recall(self.workspace_id, day) is not None:
            raise daily_mod.DailyError("recall_already_answered", 409)
        exc = self._recall_candidate(day, offset_minutes)
        if exc is None:
            raise daily_mod.DailyError("no_recall", 404)
        if data.get("recall_id") not in (None, exc.id):
            raise daily_mod.DailyError("recall_changed", 409)
        if answer == "NOT_NEEDED":
            self.excerpts.delete(exc.id, workspace_id=self.workspace_id, expected_revision=exc.revision)
        review = self.daily.save_recall(self.workspace_id, day, exc.id, answer)
        return {"recall": {"recall_id": exc.id, "answer": answer}, "review": review.to_dict() if review else None}

    # --- SAI-V4-PRODUCTION-M6b: Skills (ADR-068) ---------------------------

    def _confirmed_pattern(self, pattern_id: Any) -> Any:
        rec = self.memory.get(pattern_id) if isinstance(pattern_id, str) else None
        if rec is None or rec.kind != "PATTERN" or not self._owns(rec.workspace_id):
            raise SkillError("pattern_not_found", 404)
        if rec.status != learning.CONFIRMED_STATUS:
            raise SkillError("pattern_not_confirmed", 409)
        return rec

    def skill_draft(self, pattern_id: Any) -> dict[str, Any]:
        """A SKILL.md draft from a CONFIRMED Pattern and its Cases; writes nothing, no model call."""
        pattern = self._confirmed_pattern(pattern_id)
        cases = [c for c in (self.memory.get(i) for i in (pattern.metadata or {}).get("evidence_case_ids") or [])
                 if c is not None and c.kind == "CASE" and self._owns(c.workspace_id)]
        return {"skill_md": skills_mod.draft_from_pattern(pattern, cases),
                "source": {"kind": "GROWN", "pattern_id": pattern.id}}

    def skill_import(self, data: dict[str, Any]) -> Any:
        import base64
        import binascii

        raw = data.get("zip_base64")
        if not isinstance(raw, str) or not raw:
            raise SkillError("zip_base64_required")
        if len(raw) > skills_mod.MAX_PACKAGE_BYTES * 4 // 3 + 8:
            raise SkillError("package_too_large", 413)
        try:
            blob = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            raise SkillError("invalid_base64") from None
        return self.skills.save(self.workspace_id, skills_mod.read_package(blob), {"kind": "INSTALLED"},
                                replaces=data.get("replaces"))

    def skill_create(self, data: dict[str, Any]) -> Any:
        source = data.get("source")
        if not isinstance(source, dict) or source.get("kind") != "GROWN":
            raise SkillError("invalid_source")
        pattern = self._confirmed_pattern(source.get("pattern_id"))
        text = data.get("skill_md")
        if not isinstance(text, str):
            raise SkillError("skill_md_must_be_text")
        return self.skills.save(self.workspace_id, {"SKILL.md": text.encode("utf-8")},
                                {"kind": "GROWN", "pattern_id": pattern.id}, replaces=data.get("replaces"))

    def skill_trial(self, skill_id: str) -> list[dict[str, Any]]:
        sk = self.skills.get(skill_id, self.workspace_id)
        return skills_mod.trial_cases(sk, self.memory.list_by_kind("CASE", workspace_id=self.workspace_id,
                                                                    limit=100_000))

    # --- PHASE2: cognitive surfaces for the UI ----------------------------

    def attention_summary(self) -> dict[str, Any]:
        """Counts only — enough for a badge, not an attention centre."""
        proposals = self.proposals.list_by_status(
            "PROPOSED", workspace_id=self.workspace_id, limit=200
        )
        patterns = self.memory.list_by_kind("PATTERN", workspace_id=self.workspace_id, limit=200)
        recent_learning = [p for p in patterns if p.status != "REJECTED"]
        return {
            "pending_proposals": len(proposals),
            "recent_learning": len(recent_learning),
            "attention_count": len(proposals),
        }

    def cognitive_home_state(self) -> dict[str, Any]:
        """One neutral seam for future Home/Core UI, so it doesn't have to
        fish across unrelated APIs. Counts and safe refs only."""
        last_run_id = self.last_run.run_id if self.last_run else None
        summary = self.events.run_summary(last_run_id) if last_run_id else {}
        derived = self._derive_core_status(last_run_id)
        return scrub_secrets(
            {
                "workspace_id": self.workspace_id,
                "runtime_state": derived.get("state") or self.state.value,
                "current_run": {
                    "run_id": last_run_id,
                    "provider": summary.get("final_provider"),
                    "model": summary.get("final_model"),
                    "final_status": summary.get("final_status"),
                    "history_integrity": (summary.get("history_integrity") or {}).get("status"),
                }
                if last_run_id
                else None,
                "active_inputs": {
                    "personal_context": len(summary.get("personal_context_used") or []),
                    "knowledge": len(summary.get("knowledge_used") or []),
                    "memory": len(summary.get("memory_used") or []),
                },
                "active_thread_id": self.active_thread_id,
                **self.attention_summary(),
            }
        )

    def create_procedure_candidate(
        self,
        *,
        title: str,
        content: str,
        evidence_case_ids: list[str],
        metadata: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """MVP-004 §10 — explicit, minimal seam. Never invoked automatically."""
        record = learning.create_procedure_candidate(
            memory=self.memory,
            workspace_id=self.workspace_id,
            title=title,
            content=content,
            evidence_case_ids=evidence_case_ids,
            metadata=metadata,
        )
        return record.to_safe_dict()

    # --- MVP-005: Self Review -> evidence-based Adjustment Proposal --------

    def run_self_review(
        self,
        *,
        source_run_ids: Optional[list[str]] = None,
        outcome_ids: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Deterministic, trust-gated Self Review. Never mutates source code,
        config, ModelRouter, Personal Context, or Knowledge — see
        sai.runtime.self_review module docstring. Proposal, not execution."""
        run_ids: list[str] = list(source_run_ids or [])
        for rid in run_ids:
            self._assert_run_owned(rid)
        for oid in outcome_ids or []:
            outcome = self.outcomes.get(oid)
            if outcome is None:
                raise PermissionError("outcome not found")  # same answer as a foreign one (OQ-030)
            self._assert_record_owned(outcome, kind=f"outcome {oid}")
            if outcome.origin != "RUN":
                raise ValueError("outcome has no run")  # ADR-065: a DAILY_REVIEW outcome is not run evidence
            if outcome.run_id not in run_ids:
                self._assert_run_owned(outcome.run_id)
                run_ids.append(outcome.run_id)
        if not run_ids:
            raise ValueError("source_run_ids or outcome_ids is required")

        review, proposal = self_review.generate_self_review(
            run_ids=run_ids,
            workspace_id=self.workspace_id,
            events=self.events,
            outcomes=self.outcomes,
            reviews=self.reviews,
            proposals=self.proposals,
        )
        return {
            "review": review.to_safe_dict(),
            "proposal": _proposal_view(proposal) if proposal else None,
        }

    def get_review(self, review_id: str) -> Optional[dict[str, Any]]:
        record = self.reviews.get(review_id)
        return record.to_safe_dict() if record and record.workspace_id == self.workspace_id else None

    def list_proposals(self, *, status: Optional[str] = None, limit: int = 20) -> list[dict[str, Any]]:
        if status:
            records = self.proposals.list_by_status(str(status).upper(), workspace_id=self.workspace_id, limit=limit)
        else:
            records = self.proposals.list_recent(limit, workspace_id=self.workspace_id)
        return [_proposal_view(p) for p in records]

    def get_proposal(self, proposal_id: str) -> Optional[dict[str, Any]]:
        record = self.proposals.get(proposal_id)
        return _proposal_view(record) if record and record.workspace_id == self.workspace_id else None

    def update_proposal_status(self, proposal_id: str, status: str) -> dict[str, Any]:
        """MVP-005 §14/§15 — the only allowed transition (APPROVED/REJECTED).
        Raises KeyError (not found) / ValueError (bad status, including
        APPLIED — that requires a future executor system, not this seam)."""
        existing = self.proposals.get(proposal_id)
        if existing is None:  # missing and foreign answer before the status is validated
            raise KeyError(proposal_id)
        self._assert_record_owned(existing, kind=f"proposal {proposal_id}")
        record = self_review.approve_or_reject_proposal(self.proposals, proposal_id, status)
        return _proposal_view(record)


def _proposal_view(record: Any) -> dict[str, Any]:
    """PROPOSAL-ZH-TW-001: the allow-listed sentence data only; every other metadata key stays inside."""
    out = record.to_safe_dict()
    out["metadata"] = self_review.public_metadata(out.get("metadata") or {})
    return out


def _host_of(url: str) -> str:
    from urllib.parse import urlsplit

    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def research_summary(rec: dict) -> dict:
    """LIVING-004B: what a message keeps about its research run — states,
    refs and reasons; never page text."""
    keep = ("url", "host", "title", "state", "failure_code", "acquisition_mode", "cite_id", "authority",
            "verification_state", "group", "fetched_at", "original_fetched_at", "included_at",
            "original_research_run_id", "content_hash", "trust", "candidate_status", "abandoned")
    return {
        "research_run_id": rec["research_run_id"], "state": rec["state"], "stop_reason": rec.get("stop_reason"),
        "trigger_origin": rec.get("trigger_origin"), "client_turn_id": rec.get("client_turn_id"),
        "request": str(rec.get("request") or "")[:300], "created_at": rec.get("created_at"),
        "terminal_at": rec.get("terminal_at"), "limitations": list(rec.get("limitations") or []),
        "sources": [{k: s.get(k) for k in keep if s.get(k) is not None} for s in rec.get("sources") or []],
        # LIVING-004D: claim-level evidence (checked short quotes, groups, model-derived
        # relations, limitations) — never page text.
        "claims": [{k: c.get(k) for k in ("claim", "status", "cite_ids", "relation_origin", "external_verification",
                                          "independent_sources", "supporting", "challenging", "context", "unmatched",
                                          "limitations", "unresolved") if k in c}
                   for c in rec.get("claims") or []],
        "usage": dict(rec.get("usage") or {}),
        "planned_sources": rec.get("planned_sources") or 0,
        "search": _search_summary(rec.get("search") or {}),
    }


def _search_summary(srch: dict) -> dict:
    """LIVING-004C: consent, refusal and every EXECUTED query (refused ones never left)."""
    audit = srch.get("audit") or []
    return {
        "requested": bool(srch.get("requested")), "refused": srch.get("refused"),
        "provider": (srch.get("consent") or {}).get("provider"),
        "max_searches": (srch.get("consent") or {}).get("max_searches"),
        "calls": srch.get("calls") or 0, "cost": srch.get("cost") or 0.0, "unit": srch.get("unit"),
        "unfetched_leads": srch.get("unfetched_leads") or 0,
        "standing_receipt": srch.get("standing_receipt"),
        "queries": [{"query": r["query"], "origin": r.get("origin"), "status": r.get("status"),
                     "billing_outcome": r.get("billing_outcome"), "sources": len(r.get("source_refs") or [])}
                    for r in audit if r.get("query")],
        "refused_queries": sum(1 for r in audit if r.get("status") == "REFUSED"),
    }

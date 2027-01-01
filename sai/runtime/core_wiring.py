"""Builds the stores and services of one SaiCore, in the order they depend on each other (SAI-274).

SaiCore declares each attribute's type; this module only assigns them.
"""

from __future__ import annotations

import os
from functools import partial
from typing import TYPE_CHECKING, Any, cast

from sai.attachments import AttachmentService
from sai.knowledge.personal_only import personal_only
from sai.knowledge.region_names import RegionNames, kept_regions
from sai.knowledge.source_alias import SourceAliasStore
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.models.routing import ModelRouter
from sai.runtime import librarian
from sai.runtime import research as research_mod
from sai.runtime import search as search_mod
from sai.runtime.about_you import AboutYouRepository
from sai.runtime.cognition_job import CognitionJobStore
from sai.runtime.cognition_worker import CognitionWorker, Workers
from sai.runtime.context import ContextAssembler
from sai.runtime.conversation import ConversationStore
from sai.runtime.domain_candidate import DomainCandidateStore
from sai.runtime.domain_formation import DomainFormationService
from sai.runtime.domain_placement import DomainPlacementStore
from sai.runtime.domain_signal import DomainSignalStore
from sai.runtime.growth_service import GrowthService
from sai.runtime.hints import HintStore
from sai.runtime.hybrid_retriever import HybridRetriever
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.outcome import OutcomeStore
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.query_rewrite import QueryRewriter
from sai.runtime.read_now import ReadNowService, cached_transcript, read_now_config, youtube_transcript_setting
from sai.runtime.research_service import ResearchService
from sai.runtime.research_store import ResearchStore
from sai.runtime.schema import RuntimeState
from sai.runtime.self_document import SelfNarrativeStore
from sai.runtime.self_portrait import PortraitService, PortraitStore
from sai.runtime.session import ConversationSession
from sai.runtime.stream import RuntimeEventPublisher
from sai.runtime.world_graph import PersonalWorldGraphService
from sai.runtime.world_reset import PersonalWorldResetService
from sai.runtime.world_router import PersonalWorldRouter, world_enabled_from_config
from sai.vocabulary import DEFAULT_WORKSPACE_ID

if TYPE_CHECKING:
    from sai.runtime.core import SaiCore, StateCallback


def wire(
    core: SaiCore,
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
    research_store: ResearchStore | None = None,
    persist_research: bool = False,
    search_adapter: Any | None = None,
    search_config: dict[str, Any] | None = None,
    search_budget: search_mod.SearchBudget | None = None,
    narratives: SelfNarrativeStore | None = None,
    persist_narratives: bool = False,
    about_you: AboutYouRepository | None = None,
    persist_about_you: bool = False,
    portrait: PortraitStore | None = None,
    persist_portrait: bool = False,
    answer_then_relate: bool | None = None,
    workspace_id: str = DEFAULT_WORKSPACE_ID,
) -> None:
    if development_mode is None:
        development_mode = os.environ.get("SAI_DEV_MODE", "1").strip() not in {
            "0",
            "false",
            "False",
            "no",
        }
    core.router = router or ModelRouter()
    core.session = session or ConversationSession()
    core.personal_context = (
        personal_context if personal_context is not None else PersonalContextStore(persist=persist_personal_context)
    )
    core.knowledge = knowledge if knowledge is not None else WorkspaceKnowledgeStore(persist=persist_knowledge)
    core.workspace_id = workspace_id
    # LIVING-003: growth borrows this runtime's router, so a growth pass follows the same routing rules.
    core.growth = (
        growth
        if growth is not None
        else GrowthService(
            workspace_id=core.workspace_id,
            knowledge=core.knowledge,
            router=core.router,
            enabled=(growth_enabled if growth_enabled is not None else (None if not prefer_mock else False)),
            persist=persist_knowledge,
        )
    )
    # WORLD-001B: domain formation shares self.world's enabled flag, one kill switch for the
    # Personal World pipeline. Built before self.world for WORLD-001E's existing-label dedup.
    core.domain_candidates = (
        domain_candidates if domain_candidates is not None else DomainCandidateStore(persist=persist_world)
    )
    core.world = (
        world
        if world is not None
        else PersonalWorldRouter(
            workspace_id=core.workspace_id,
            personal_context=core.personal_context,
            domain_signals=DomainSignalStore(persist=persist_world),
            domain_candidates=core.domain_candidates,
            router=core.router,
            enabled=(world_enabled if world_enabled is not None else world_enabled_from_config()),
        )
    )
    core.domain_placements = (
        domain_placements if domain_placements is not None else DomainPlacementStore(persist=persist_world)
    )
    core.domain_formation = (
        domain_formation
        if domain_formation is not None
        else DomainFormationService(
            workspace_id=core.workspace_id,
            personal_context=core.personal_context,
            domain_signals=core.world.domain_signals,
            domain_candidates=core.domain_candidates,
            knowledge_candidates=core.growth.candidates,
            domain_placements=core.domain_placements,
            enabled=core.world.enabled,
        )
    )
    core.world_graph = PersonalWorldGraphService(
        workspace_id=core.workspace_id,
        personal_context=core.personal_context,
        domain_candidates=core.domain_candidates,
        domain_placements=core.domain_placements,
        knowledge_candidates=core.growth.candidates,
    )
    core.about_you = about_you if about_you is not None else AboutYouRepository(persist=persist_about_you)
    core.portrait = PortraitService(core, portrait if portrait is not None else PortraitStore(persist=persist_portrait))
    # WORLD-001E.1: restarts Personal World formation if real-use data gets polluted.
    # Construction writes nothing to disk.
    core.world_reset = PersonalWorldResetService(
        workspace_id=core.workspace_id,
        personal_context=core.personal_context,
        domain_signals=core.world.domain_signals,
        domain_candidates=core.domain_candidates,
        domain_placements=core.domain_placements,
        growth_candidates=core.growth.candidates,
        growth_events=core.growth.growth,
        knowledge=core.knowledge,
        about_you=core.about_you,
        portrait=core.portrait.store,
    )
    # WORLD-001E.2: constructing the job ledger or the worker starts nothing; only the live server starts the worker.
    core.cognition_jobs = (
        cognition_jobs if cognition_jobs is not None else CognitionJobStore(persist=persist_cognition_jobs)
    )
    core.cognition_worker = CognitionWorker(core=core)
    if core.growth.domain_formation is None:
        core.growth.domain_formation = core.domain_formation
    core.narratives = narratives if narratives is not None else SelfNarrativeStore(persist=persist_narratives)
    # ADR-061: search and chat share one alias store. The write route sets the supplier, never the client.
    core.source_aliases = SourceAliasStore(persist=persist_knowledge)
    core.assembler = assembler or ContextAssembler(
        personal_context=core.personal_context,
        knowledge_retriever=KnowledgeRetriever(core.knowledge, aliases=core.source_aliases),
        workspace_id=core.workspace_id,
        growth=core.growth,
        query_rewriter=None if prefer_mock else QueryRewriter(core.router),
        about_you=core.about_you,
        portrait=core.portrait,
        answer_then_relate=(
            answer_then_relate if answer_then_relate is not None else librarian.answer_then_relate_from_config()
        ),
    )
    # RUNTIME-CHAT-002: Read-Now is off under prefer_mock, so no test touches the network.
    if read_now is None:
        cfg = read_now_config()
        read_now = ReadNowService(
            enabled=bool(cfg.get("enabled", True)) and not prefer_mock,
            model_transcript=youtube_transcript_setting(getattr(core.router, "settings", None), cfg)[0],
            persist=persist_read_now,
            transcript_lookup=partial(cached_transcript, workspace_id=core.workspace_id),
        )
    core.read_now = read_now
    # ADR-073: the Reflex shadow logs a provider's decision beside ours and never changes behavior.
    if reflex is None:
        from sai.runtime import reflex as reflex_mod

        reflex = reflex_mod.ReflexShadow(
            settings=getattr(core.router, "settings", None),
            allowed=not prefer_mock,
            path=reflex_mod.default_path() if persist_reflex else None,
        )
    core.reflex = reflex
    core.domain_formation.reflex = reflex
    core.attachments = attachments if attachments is not None else AttachmentService(persist=persist_attachments)
    from sai.knowledge.ingestion.collection import CollectionService

    core.collections = CollectionService(persist=persist_attachments)
    # LIVING-004B: construction closes any run a previous process left unfinished.
    # Research never resumes by itself.
    core.research = research_mod.ResearchService(research_store, persist=persist_research)
    # LIVING-004C (ADR-054): web search runs only when config enables it, the Workspace
    # permits it, a key is configured and the person consents per run.
    core.search_config = dict(search_config) if search_config is not None else search_mod.search_config()
    cfg = core.search_config
    core.search_adapter = search_adapter if search_adapter is not None else search_mod.build_adapter(cfg)
    if search_budget is None:
        from sai.paths import get_data_dir

        search_budget = search_mod.SearchBudget(
            get_data_dir() / "research" / "search_budget.jsonl" if persist_research else None,
            monthly_limit=float(cfg["monthly_budget"]),
            cost_per_search=float(cfg["cost_per_search"]),
            unit=str(cfg["budget_unit"]),
            provider=str(cfg["provider"]),
            workspace_id=core.workspace_id,
        )
    core.search_budget = search_budget
    # KNOWLEDGE-TRUST-002: background growth checks SOURCE_GROUNDED claims
    # against the text Read-Now actually acquired.
    if core.growth.material_resolver is None:
        core.growth.material_resolver = core.read_now.store.text_for
    # RUNTIME-CHAT-003B: growth also checks them against the attachment excerpts a turn showed.
    if core.growth.attachment_resolver is None:
        core.growth.attachment_resolver = lambda b: core.attachments.material_for(b, core.workspace_id)
    # RUNTIME-CHAT-003E: snapshot cleanup asks what durable state still
    # rests on a snapshot (Candidates of every status, unfinished jobs).
    core.attachments.lifecycle.snapshot_protectors.append(core._referenced_snapshots)
    # RUNTIME-CHAT-003C: images go only to the router's declared vision routes. Off under
    # prefer_mock, so no test sends an image to a real provider.
    if core.attachments.vision is None and not prefer_mock and (core.router.config.get("vision") or {}).get("enabled"):
        from sai.attachments.vision import VisionExtractor

        core.attachments.vision = VisionExtractor(core.router)
    core.development_mode = bool(development_mode)
    core.prefer_mock = prefer_mock
    core.allow_fallback = allow_fallback
    core._on_state_change = on_state_change
    core.events = events if events is not None else RuntimeEventPublisher(persist=persist_events)
    core.outcomes = outcomes if outcomes is not None else OutcomeStore(persist=persist_outcomes)
    core.hints = HintStore(persist=persist_outcomes)
    core.conversations = (
        conversations if conversations is not None else ConversationStore(persist=persist_conversations)
    )
    from sai.connectors.gdrive.adapter import HeldOriginals
    from sai.knowledge.ingestion.pipeline import default_staging_root
    from sai.knowledge.library import Library

    core.library = Library(
        core.workspace_id,
        root=core.knowledge.root,
        knowledge=core.knowledge,
        placements=core.domain_placements,
        domains=core.domain_candidates,
        candidates=getattr(core.growth, "candidates", None),
        conversations=core.conversations,
        staging_root=default_staging_root(),
    )
    cast(Any, core.collections).library = core.library
    core.library.leaving = core.knowledge.leaving = core.collections.leaving_ids
    core.library.unread, core.library.held = core.collections.unread, core.collections.held
    core.library.paths, core.library.saves = core.collections.paths, core.collections.saves
    core.library.choices = core.collections.known
    originals = HeldOriginals(core.collections.blobs.blob_path, core.library._staged.file)
    core.library.drive_original, core.library.same_size = originals, originals.same_size
    core.library.aliases = core.source_aliases
    core.assembler.taken_away = core.library.taken_away
    core.assembler.says = lambda concept_id, name: personal_only(core.library).says(concept_id, name)
    core.assembler.region_name = lambda region_id, name: RegionNames(core.library).said(region_id, name)
    core.assembler.source_name = core.library.display_title
    if getattr(core.assembler, "knowledge_retriever", None) is not None:
        retriever = cast(Any, core.assembler.knowledge_retriever)
        retriever.withdrawn, retriever.taken_away = core.library.withdrawn_refs, core.library.all_taken_away
    from sai.knowledge.archive_export import ArchiveExport

    def _archive_upload(source: Any) -> tuple[str, Any] | None:
        found = core.collections.original_to_export(core.workspace_id, str(getattr(source, "uri", "") or ""))
        if found is None:
            return None
        blob, name = found
        return name, blob

    # ADR-116: optional copy of originals. Off until Settings turns it on.
    core.library.archive_export = ArchiveExport(core.library, _archive_upload)
    core.domain_candidates.on_change = core.library.archive_export.request_sync
    core.domain_placements.on_change = core.library.archive_export.request_sync
    if getattr(core.library.candidates, "on_change", False) is None:
        core.library.candidates.on_change = core.library.archive_export.request_sync
    core.library.archive_export.request_sync()
    # LIB-IDEAL-004: domain formation reads stored folder keys as the document they came from.
    core.domain_formation.key_resolver = core.key_resolver
    core.world_graph.key_resolver = core.key_resolver
    core.world_graph.region_index = core.library.region_index
    core.library.notes = lambda ws: core.personal_context.list_all(workspace_id=ws)
    core.world_graph.shown = lambda rows: personal_only(core.library).candidates(rows)
    core.world.kept_notes = lambda: personal_only(core.library).kept_notes
    core.reflex.taken_back = lambda names: any(map(RegionNames(core.library).taken_back, names.keys(), names.values()))
    core.world.kept_regions = core.domain_formation.kept_regions = lambda: kept_regions(core.library)
    if hasattr(core.growth, "key_resolver"):
        core.growth.key_resolver = core.key_resolver
        core.growth.withdrawn = core.library.withdrawn_refs
        core.growth.taken_away = core.library.all_taken_away
        core.library.gone_concepts = core.growth.concepts_taken_away
        core.growth.told = lambda rows, only_gone: personal_only(core.library).for_models(rows, only_gone)
        core.growth.own = lambda: personal_only(core.library).own
    from sai.knowledge.library_reorg import LibraryReorg

    # LIBRARY-REORG-001 (ADR-126 point 12): placement suggestions only; the Owner accepts.
    core.library_reorg = LibraryReorg(core.library, router=getattr(core, "router", None))
    from sai.knowledge.library_jobs import LibraryJobs

    # LIBRARY-JOBS-001: jobs under an Owner grant. Recovery only reads and marks rows;
    # the worker starts with the other workers (AutoGrowth.start) or from a library route, never here.
    core.library_jobs = LibraryJobs(core.library_reorg)
    core.library_jobs.on_finish = lambda job: core.note_job(
        "reorganise",
        job["state"] == "SUCCEEDED" or (job["state"] == "PARTIAL" and job.get("reason") == "batches_failed"),
        job["id"],
        {"view": "reorg"},
    )
    from sai.models import embedding

    # ADR-108: lexical plus embedding candidates, reranked, under a Library grant. The lexical
    # retriever stays inside it as the fallback; with no grant it answers alone and sends nothing.
    if getattr(core.assembler, "knowledge_retriever", None) is not None:
        from sai.runtime import retrieval_service

        engine = embedding.from_router(core.router)
        core.assembler.hybrid_retriever = core.library_jobs.retrieval = HybridRetriever(
            cast(KnowledgeRetriever, core.assembler.knowledge_retriever),
            embedder=engine,
            index_root=core.knowledge.root.parent / "vector_index",
            permit=core.library_jobs.retrieval_permit,
            service=retrieval_service.local(engine),
            may_install=core.library_jobs.retrieval_may_install,
            entries=lambda: core.personal_context.list_active(workspace_id=core.workspace_id),
        )
    core.assembler.retrieval_budget = core._retrieval_budget
    core.research_service = ResearchService(core)
    from sai.knowledge.auto_growth import AutoGrowth

    core.auto_growth = core.library_jobs.auto_growth = AutoGrowth(core)
    from sai.runtime.staged_activation import StagedActivation

    # Growth and organising write the stores a world reset replaces, so the workers pause around one.
    core.workers = core.world_reset.worker = Workers(
        core.cognition_worker, core.auto_growth, StagedActivation(core), core.library_jobs
    )
    core.world_reset.before_replace = core.library_jobs.leave_to_the_person
    try:
        core.library_jobs.recover()
    except Exception:
        import logging

        logging.getLogger("sai.runtime.core").exception("library job recovery failed")
    core.state = RuntimeState.IDLE
    core.last_run = None

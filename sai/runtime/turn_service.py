"""One chat turn up to the model answer: context, retrieval budget, the call, relate.

SaiCore forwards to this service (SAI-274). It reads core state through `self.core` at call
time, so a test that swaps a core attribute or `core.handle` still takes effect.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from sai.attachments import reading as file_reading
from sai.models.call_log import call_scope, stage_ended_with, turn_scope
from sai.models.egress import stays_here
from sai.models.schema import DEFAULT_MAX_OUTPUT_TOKENS, ModelRequest, ModelResponse
from sai.runtime import librarian
from sai.runtime.answer_shape import split_follow_ups
from sai.runtime.classify import classify_capability
from sai.runtime.events import EntityRef, RuntimeEventType
from sai.runtime.knowledge_retriever import char_budget_for
from sai.runtime.schema import RuntimeState, SaiRequest, SaiResponse, SaiRun, _utcnow
from sai.runtime.session import ConversationSession
from sai.runtime.turn_stream import StageName, current_turn_stream

if TYPE_CHECKING:
    from sai.runtime.core import SaiCore


class TurnService:
    def __init__(self, core: SaiCore) -> None:
        self.core = core

    def _handle_turn(self, request: SaiRequest, session: ConversationSession) -> SaiResponse:
        run = SaiRun(request_id=request.request_id, status=RuntimeState.RECEIVING.value)
        with turn_scope(self.core.router, run_id=run.run_id, turn_id=request.metadata.get("_turn_id")):
            response = self._run_turn(request, run, session)
            stage_ended_with(response)
            return response

    def _run_turn(self, request: SaiRequest, run: SaiRun, session: ConversationSession) -> SaiResponse:
        started = time.perf_counter()
        self.core.last_run = run

        try:
            turn_stream = current_turn_stream.get()
            self.core._emit_state(RuntimeState.RECEIVING, request_id=request.request_id)
            run.state_trace.append(RuntimeState.RECEIVING.value)
            self.core._emit_event(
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
                self.core._emit_event(
                    run,
                    RuntimeEventType.CORE_RUN_FAILED,
                    status="error",
                    error="empty input",
                )
                self.core._emit_state(RuntimeState.ERROR, run_id=run.run_id)
                return SaiResponse(
                    run_id=run.run_id,
                    text="",
                    status="error",
                    errors=list(run.errors),
                    run=run,
                )

            if turn_stream is not None:
                turn_stream.stage(StageName.RETRIEVING)
            self.core._emit_state(RuntimeState.UNDERSTANDING, request_id=request.request_id)
            run.state_trace.append(RuntimeState.UNDERSTANDING.value)

            capability = classify_capability(request.input, explicit=request.capability)
            run.selected_capability = capability
            self.core._emit_event(
                run,
                RuntimeEventType.CORE_CAPABILITY_SELECTED,
                status="ok",
                entity_ref=EntityRef(type="core_module", id="core.sai"),
                capability=capability,
                explicit=bool(request.capability),
            )

            # LIVING-004B: an explicitly requested research turn plans, then reads
            # up to 8 of the person's links instead of Read-Now's 2.
            research = self.core.research_service._research_begin(run, request)
            if research is not None:
                file_reads = self.core._read_attachments(run, request)
                read_sources = self.core.research_service._research_acquire(research, run, request, file_reads)
            else:
                read_sources = self.core._read_now(run, request)
                file_reads = self.core._read_attachments(run, request)
            assembled = self.core.assembler.assemble(request, session, read_sources=read_sources, file_reads=file_reads)
            run.read_sources = list(assembled.read_sources)
            run.attachment_reads = list(assembled.attachment_reads)
            run.personal_context_used = list(assembled.personal_context_ids)
            run.knowledge_used = list(assembled.knowledge_used)
            run.knowledge_sources_used = list(assembled.knowledge_sources_used)
            run.knowledge_types_used = list(assembled.knowledge_types_used)
            run.knowledge_basis = list(assembled.knowledge_basis)
            run.citation_catalog = list(assembled.citation_catalog)
            run.candidates_used = list(assembled.candidates_used)
            run.about_you_used = assembled.about_you_used
            run.portrait_used = assembled.portrait_used
            if assembled.retrieval:
                run.metadata["retrieval"] = assembled.retrieval
            if research is not None:
                self.core.research_service._research_ledger(research, run, assembled, read_sources)
            self.core._emit_event(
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
                query_rewrite=assembled.query_rewrite,
                **({"retrieval": assembled.retrieval} if assembled.retrieval else {}),
                read_sources=[
                    {"kind": s["kind"], "status": s["status"], "host": s["host"]} for s in assembled.read_sources
                ],
                attachment_reads=[
                    {
                        "kind": a["kind"],
                        "status": a["status"],
                        "reused": a["reused"],
                        "pages_shown": len(a["pages_shown"]),
                        "chars_shown": a["chars_shown"],
                    }
                    for a in assembled.attachment_reads
                ],
            )

            if turn_stream is not None:
                cite_ids = file_reading.draft_cite_ids(run.citation_catalog or [])
                turn_stream.stage(StageName.PREPARING, cite_ids=cite_ids)
            self.core._emit_state(
                RuntimeState.ROUTING,
                capability=capability,
                prefer_mock=self.core.prefer_mock or self.core.development_mode,
            )
            run.state_trace.append(RuntimeState.ROUTING.value)

            provider_hint: str | None = None
            if request.metadata.get("provider"):
                provider_hint = str(request.metadata["provider"])
            elif self.core.prefer_mock:
                provider_hint = "mock"

            self.core._emit_event(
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

            self.core._emit_state(RuntimeState.WAITING_MODEL, provider=provider_hint or "auto")
            run.state_trace.append(RuntimeState.WAITING_MODEL.value)

            def on_attempt(info: dict[str, Any]) -> None:
                phase = info.get("phase")
                pname = str(info.get("provider") or "unknown")
                pref = EntityRef(type="model_provider", id=f"provider.{pname}")
                if phase == "start":
                    self.core._emit_event(
                        run,
                        RuntimeEventType.MODEL_PROVIDER_SELECTED,
                        status="ok",
                        entity_ref=pref,
                        provider=pname,
                        model=info.get("model"),
                        preferred_provider=info.get("preferred_provider"),
                        capability=capability,
                        **({"model_switch": info["model_switch"]} if info.get("model_switch") else {}),
                    )
                    self.core._emit_event(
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
                        self.core._emit_event(
                            run,
                            RuntimeEventType.MODEL_REQUEST_COMPLETED,
                            status="ok",
                            entity_ref=pref,
                            provider=pname,
                            local=stays_here(self.core.router, pname),
                            model=info.get("model"),
                            latency_ms=info.get("latency_ms"),
                            capability=capability,
                        )
                    else:
                        self.core._emit_event(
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

            before_chunks = turn_stream.chunk_count if turn_stream is not None else 0
            call_kwargs: dict[str, Any] = {}
            if turn_stream is not None and not turn_stream.aborted:
                call_kwargs = {"on_chunk": turn_stream.chunk, "should_stop": turn_stream.stopping}
            with call_scope(stage="answer"):
                if turn_stream is not None and turn_stream.aborted:
                    # The client left during retrieval. Do not start a provider call.
                    model_resp = ModelResponse(
                        text="",
                        provider=provider_hint or "",
                        model="",
                        status="ok",
                        metadata={"stopped": True},
                    )
                elif research is not None:
                    # LIVING-004B.1: synthesis is inside the research deadline too.
                    def live_attempt(info: dict[str, Any]) -> None:
                        if not research.abandoned:
                            on_attempt(info)

                    model_resp = self.core.research_service._research_answer(
                        research,
                        request,
                        lambda: self.core.router.generate_request(
                            model_req,
                            provider=provider_hint,
                            allow_fallback=self.core.allow_fallback,
                            on_attempt=live_attempt,
                            **call_kwargs,
                        ),
                    )
                    self.core.research_service._research_finish(research, request, model_resp)
                else:
                    deadline = getattr(self.core.router, "chat_deadline_seconds", None)
                    model_resp = self.core.router.generate_request(
                        model_req,
                        provider=provider_hint,
                        allow_fallback=self.core.allow_fallback,
                        on_attempt=on_attempt,
                        **call_kwargs,
                        **({"deadline_s": deadline()} if deadline else {}),
                    )
                stage_ended_with(model_resp)
            # A provider that does not stream returns the whole answer. Send it as one chunk,
            # unless the client already left or the provider itself stopped mid-answer.
            if (
                turn_stream is not None
                and not turn_stream.aborted
                and not (model_resp.metadata or {}).get("stopped")
                and model_resp.status == "ok"
                and model_resp.text
                and turn_stream.chunk_count == before_chunks
            ):
                turn_stream.chunk(model_resp.text)
            cut = bool((model_resp.metadata or {}).get("stopped"))
            if turn_stream is not None:
                turn_stream.seal()
            if cut:
                model_resp.metadata = {**(model_resp.metadata or {}), "stopped": True}
                relate = None
            else:
                # RUNTIME-ANSWER-THEN-RELATE-001 §5: after the answer, before finalize.
                relate = (
                    None if research is not None else self._relate(run, request, assembled, model_resp, provider_hint)
                )
            response = self.core._finalize(request, run, model_resp, started, session, relate=relate)
            if research is not None:
                response.metadata["research"] = self.core.research_service._research_summary(research, response)
            return response

        except Exception as exc:
            from sai.models.secrets import redact

            run.status = RuntimeState.ERROR.value
            run.completed_at = _utcnow()
            run.timing_ms = (time.perf_counter() - started) * 1000
            run.errors.append(redact(str(exc)))
            run.state_trace.append(RuntimeState.ERROR.value)
            self.core._emit_event(
                run,
                RuntimeEventType.CORE_RUN_FAILED,
                status="error",
                error=run.errors[-1],
            )
            self.core._emit_state(RuntimeState.ERROR, run_id=run.run_id, error=run.errors[-1])
            return SaiResponse(
                run_id=run.run_id,
                text="",
                status="error",
                errors=list(run.errors),
                run=run,
            )

    def _relate(
        self, run: Any, request: SaiRequest, assembled: Any, model_resp: ModelResponse, provider_hint: str | None
    ) -> dict[str, Any] | None:
        if not getattr(self.core.assembler, "answer_then_relate", False):
            return None
        catalog = list(getattr(assembled, "relate_catalog", None) or [])
        gone = self.core.assembler.taken_away([str(row.get("source_id") or "") for row in catalog])
        catalog = [row for row in catalog if row.get("source_id") not in gone]
        if model_resp.status != "ok" or not (model_resp.text or "").strip():
            return librarian.skipped("no_answer", len(catalog))
        if not librarian.catalogue_rows(catalog):
            return librarian.skipped("empty_catalogue")
        deadline = getattr(self.core.router, "librarian_deadline_seconds", None)
        self.core._emit_event(run, RuntimeEventType.LIBRARIAN_STARTED, status="ok")
        t0 = time.perf_counter()
        result = librarian.judge(
            self.core.router,
            request.input,
            split_follow_ups(model_resp.text)[0],
            catalog,
            provider=provider_hint,
            allow_fallback=self.core.allow_fallback,
            deadline_s=deadline() if deadline else None,
        )
        self.core._emit_event(
            run,
            RuntimeEventType.LIBRARIAN_COMPLETED,
            status="ok" if result.get("ran") else "skipped",
            provider=result.get("provider"),
            model=result.get("model"),
            latency_ms=round((time.perf_counter() - t0) * 1000),
            outcome="ran" if result.get("ran") else "skipped",
            reason=result.get("reason"),
        )
        return result

    def _retrieval_budget(self, request: SaiRequest) -> dict[str, Any]:
        name = (request.metadata or {}).get("provider") or ("mock" if self.core.prefer_mock else None)
        model = None
        if not name:
            pick = getattr(self.core.router, "active_answer_route", None)
            route = (pick() if callable(pick) else None) or {}
            name, model = route.get("provider"), route.get("model")
        provider = (getattr(self.core.router, "providers", None) or {}).get(name) if name else None
        if model is None:
            model = getattr(provider, "model", None)
        lookup = getattr(provider, "context_window", None)
        window = lookup(model or "") if callable(lookup) else None
        return {
            "budget_provider": name,
            "budget_model": model,
            "context_window": window,
            "char_budget": char_budget_for(window),
        }

"""A turn after the model answered: citations, fallback rules, the response and its events.

SaiCore forwards to this service (SAI-274). It reads core state through `self.core` at call
time, so a test that swaps a core attribute or `core.handle` still takes effect.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from sai.attachments import reading as file_reading
from sai.model_json import has_answer
from sai.models.schema import DEFAULT_MAX_OUTPUT_TOKENS, ModelRequest, ModelResponse, ProviderErrorCode
from sai.models.secrets import scrub_secrets
from sai.runtime import librarian
from sai.runtime.answer_shape import source_mix, split_follow_ups
from sai.runtime.citations import finalize_citations
from sai.runtime.events import EntityRef, RuntimeEventType
from sai.runtime.hybrid_retriever import retrieval_notice
from sai.runtime.knowledge_retriever import char_budget_for
from sai.runtime.schema import RuntimeState, SaiRequest, SaiResponse, SaiRun, _utcnow
from sai.runtime.session import ConversationSession

if TYPE_CHECKING:
    from sai.runtime.core import SaiCore


CLOUD_PROVIDERS = frozenset({"anthropic", "openai", "cloud_openai_compatible"})

DEV_FALLBACK_PROVIDERS = frozenset({"mock"})


def _about_you_used(value: dict[str, Any] | None) -> dict[str, Any]:
    return {"about_you_used": value} if value else {}


def _portrait_used(value: dict[str, Any] | None) -> dict[str, Any]:
    return {"portrait_used": value} if value else {}


def note_fewer_sources(
    switches: list[dict[str, Any]], retrieval: Any, providers: dict[str, Any]
) -> list[dict[str, Any]]:
    """Marks a switch whose skipped models would have read more sources than this turn's budget allowed.

    The budget follows the route expected to answer, so a cooling main route also shrinks what Sai reads.
    The row then names the skipped route with the largest window, the one whose skip cut the sources."""
    used = (retrieval or {}).get("char_budget")

    def budget(miss: dict[str, Any]) -> int:
        lookup = getattr(providers.get(str(miss.get("provider"))), "context_window", None)
        window = lookup(miss.get("from") or "") if callable(lookup) else None
        return char_budget_for(window) if isinstance(window, int) else 0

    out = []
    for row in switches:
        widest = max(row.get("skipped") or [row], key=budget)
        fewer = isinstance(used, int) and budget(widest) > used
        out.append({**row, **widest, "fewer_sources": True} if fewer else dict(row))
    return out


def _shown_retrieval(trace: Any) -> dict[str, Any]:
    notice = retrieval_notice(trace)
    return {"retrieval": notice} if notice else {}


#: Turn metadata a saved message keeps only when set. LIVING-004B: research is the summary, no page text.
#: SAI-581: error_code lets a reload explain a failed turn.
_KEPT_WHEN_SET = (
    "source_mix",
    "follow_ups",
    "relate",
    "discovery",
    "model_switches",
    "research",
    "error_code",
    "stopped",
)


class TurnFinalize:
    def __init__(self, core: SaiCore) -> None:
        self.core = core

    def _finalize(
        self,
        request: SaiRequest,
        run: SaiRun,
        model_resp: ModelResponse,
        started: float,
        owning_session: ConversationSession | None = None,
        relate: dict[str, Any] | None = None,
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
            warnings.append("Development fallback active — mock output is not a real cloud model answer.")

        if preferred and preferred in CLOUD_PROVIDERS and final in DEV_FALLBACK_PROVIDERS:
            degraded = True
            warnings.append("Configured cloud providers are currently unavailable; using development fallback.")

        if model_resp.status != "ok" or model_resp.error:
            # #25: the development rescue must respect the same provider pin
            # as the router, including the implicit mock pin from prefer_mock.
            provider_pinned = not self.core.allow_fallback and bool(
                request.metadata.get("provider") or self.core.prefer_mock
            )
            if self.core.development_mode and not provider_pinned and final not in DEV_FALLBACK_PROVIDERS:
                mock = self.core.router.providers.get("mock")
                if mock is not None:
                    self.core._emit_event(
                        run,
                        RuntimeEventType.MODEL_PROVIDER_SELECTED,
                        status="ok",
                        entity_ref=EntityRef(type="model_provider", id="provider.mock"),
                        provider="mock",
                        model="mock-v0",
                        development_fallback=True,
                        capability=run.selected_capability,
                    )
                    self.core._emit_event(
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
                    warnings.append("Configured cloud providers are currently unavailable; using development fallback.")
                    # RUNTIME-SETTINGS-002: the router's account of why every real route failed is the
                    # only thing that explains a mock answer, so it carries over.
                    carried: dict[str, Any] = {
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
                    self.core._emit_event(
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
        retrieval_trace = run.metadata.get("retrieval")
        run.metadata = scrub_secrets(
            {
                "router_metadata": meta,
                "attempted_providers": meta.get("attempted_providers"),
                "attempts": meta.get("attempts"),
                "failure_code": meta.get("failure_code"),
                "failed_provider": meta.get("failed_provider"),
                "mock": bool(model_resp.mock),
                **(
                    {
                        "model_switches": note_fewer_sources(
                            meta["model_switches"], retrieval_trace, getattr(self.core.router, "providers", None) or {}
                        )
                    }
                    if meta.get("model_switches")
                    else {}
                ),
                **({"retrieval": retrieval_trace} if retrieval_trace else {}),
            }
        )

        if model_resp.status == "ok" and not meta.get("stopped"):
            # The citation step can drop everything, for example an answer that was one made-up source.
            answer = split_follow_ups(model_resp.text or "")[0]
            shown = finalize_citations(answer, list(run.citation_catalog or []))[0]
            if not has_answer(shown, truncated=model_resp.truncated):
                model_resp.status = "error"
                model_resp.error = "the model returned an empty answer"
                model_resp.error_code = ProviderErrorCode.EMPTY_ANSWER.value

        if model_resp.status != "ok" and not development_fallback:
            run.status = RuntimeState.ERROR.value
            if model_resp.error:
                run.errors.append(model_resp.error)
            self.core._emit_event(
                run,
                RuntimeEventType.CORE_RUN_FAILED,
                status="error",
                entity_ref=EntityRef(type="core_module", id="core.sai"),
                provider=model_resp.provider,
                model=model_resp.model,
                error_code=model_resp.error_code,
                error=model_resp.error,
            )
            self.core._emit_state(RuntimeState.ERROR, run_id=run.run_id)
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
                        "candidates_used": run.candidates_used,
                    }
                ),
                run=run,
            )

        self.core._emit_state(RuntimeState.RESPONDING, provider=model_resp.provider)
        run.state_trace.append(RuntimeState.RESPONDING.value)
        self.core._emit_event(
            run,
            RuntimeEventType.CORE_RESPONSE_STARTED,
            status="ok",
            entity_ref=EntityRef(type="core_module", id="core.sai"),
            provider=model_resp.provider,
            model=model_resp.model,
            development_fallback=development_fallback,
        )

        text = model_resp.text or ""
        # A stopped turn keeps the text the provider had already sent. Citations and the
        # other complete-answer steps run only when the model finished.
        stopped = bool(meta.get("stopped"))
        follow_ups: list[Any] = []
        citations: list[Any] = []
        if not stopped:
            # RUNTIME-CHAT-001: provenance stays on knowledge_basis, so the transcript and the UI never show RAG syntax.
            # RUNTIME-CHAT-003B: a PDF page citation must name the page the claim's figures are on.
            text, repointed = file_reading.repoint_page_citations(
                text,
                list(run.citation_catalog or []),
                lambda e: self.core.attachments.material_for(e, self.core.workspace_id),
            )
            if repointed:
                warnings.append(
                    "re-pointed page citation(s): "
                    + ", ".join(f"{m['from']}(p.{m['page_from']})->{m['to']}(p.{m['page_to']})" for m in repointed[:8])
                )
            text, follow_ups = split_follow_ups(text)
            if model_resp.truncated:
                follow_ups = []
            text, citations, rejected_cites = finalize_citations(text, list(run.citation_catalog or []))
            if rejected_cites:
                warnings.append("dropped unknown citation marker(s): " + ", ".join(rejected_cites[:8]))
        # F01: self.session may now be another thread's, which would leak this turn into it.
        session = owning_session if owning_session is not None else self.core.session
        session.append("user", request.input, run_id=run.run_id)
        session.append("assistant", text, run_id=run.run_id)

        self.core._emit_event(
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
            self.core._emit_event(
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

        self.core._emit_event(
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
            **({"answer_then_relate": librarian.summary(relate)} if relate else {}),
        )

        final_state = RuntimeState.DEGRADED if degraded else RuntimeState.COMPLETED
        run.status = final_state.value
        run.state_trace.append(final_state.value)
        self.core._emit_state(final_state, run_id=run.run_id, development_fallback=development_fallback)

        # REALUSE-CORR-001: an answer the provider cut off must not look like a finished reply.
        if model_resp.truncated:
            warnings.append("回答因長度限制中止 — the model reached its output budget before finishing.")

        status_label = "degraded" if degraded else "ok"
        from sai.runtime.discovery import safe_collect

        matched = (run.metadata.get("retrieval") or {}).get("matched_sources")
        _discovery = (
            []
            if stopped
            else safe_collect(
                self.core,
                request.input or "",
                [{"source_id": s} for s in matched] if matched else list(getattr(run, "knowledge_basis", None) or []),
            )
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
                    "finish_reason": model_resp.finish_reason,
                    "truncated": bool(model_resp.truncated),
                    **({"stopped": True} if stopped else {}),
                    "max_tokens": request.max_tokens or DEFAULT_MAX_OUTPUT_TOKENS,
                    "development_fallback": development_fallback,
                    "personal_context_used": run.personal_context_used,
                    "knowledge_basis": run.knowledge_basis,
                    "candidates_used": run.candidates_used,
                    **_about_you_used(run.about_you_used),
                    **_portrait_used(run.portrait_used),
                    "citations": citations,
                    **({} if development_fallback else {"source_mix": source_mix(citations)}),
                    **({"follow_ups": follow_ups} if follow_ups and not development_fallback else {}),
                    "read_sources": run.read_sources,
                    "attachment_reads": run.attachment_reads,
                    # RUNTIME-ANSWER-THEN-RELATE-001: kept apart from `citations`, the model's own [S#].
                    **({"relate": relate} if relate else {}),
                    # TRIGGERED-DISCOVERY-001: at most two cross-domain hints. No model call.
                    **({"discovery": _discovery} if _discovery else {}),
                    **(
                        {"model_switches": run.metadata["model_switches"]} if run.metadata.get("model_switches") else {}
                    ),
                    **_shown_retrieval(run.metadata.get("retrieval")),
                }
            ),
            run=run,
        )

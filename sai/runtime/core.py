"""Sai Core interaction runtime — owns semantics; ModelRouter owns providers."""

from __future__ import annotations

import os
import time
from typing import Any, Callable, Optional

from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse
from sai.models.secrets import scrub_secrets
from sai.runtime.classify import classify_capability
from sai.runtime.context import ContextAssembler
from sai.runtime.schema import (
    RuntimeState,
    SaiRequest,
    SaiResponse,
    SaiRun,
    _utcnow,
)
from sai.runtime.session import ConversationSession

StateCallback = Callable[[RuntimeState, dict[str, Any]], None]

CLOUD_PROVIDERS = frozenset({"anthropic", "openai", "cloud_openai_compatible"})
DEV_FALLBACK_PROVIDERS = frozenset({"mock"})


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
        self.assembler = assembler or ContextAssembler()
        self.development_mode = bool(development_mode)
        self.prefer_mock = prefer_mock
        self.allow_fallback = allow_fallback
        self._on_state_change = on_state_change
        self.state = RuntimeState.IDLE
        self.last_run: Optional[SaiRun] = None

    def _emit(self, state: RuntimeState, **metadata: Any) -> None:
        self.state = state
        if self._on_state_change is not None:
            self._on_state_change(state, scrub_secrets(metadata))

    def clear_session(self) -> None:
        self.session.clear()
        self._emit(RuntimeState.IDLE, event="session_cleared")

    def handle(self, request: SaiRequest) -> SaiResponse:
        """Execute one Sai Core turn."""
        run = SaiRun(request_id=request.request_id, status=RuntimeState.RECEIVING.value)
        started = time.perf_counter()
        self.last_run = run

        try:
            self._emit(RuntimeState.RECEIVING, request_id=request.request_id)
            run.state_trace.append(RuntimeState.RECEIVING.value)

            if not (request.input or "").strip():
                run.status = RuntimeState.ERROR.value
                run.completed_at = _utcnow()
                run.errors.append("empty input")
                self._emit(RuntimeState.ERROR, run_id=run.run_id)
                return SaiResponse(
                    run_id=run.run_id,
                    text="",
                    status="error",
                    errors=list(run.errors),
                    run=run,
                )

            self._emit(RuntimeState.UNDERSTANDING, request_id=request.request_id)
            run.state_trace.append(RuntimeState.UNDERSTANDING.value)

            capability = classify_capability(request.input, explicit=request.capability)
            run.selected_capability = capability

            assembled = self.assembler.assemble(request, self.session)

            self._emit(
                RuntimeState.ROUTING,
                capability=capability,
                prefer_mock=self.prefer_mock or self.development_mode,
            )
            run.state_trace.append(RuntimeState.ROUTING.value)

            provider_hint: Optional[str] = None
            if self.prefer_mock:
                provider_hint = "mock"
            elif request.metadata.get("provider"):
                provider_hint = str(request.metadata["provider"])

            model_req = ModelRequest(
                prompt=assembled.prompt,
                system=assembled.system,
                capability=capability,
                max_tokens=request.max_tokens or 512,
                metadata={
                    "sai_request_id": request.request_id,
                    "sai_run_id": run.run_id,
                    "selected_context": bool(assembled.selected_context_included),
                },
            )

            self._emit(RuntimeState.WAITING_MODEL, provider=provider_hint or "auto")
            run.state_trace.append(RuntimeState.WAITING_MODEL.value)

            model_resp = self.router.generate_request(
                model_req,
                provider=provider_hint,
                allow_fallback=self.allow_fallback,
            )
            return self._finalize(request, run, model_resp, started)

        except Exception as exc:  # noqa: BLE001
            from sai.models.secrets import redact

            run.status = RuntimeState.ERROR.value
            run.completed_at = _utcnow()
            run.timing_ms = (time.perf_counter() - started) * 1000
            run.errors.append(redact(str(exc)))
            run.state_trace.append(RuntimeState.ERROR.value)
            self._emit(RuntimeState.ERROR, run_id=run.run_id, error=run.errors[-1])
            return SaiResponse(
                run_id=run.run_id,
                text="",
                status="error",
                errors=list(run.errors),
                run=run,
            )

    def _finalize(
        self,
        request: SaiRequest,
        run: SaiRun,
        model_resp: ModelResponse,
        started: float,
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
            # Last-resort: in development mode, force mock if cloud path failed hard
            if self.development_mode and final not in DEV_FALLBACK_PROVIDERS:
                mock = self.router.providers.get("mock")
                if mock is not None:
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
                    meta = dict(model_resp.metadata or {})
                    meta["preferred_provider"] = preferred
                    meta["final_provider"] = "mock"
                    meta["degraded"] = True
                    meta["development_fallback"] = True
                    model_resp.metadata = meta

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
                "failure_code": meta.get("failure_code"),
                "failed_provider": meta.get("failed_provider"),
                "mock": bool(model_resp.mock),
            }
        )

        if model_resp.status != "ok" and not development_fallback:
            run.status = RuntimeState.ERROR.value
            if model_resp.error:
                run.errors.append(model_resp.error)
            self._emit(RuntimeState.ERROR, run_id=run.run_id)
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
                metadata=scrub_secrets({"error_code": model_resp.error_code}),
                run=run,
            )

        self._emit(RuntimeState.RESPONDING, provider=model_resp.provider)
        run.state_trace.append(RuntimeState.RESPONDING.value)

        text = model_resp.text or ""
        if development_fallback and not text.startswith("[mock]") and model_resp.mock:
            # Keep mock marker visible if provider already includes it
            pass

        # Record conversational continuity (not long-term Memory)
        self.session.append("user", request.input, run_id=run.run_id)
        self.session.append("assistant", text, run_id=run.run_id)

        final_state = RuntimeState.DEGRADED if degraded else RuntimeState.COMPLETED
        run.status = final_state.value
        run.state_trace.append(final_state.value)
        self._emit(final_state, run_id=run.run_id, development_fallback=development_fallback)

        status_label = "degraded" if degraded else "ok"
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
                    "development_fallback": development_fallback,
                }
            ),
            run=run,
        )

    def safe_status(self) -> dict[str, Any]:
        """Safe runtime status for CLI / UI — never includes API keys."""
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

        core_status = "DEGRADED" if self.development_mode or self.state == RuntimeState.DEGRADED else "READY"
        # If any cloud configured, surface DEGRADED when last run used mock
        if self.last_run and self.last_run.development_fallback:
            core_status = "DEGRADED"

        return scrub_secrets(
            {
                "sai_core": core_status,
                "state": self.state.value,
                "development_mode": self.development_mode,
                "prefer_mock": self.prefer_mock,
                "conversation_turns": self.session.turn_count(),
                "providers": providers,
                "last_run": self.last_run.to_safe_dict() if self.last_run else None,
            }
        )

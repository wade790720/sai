"""The router a standing-grant run sends through: every request is checked and counted before it leaves."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

_log = logging.getLogger(__name__)

REFUSED = frozenset(
    {"QUOTA_EXHAUSTED", "RATE_LIMITED", "INVALID_MODEL", "AUTH_FAILED", "BILLING_REQUIRED", "NOT_CONFIGURED"}
)
ANSWERED_BADLY = frozenset({"MALFORMED", "EMPTY_ANSWER", "INVALID_REQUEST", "VISION_UNSUPPORTED"})


class Stopped(RuntimeError):
    """The guard let no request out."""


class PromptChanged(RuntimeError):
    """The person took a source away while the request waited for the queue. Nothing left: build the prompt again."""


class _Guard:
    #: False for a run a person started, which does not wait as long as the queue after a rate limit.
    queued = True

    def __init__(self, auto: Any, item: dict[str, Any], grant: dict[str, Any]) -> None:
        self._auto, self._item, self._router, self.grant = auto, item, auto.core.router, grant
        self._settle: tuple[str, int] | None = None
        self.batch: list[str] = []
        #: The sources an organise run chose when it began.
        self.planned: list[str] | None = None
        self.sends: set[str] = set()
        #: Whether a request of this run went to the provider.
        self.left = False
        self.answered = False
        self.stopped: str | None = None
        self.refused: str | None = None
        self.lost: str | None = None
        #: False when the person took something away since the prompt was built (PromptInUse sets it).
        self.unchanged: Callable[[], bool] = lambda: True

    def __getattr__(self, name: str) -> Any:
        return getattr(self._router, name)

    def route_refusal(self, provider: str, model: str | None) -> str | None:
        state = self._auto.cooling(provider, model, self._item["step"], queued=self.queued)
        if state is None:
            return None
        self.refused = state.last_error_code or "PROVIDER_ERROR"
        return self.refused

    def close(self) -> None:
        if self._settle is not None:
            self._auto.settle(*self._settle)
            self._settle = None

    def finish(self) -> None:
        """The settle row of the last answer, once the run has ended. When it cannot be written the estimate stays
        counted, and the outcome of the run is still stored."""
        try:
            self.close()
        except OSError:
            _log.exception("auto growth: the last request of %s keeps its estimate", self._item["id"])

    def generate_request(self, request: Any, *, provider: str, model: str | None = None, **kwargs: Any) -> Any:
        from sai.models.schema import ModelResponse
        from sai.models.usage import normalize_total_tokens, normalize_usage

        code = self.route_refusal(provider, model)
        if code:
            return ModelResponse(
                text="",
                provider=provider,
                model=model or "",
                status="error",
                error_code=code,
                error=f"{provider}:{model} is cooling down after {code}",
                metadata={"cooldown": True},
            )
        try:
            self.close()
            send_id, counted, self.stopped = self._auto.reserve(
                self._item, self.grant["id"], model, request, self.batch
            )
        except TimeoutError:
            send_id, counted, self.stopped = None, 0, "queue_busy"
        if send_id is None:
            raise Stopped(self.stopped)
        self.sends.add(send_id)
        self._settle = (send_id, 0)  # nothing left yet, also when the check cannot read a file
        if not self.unchanged():  # asked with the locks behind it, right before the send
            raise PromptChanged
        self._settle, self.left = None, True
        try:
            response = self._router.generate_request(
                request,
                provider=provider,
                **({"model": model} if model else {}),
                **{**kwargs, "allow_fallback": False, "only_providers": frozenset({provider})},
            )
        except BaseException as exc:
            self.lost = type(exc).__name__
            raise
        usage = getattr(response, "usage", None)
        reported = normalize_total_tokens(usage) or sum(normalize_usage(usage)[:2])
        code = getattr(response, "error_code", None)
        if getattr(response, "status", "ok") == "ok" and not getattr(response, "error", None) or code in ANSWERED_BADLY:
            self._settle = (send_id, reported or counted)
            first, self.answered = not self.answered, True
            if self.batch and first:
                # Marked while the send is still open, so nothing that ends the batch later can send it again.
                self._auto.core.library_reorg.mark_asked(self.batch)
        elif code in REFUSED or not (response.metadata or {}).get("attempted_providers", True):
            self.refused = str(code or "no_model")
            self._settle = (send_id, reported)
        else:
            self.lost = str(code or "UNKNOWN")
        return response

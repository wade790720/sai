"""ModelRouter calls: one request down the fallback chain, call logging and health records, vision."""

from __future__ import annotations

import inspect
import logging
import time
from collections.abc import Iterator
from typing import Any, cast

from sai.model_json import AnswerStart, has_answer
from sai.models.base import CertificateFileError, client_options, configured_now
from sai.models.egress import egress_host, stays_here
from sai.models.model_sweep import LOCAL
from sai.models.route_health import PASSING_FAILURES
from sai.models.routing_state import RouterState
from sai.models.schema import (
    CONFIGURATION_ERRORS,
    NO_FALLBACK_ERRORS,
    Capability,
    ModelRequest,
    ModelResponse,
    ProviderErrorCode,
)

# MODEL-CHAIN-001: a failure that belongs to the key, not the model, skips
# the rest of that provider's chain.
_SKIP_PROVIDER = {ProviderErrorCode.AUTH_FAILED.value, ProviderErrorCode.NOT_CONFIGURED.value}

# Under a deadline a call gets less than the provider's timeout: availability checks and earlier models use some
# of it. Silence this long still means the provider hangs, so it starts the cooldown. It is above the 20 s and 60 s
# of the helper calls: a slow provider that only misses those still answers the person, who may have no other one.
_TELLING_TIMEOUT_S = 90.0


def _accepts_kwarg(fn: Any, name: str) -> bool:
    if fn is None:
        return False
    try:
        params = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == name or p.kind is inspect.Parameter.VAR_KEYWORD for p in params)


def _fail_if_blank(result: ModelResponse, should_stop: Any | None) -> bool:
    """Turn an ok reply without an answer (nothing, whitespace or only reasoning) into an EMPTY_ANSWER failure.

    A turn the person stopped stays ok and is marked stopped, so no other model is asked."""
    if result.status != "ok" or result.error or has_answer(result.text, truncated=result.truncated):
        return False
    if should_stop is not None and should_stop():
        result.metadata = {**(result.metadata or {}), "stopped": True}
    if (result.metadata or {}).get("stopped"):
        return False
    result.status = "error"
    result.error = "the model returned an empty answer"
    result.error_code = ProviderErrorCode.EMPTY_ANSWER.value
    return True


class _AnswerChunks:
    """Passes a stream on from its first answer text. Whitespace and reasoning wait for it, so a reply
    without an answer shows the person nothing and the next model may still answer."""

    def __init__(self, send: Any) -> None:
        self._send, self.shown = send, False
        self._held: list[str] = []
        self._start = AnswerStart()

    def __call__(self, piece: str) -> None:
        if not self.shown:
            self._held.append(piece)
            if not self._start.feed(piece):
                return
            self.shown, piece = True, "".join(self._held)
        self._send(piece)


class RouterDispatch(RouterState):
    def _certificate_error(self, names: list[str]) -> str | None:
        """Why the certificates cannot be loaded, when one of these providers is set up and only lacks them."""
        for name in names:
            p = self.providers.get(name)
            url = getattr(p, "base_url", None)
            if p is None or not url or self.route_disabled(name) or not configured_now(p):
                continue
            try:
                client_options(url)
            except CertificateFileError as exc:
                return str(exc)
        return None

    def _no_eligible_provider(
        self, privacy_requirement: str, allow: set[str] | None, asked: list[str] | None = None
    ) -> ModelResponse:
        certificate = self._certificate_error(asked or [])
        return ModelResponse(
            text="",
            provider=cast(str, None),
            model=cast(str, None),
            status="error",
            error=certificate
            or f"no provider is both permitted by privacy_requirement={privacy_requirement!r} and currently available",
            error_code=(ProviderErrorCode.CERTIFICATE_FILE if certificate else ProviderErrorCode.NOT_CONFIGURED).value,
            metadata={
                "degraded": True,
                "privacy_requirement": privacy_requirement,
                "privacy_allowed": sorted(allow) if allow is not None else None,
                "attempted_providers": [],
            },
        )

    def generate(
        self,
        prompt: str,
        task_type: str = "default",
        privacy_requirement: str = "balanced",
        *,
        provider: str | None = None,
        capability: str | None = None,
        allow_fallback: bool = True,
        system: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        **kwargs: Any,
    ) -> ModelResponse:
        request = ModelRequest(
            prompt=prompt,
            system=system,
            capability=capability or Capability.GENERAL.value,
            temperature=temperature,
            max_tokens=max_tokens,
            metadata=dict(kwargs.get("metadata") or {}),
        )
        return self.generate_request(
            request,
            task_type=task_type,
            privacy_requirement=privacy_requirement,
            provider=provider,
            allow_fallback=allow_fallback,
        )

    def generate_request(
        self,
        request: ModelRequest,
        *,
        task_type: str = "default",
        privacy_requirement: str = "balanced",
        provider: str | None = None,
        allow_fallback: bool = True,
        model: str | None = None,
        on_attempt: Any | None = None,
        only_providers: frozenset[str] | None = None,
        deadline_s: float | None = None,
        on_chunk: Any | None = None,
        should_stop: Any | None = None,
    ) -> ModelResponse:
        started_at = self.clock()
        local_hidden = self.hidden(LOCAL)  # read before the chain: the check can end in between
        chain = self._fallback_chain(provider=provider, privacy_requirement=privacy_requirement)
        # #25: a pin with fallback off narrows the chain it intersects, so privacy
        # exclusions and unknown providers stay out.
        if provider is not None and not allow_fallback:
            chain = [name for name in chain if name == provider]
        # LIBRARY-REORG-001 / ADR-081: a consent names its provider. No other
        # provider is ever tried, whatever is skipped (disabled, no key, quota).
        if only_providers is not None:
            chain = [name for name in chain if name in only_providers]
        # MODEL-CHAIN-002: mock answers only when the caller names it. An exhausted
        # real chain returns an error.
        explicit_mock = provider == "mock" or (only_providers is not None and "mock" in only_providers)
        if not explicit_mock:
            chain = [name for name in chain if name != "mock"]
        # AUDIT-CORR-001 F09: no eligible provider is an explicit failure, never mock.
        allow = self.privacy_allowed(privacy_requirement)
        # A model check may still be asking a local model that never answered (local_came_up).
        may_wait = (
            local_hidden
            and (provider is None or allow_fallback)
            and (only_providers is None or LOCAL in only_providers)
            and (allow is None or LOCAL in allow)
        )
        if not chain and not may_wait:
            return self._no_eligible_provider(privacy_requirement, allow)

        # RUNTIME-SETTINGS-002.5: the preferred route is the first one this turn can
        # try. Answering past a route that cooled down on an earlier turn is not a
        # fallback, unless the caller named that provider.
        def models_of(n: str) -> list[str]:
            if model:
                return [model]
            return self.model_chain(n, request.capability)[: None if allow_fallback else 1]

        # A pinned call without fallback skips only a cooldown: its owner decides when a used up quota is worth a try.
        def refusal(n: str, m: str) -> str | None:
            return self.route_refusal(n, m) if allow_fallback else self.health.refusal(n, m, lasting=False)

        preferred = chain[0] if chain else LOCAL
        if not provider:
            preferred = next(
                (
                    n
                    for n in chain
                    if n in self.providers
                    and n != "mock"
                    and not self.route_disabled(n)
                    and self.provider_eligible(n, privacy_requirement=privacy_requirement)
                    and any(refusal(n, m) is None for m in models_of(n))
                ),
                preferred,
            )
        last: ModelResponse | None = None
        attempted: list[str] = []
        config_failure: tuple[str, str] | None = None
        # RUNTIME-SETTINGS-002: every hop keeps its own reason. One (provider, code)
        # pair reported "NOT_CONFIGURED / kimi" when Anthropic had run out of credit.
        attempts: list[dict[str, Any]] = []
        root: dict[str, Any] | None = None
        config_codes = {e.value for e in CONFIGURATION_ERRORS}
        switches: list[dict[str, Any]] = []
        # Routes that did not answer since the last call; the next call records one switch from them.
        missed: list[dict[str, Any]] = []

        def miss(name: str, frm: str, reason: str | None) -> None:
            here = {"local": True} if stays_here(self, name) else {}
            missed.append({"provider": name, "from": frm, "reason": reason, **here})

        def finish(result: ModelResponse, *, ok: bool) -> ModelResponse:
            meta = dict(result.metadata or {})
            meta["preferred_provider"] = preferred
            meta["attempted_providers"] = list(attempted)
            meta["final_provider"] = result.provider
            meta["attempts"] = [dict(a) for a in attempts]
            if switches:
                meta["model_switches"] = [dict(s) for s in switches]
            degraded = config_failure is not None and (not ok or result.provider != config_failure[0])
            if ok and result.provider == preferred:
                degraded = False
            meta["degraded"] = degraded
            if degraded:
                cause = root or {
                    "provider": cast(tuple[str, str], config_failure)[0],
                    "error_code": cast(tuple[str, str], config_failure)[1],
                }
                meta["failure_code"] = cause.get("error_code")
                meta["failed_provider"] = cause.get("provider")
            result.metadata = meta
            return result

        def to_try() -> Iterator[str]:
            """The chain. When none of it could be called, a local model that came up meanwhile, and nothing else:
            `local_came_up` keeps the text from a host the person was not told of."""
            nonlocal preferred
            yield from chain
            if attempted or not may_wait:
                return
            left = None if deadline_s is None else deadline_s - (self.clock() - started_at)
            if not self.local_came_up(left, should_stop) or (should_stop is not None and should_stop()):
                return
            if LOCAL in self._fallback_chain(provider=provider, privacy_requirement=privacy_requirement):
                preferred = provider or LOCAL
                yield LOCAL

        for name in to_try():
            p = self.providers.get(name)
            if p is None:
                continue
            models = models_of(name)
            model_name = models[0]
            hop: dict[str, Any] = {"provider": name, "model": model_name}
            if self.route_disabled(name):
                attempts.append({**hop, "outcome": "SKIPPED_DISABLED"})
                continue
            # AUDIT-CORR-001-D F09: an unavailable provider gets no call.
            # RUNTIME-002: the skip still marks the answer degraded.
            if not self.provider_eligible(name, privacy_requirement=privacy_requirement):
                attempts.append(
                    {
                        **hop,
                        "outcome": "SKIPPED_UNAVAILABLE",
                        "error_code": ProviderErrorCode.NOT_CONFIGURED.value,
                    }
                )
                if config_failure is None:
                    config_failure = (name, ProviderErrorCode.NOT_CONFIGURED.value)
                if root is None and name == preferred:
                    root = attempts[-1]
                continue

            for model_name in models:
                hop = {"provider": name, "model": model_name}
                code = refusal(name, model_name)
                if code is not None:
                    cooling = self.health.cooling(name, model_name)
                    seen = cooling or self.health.key_mark(name) or self.health.get(name, model_name)
                    attempts.append(
                        {
                            **hop,
                            "outcome": "SKIPPED_COOLDOWN" if cooling else "SKIPPED_REFUSED",
                            "error_code": code,
                            "native_code": getattr(seen, "last_provider_error_code", None),
                            "message": getattr(seen, "last_safe_error_message", None),
                            "cooldown_until": cooling.to_dict(time.time())["cooldown_until"] if cooling else None,
                        }
                    )
                    if root is None:
                        root = attempts[-1]
                    if code in config_codes and config_failure is None:
                        config_failure = (name, code)
                    said = None if cooling else getattr(seen, "last_safe_error_message", None)
                    why = "is cooling down after" if cooling else "refused earlier with"
                    last = ModelResponse(
                        text="",
                        provider=name,
                        model=model_name,
                        status="error",
                        error=said or f"{name}:{model_name} {why} {code}",
                        error_code=code,
                        metadata={"cooldown": True} if cooling else {"refused": True},
                    )
                    if not allow_fallback:
                        return finish(last, ok=False)
                    miss(name, model_name, code)
                    # A refused key covers every model of the provider: one record, not one per model.
                    if self.health.key_mark(name) is not None:
                        break
                    continue

                remaining: float | None = None
                if deadline_s is not None:
                    remaining = deadline_s - (self.clock() - started_at)
                    if remaining <= 0:
                        attempts.append(
                            {**hop, "outcome": "SKIPPED_DEADLINE", "error_code": ProviderErrorCode.TIMEOUT.value}
                        )
                        last = ModelResponse(
                            text="",
                            provider=name,
                            model=model_name,
                            status="error",
                            error=f"no answer within the {deadline_s:.0f}s deadline",
                            error_code=ProviderErrorCode.TIMEOUT.value,
                            metadata={"deadline_exceeded": True, "deadline_s": deadline_s},
                        )
                        return finish(last, ok=False)

                if name not in attempted:
                    attempted.append(name)
                arrived = None
                if missed:
                    skipped = {"skipped": list(missed)} if len(missed) > 1 else {}
                    arrived = {**missed[0], "to": model_name, "to_provider": name, **skipped}
                    if stays_here(self, name):
                        arrived["to_local"] = True
                    switches.append(arrived)
                missed.clear()
                if on_attempt is not None:
                    try:
                        on_attempt(
                            {
                                "phase": "start",
                                "provider": name,
                                "model": model_name,
                                "preferred_provider": preferred,
                                "attempted_providers": list(attempted),
                                **({"model_switch": dict(arrived)} if arrived else {}),
                            }
                        )
                    except Exception as exc:
                        logging.getLogger("sai.models.routing").warning(
                            "attempt listener failed (%s)", type(exc).__name__
                        )
                call_started = time.perf_counter()
                cut_short = False
                chunks: _AnswerChunks | None = None
                try:
                    gen_kwargs: dict[str, Any] = {}
                    if model:
                        gen_kwargs["model"] = model
                    elif len(models) > 1:
                        gen_kwargs["model"] = model_name
                    # LIB-LIBRARY-TIMEOUT-001: long library JSON jobs outlast the 60 s chat
                    # timeout, so a free-tier model that passed「測試連線」does not die mid-extract.
                    call_timeout = self.library_call_timeout_seconds(task_type)
                    if remaining is not None:
                        full = call_timeout if call_timeout is not None else getattr(p, "timeout", None)
                        if full is None or remaining < float(full):
                            call_timeout, cut_short = remaining, remaining < _TELLING_TIMEOUT_S
                    if call_timeout is not None and _accepts_kwarg(getattr(p, "generate_request", None), "timeout"):
                        gen_kwargs["timeout"] = call_timeout
                    # Chunks only from an adapter that streams. A later hop must not
                    # continue after the client has already seen tokens.
                    streams = on_chunk is not None and getattr(p, "supports_stream", False)
                    if streams:
                        gen_kwargs["on_chunk"] = chunks = _AnswerChunks(on_chunk)
                    if should_stop is not None and (streams or getattr(p, "supports_stop", False)):
                        gen_kwargs["should_stop"] = should_stop
                    if hasattr(p, "generate_request"):
                        result = p.generate_request(request, **gen_kwargs)
                    else:
                        result = p.generate(request.prompt, **gen_kwargs)
                except Exception as exc:
                    from sai.models.secrets import redact

                    result = ModelResponse(
                        text="",
                        provider=name,
                        model=model_name,
                        status="error",
                        error=redact(str(exc)),
                        error_code=ProviderErrorCode.UNKNOWN.value,
                    )

                blank = _fail_if_blank(result, should_stop)
                code = result.error_code
                ok = result.status == "ok" and not result.error
                rmeta = result.metadata or {}
                self._log_call(
                    name,
                    model_name,
                    result,
                    ok,
                    task_type,
                    request,
                    wall_ms=(time.perf_counter() - call_started) * 1000,
                )
                lost_calls = (request.metadata or {}).get("lost_calls")
                if ok and rmeta.get("stopped") and not result.text:
                    # Stopped before any answer: the route neither worked nor failed.
                    attempts.append({**hop, "outcome": "STOPPED", "latency_ms": result.latency_ms})
                elif ok:
                    self._record_success(name, model_name, result)
                    if lost_calls is not None:
                        lost_calls.answered(model_name)
                    self.last_success = {
                        "provider": name,
                        "model": model_name,
                        "latency_ms": result.latency_ms,
                        "at": time.time(),
                    }
                    attempts.append({**hop, "outcome": "SUCCESS", "latency_ms": result.latency_ms})
                else:
                    if blank:  # The provider served it, so its tokens count.
                        self.usage.record(name, model_name, result.usage)
                    # The naming call is far heavier than the batches after it: its passing failure must not cool
                    # down the model they need.
                    spared = code in PASSING_FAILURES and (
                        task_type == "library_reorg_names"
                        or lost_calls is not None
                        and not lost_calls.cools(
                            model_name,
                            retry_after=code == ProviderErrorCode.RATE_LIMITED.value
                            and rmeta.get("retry_after_s") is not None,
                        )
                    )
                    if not spared and not (cut_short and code == ProviderErrorCode.TIMEOUT.value):
                        self._record_failure(name, model_name, result, source=p)
                    attempts.append(
                        {
                            **hop,
                            "outcome": "FAILED",
                            "error_code": code,
                            "native_code": rmeta.get("native_code"),
                            "http_status": rmeta.get("http_status"),
                            "message": result.error,
                            "latency_ms": result.latency_ms,
                        }
                    )
                    if root is None:
                        root = attempts[-1]
                    if code in config_codes and config_failure is None:
                        config_failure = (name, code)

                if on_attempt is not None:
                    try:
                        on_attempt(
                            {
                                "phase": "end",
                                "provider": name,
                                "model": result.model,
                                "ok": ok,
                                "error_code": None if ok else code,
                                "error": None if ok else result.error,
                                "latency_ms": result.latency_ms,
                                "preferred_provider": preferred,
                                "attempted_providers": list(attempted),
                            }
                        )
                    except Exception as exc:
                        logging.getLogger("sai.models.routing").warning(
                            "attempt listener failed (%s)", type(exc).__name__
                        )

                if ok or (chunks is not None and chunks.shown):
                    return finish(result, ok=ok)
                last = result
                if not allow_fallback:
                    return finish(result, ok=False)
                if code and code in {e.value for e in NO_FALLBACK_ERRORS}:
                    return finish(result, ok=False)
                if len(models) > 1 and code == ProviderErrorCode.INVALID_REQUEST.value:
                    return finish(result, ok=False)
                miss(name, model_name, code)
                if code in _SKIP_PROVIDER or self.health.key_mark(name) is not None:
                    break

        if may_wait and not attempted and should_stop is not None and should_stop():
            return ModelResponse(text="", provider="", model="", status="ok", metadata={"stopped": True})
        if last is not None:
            return finish(last, ok=False)
        return self._no_eligible_provider(privacy_requirement, allow, [*chain, *([LOCAL] if may_wait else [])])

    def _log_call(
        self,
        name: str,
        model_name: str,
        result: ModelResponse,
        ok: bool,
        task_type: str,
        request: ModelRequest,
        *,
        wall_ms: float | None = None,
    ) -> None:
        try:
            cap = getattr(request, "capability", None)
            self.calls.record(
                provider=name,
                model=result.model or model_name,
                ok=ok,
                error_code=result.error_code,
                latency_ms=result.latency_ms if result.latency_ms is not None else wall_ms,
                usage=result.usage,
                mock=bool(getattr(result, "mock", False)),
                task_type=task_type,
                capability=getattr(cap, "value", cap),
            )
        except Exception:
            logging.getLogger("sai.models.routing").warning("model call log: could not record a call", exc_info=True)

    def _record_success(self, name: str, model_name: str, result: ModelResponse) -> None:
        self.health.record_success(name, model_name, result.latency_ms)
        if not result.mock:
            self.usage.record(name, model_name, result.usage)

    def _record_failure(self, name: str, model_name: str, result: ModelResponse, *, source: Any = None) -> None:
        """`source` is the provider object that failed. When a key reload has replaced it, the failure
        belongs to the old key and is not recorded: it would refuse the route the new key just reopened."""
        meta = result.metadata or {}
        with self._reload_lock:
            if source is not None and self.providers.get(name) is not source:
                return
            self.health.record_failure(
                name,
                model_name,
                code=result.error_code,
                native_code=meta.get("native_code"),
                message=result.error,
                latency_ms=result.latency_ms,
                retry_after_s=meta.get("retry_after_s"),
                http_status=meta.get("http_status"),
            )

    def vision_models(self, provider: str) -> list[str]:
        """Models of `provider` verified to read images (config vision_models,
        RUNTIME-CHAT-003C). Declared per model, never inferred from the brand."""
        return list(((self.config.get("providers") or {}).get(provider) or {}).get("vision_models") or [])

    def can_see(self, provider: str, model: str | None) -> bool:
        p = self.providers.get(provider)
        return bool(p is not None and getattr(p, "supports_images", False) and model in self.vision_models(provider))

    def vision_routes(self) -> list[dict[str, Any]]:
        """One route per provider with an image model (its first vision_models
        entry), in Settings order, with whether it may be used now and the host
        the image goes to. Fallbacks only when the config allows them: a
        fallback sends the person's image to a second company."""
        cfg = self.config.get("vision") or {}
        if not cfg.get("enabled", False):
            return []
        names = self._owner_sorted([n for n in self.providers if self.vision_models(n)])
        if not cfg.get("allow_fallback", False):
            names = names[:1]
        out: list[dict[str, Any]] = []
        for name in names:
            model = str(self.vision_models(name)[0] or "")
            p = self.providers[name]
            reason: str | None = None
            if not configured_now(p):
                reason = ProviderErrorCode.NOT_CONFIGURED.value
            elif not self.can_see(name, model):
                reason = ProviderErrorCode.VISION_UNSUPPORTED.value
            elif self.route_disabled(name):
                reason = "DISABLED"
            elif self.health.cooling(name, model):
                reason = "COOLING_DOWN"
            elif self.route_refusal(name, model) is not None:
                reason = "REFUSED"
            host = egress_host(self, name)
            out.append(
                {"provider": name, "model": model, "egress_host": host, "eligible": reason is None, "reason": reason}
            )
        return out

    def generate_vision(self, request: ModelRequest, *, provider: str, model: str) -> ModelResponse:
        """One call to one declared vision route, no fallback here; the caller
        walks the routes and records every attempt it makes."""
        if not request.images or not self.can_see(provider, model):
            return ModelResponse(
                text="",
                provider=provider,
                model=model,
                status="error",
                error="route is not declared vision-capable",
                error_code=ProviderErrorCode.VISION_UNSUPPORTED.value,
            )
        p = self.providers[provider]
        started = time.perf_counter()
        try:
            result: ModelResponse = p.generate_request(request, model=model)
        except Exception as exc:
            from sai.models.secrets import redact

            result = ModelResponse(
                text="",
                provider=provider,
                model=model,
                status="error",
                error=redact(str(exc)),
                error_code=ProviderErrorCode.UNKNOWN.value,
            )
        ok = result.status == "ok" and not result.error
        self._log_call(provider, model, result, ok, "vision", request, wall_ms=(time.perf_counter() - started) * 1000)
        if ok:
            self._record_success(provider, model, result)
        else:
            self._record_failure(provider, model, result, source=p)
        return result

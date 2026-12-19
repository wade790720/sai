"""Provider and settings routes: /v1/providers, /v1/settings, /v1/first-run."""

from __future__ import annotations

from typing import Any, cast

from sai.models import provider_settings
from sai.models.model_catalog import CatalogError, ModelCatalog
from sai.models.provider_keys import control_view, enabled_forced_by, list_key_status, remove_keys, save_keys
from sai.models.secrets import scrub_secrets
from sai.runtime import data_compat
from sai.runtime.core import SaiCore
from sai.runtime.read_now import youtube_transcript_setting
from sai.runtime.routes._handler import Body, Handler, Qs


def _first_run_view(core: Any) -> dict[str, Any]:
    tenant = core.workspace_id
    done = core.router.settings.first_run_done(tenant)
    empty = (
        not core.library.list_sources() and not core.personal_context.has_any(tenant) and not core.list_threads(limit=1)
    )
    return {"ok": True, "tenant_id": tenant, "done": done, "empty": empty, "needed": empty and not done}


def _read_now_view(core: SaiCore) -> dict[str, Any]:
    on, source = youtube_transcript_setting(core.router.settings)
    return {
        "ok": True,
        "youtube_model_transcript": on,
        "source": source,
        "active": bool(core.read_now.model_transcript),
    }


_MODEL_CATALOG = ModelCatalog()


def _config_models(name: str) -> list[str]:
    from sai.paths import load_models_config

    return list(((load_models_config().get("providers") or {}).get(name) or {}).get("known_models") or [])


def _model_sweep(router: Any) -> Any:
    sweep = getattr(router, "model_sweep", None)
    if sweep is None:
        from sai.models.model_sweep import ModelSweep

        sweep = router.model_sweep = ModelSweep(
            router, lambda name, p: _MODEL_CATALOG.view(name, p, _config_models(name))["models"]
        )
    return sweep


def handle(h: Handler, core: SaiCore, method: str, path: str, qs: Qs, data: Body) -> None:
    if method == "GET":
        if path == "/v1/providers/keys":
            h._json(200, {"ok": True, "providers": list_key_status()})
            return

        if path == "/v1/providers":
            h._json(200, {"ok": True, **scrub_secrets(control_view(core.router))})
            return

        if path == "/v1/settings/reflex":
            h._json(200, {"ok": True, **core.reflex.status()})
            return

        if path == "/v1/settings/read-now":
            h._json(200, _read_now_view(core))
            return

        if path == "/v1/settings/mcp-read":
            h._json(200, {"ok": True, **core.router.settings.mcp_read()})
            return

        if path == "/v1/first-run":
            h._json(200, _first_run_view(core))
            return

        if path == "/v1/settings/research-search":
            h._json(200, {"ok": True, **core.search_status()})
            return

        if path == "/v1/settings/data-skips":
            h._json(200, {"ok": True, "skipped": data_compat.skipped(core), "kept": data_compat.kept(core)})
            return

        if path.startswith("/v1/providers/") and path.endswith("/models"):
            name = path[len("/v1/providers/") : -len("/models")]
            provider = core.router.providers.get(name)
            if provider is None or name == "mock":
                h._json(404, {"ok": False, "error": "unknown_provider"})
                return
            # A fetch calls the provider with the person's key, so only the UI may cause one; a cached list is free.
            try:
                view = _MODEL_CATALOG.view(
                    name,
                    provider,
                    _config_models(name),
                    refresh=(qs.get("refresh") or ["0"])[0] == "1",
                    may_fetch=h._ui_request_allowed(),
                )
            except CatalogError:
                h._json(403, {"ok": False, "error": "forbidden_origin"})
                return
            h._json(200, {"ok": True, **view})
            return

    if method == "POST":
        if path == "/v1/settings/reflex":
            # ADR-073: the Reflex shadow switch. Off by default; the key stays in the environment.
            try:
                core.router.settings.update_reflex(
                    **{k: data[k] for k in provider_settings.REFLEX_SWITCHES if k in data}
                )
            except ValueError as exc:
                h._json(400, {"ok": False, "error": str(exc)})
                return
            except OSError as exc:
                h._settings_not_saved(exc)
                return
            h._json(200, {"ok": True, **core.reflex.status()})
            return

        if path == "/v1/first-run":
            already = core.router.settings.first_run_done(core.workspace_id)
            body = data or {}
            if not already and body.get("auto_organize", True) is not False:
                from sai.knowledge.library_reorg import ReorgError

                shown = core.auto_growth.preview()
                asked = body.get("provider")
                host = body.get("egress_host")
                if not asked or not host or asked != shown.get("provider") or host != shown.get("egress_host"):
                    h._json(409, {"ok": False, "error": "consent_mismatch"})
                    return
                try:
                    core.auto_growth.from_person(
                        via="POST /v1/first-run",
                        include="new",
                        max_tokens=body.get("max_tokens"),
                        max_cost_usd=body.get("max_cost_usd"),
                        price_per_mtok_usd=body.get("price_per_mtok_usd"),
                    )
                except ReorgError as exc:
                    h._json(exc.status, {"ok": False, "error": exc.code})
                    return
                except Exception:
                    import logging

                    logging.getLogger("sai.runtime.routes.settings").exception(
                        "first run: the standing grant was not written"
                    )
                    h._json(500, {"ok": False, "error": "grant_failed"})
                    return
            try:
                core.router.settings.mark_first_run_done(core.workspace_id)
            except OSError as exc:
                h._settings_not_saved(exc)
                return
            h._json(200, _first_run_view(core))
            return

        if path == "/v1/settings/mcp-read":
            try:
                view = core.router.settings.update_mcp_read(allowed=(data or {}).get("allowed"))
            except (TypeError, ValueError) as exc:
                h._json(400, {"ok": False, "error": str(exc)})
                return
            except OSError as exc:
                h._settings_not_saved(exc)
                return
            h._json(200, {"ok": True, **view})
            return

        if path == "/v1/settings/read-now":
            try:
                core.router.settings.update_read_now(
                    youtube_model_transcript=cast(Any, data.get("youtube_model_transcript"))
                )
            except ValueError as exc:
                h._json(400, {"ok": False, "error": str(exc)})
                return
            except OSError as exc:
                h._settings_not_saved(exc)
                return
            core.read_now.model_transcript = youtube_transcript_setting(core.router.settings)[0]
            h._json(200, _read_now_view(core))
            return

        if path == "/v1/providers/chain":
            router = core.router
            try:
                router.settings.update_chain(order=data.get("order"), fallback=data.get("fallback") or {})
            except ValueError as exc:
                h._json(400, {"ok": False, "error": str(exc)})
                return
            except OSError as exc:
                h._settings_not_saved(exc)
                return
            core.auto_growth.on_settings_change()
            h._json(200, {"ok": True, **scrub_secrets(control_view(router))})
            return

        if path == "/v1/providers/check-all":
            started = _model_sweep(core.router).start()
            h._json(200, {"ok": True, "started": started, **scrub_secrets(control_view(core.router))})
            return

        if path.startswith("/v1/providers/") and path.rsplit("/", 1)[-1] in ("settings", "check", "login", "logout"):
            name, action = path[len("/v1/providers/") :].rsplit("/", 1)
            router = core.router
            if name not in router.providers or name == "mock":
                h._json(404, {"ok": False, "error": "unknown_provider"})
                return
            if action in ("login", "logout"):
                provider = router.providers[name]
                if not hasattr(provider, "start_login"):
                    h._json(404, {"ok": False, "error": "unsupported"})
                    return
                started = provider.start_login() if action == "login" else provider.logout()
                router._availability_cache.pop(name, None)
                extra = {"login": started} if action == "login" else {}
                h._json(200, {"ok": True, **extra, **scrub_secrets(control_view(router))})
                return
            raw_model = data.get("model")
            model = str(raw_model).strip() if raw_model else None
            check = None
            if action == "settings":
                enabled = data.get("enabled")
                forced_by = enabled_forced_by(router, name)
                if enabled is not None and forced_by:
                    h._json(409, {"ok": False, "error": f"controlled by {forced_by}"})
                    return
                if enabled is not None and not isinstance(enabled, bool):
                    h._json(400, {"ok": False, "error": "enabled must be a JSON boolean"})
                    return
                try:
                    router.settings.update(
                        name, model="" if raw_model == "" else model, enabled=None if enabled is None else bool(enabled)
                    )
                except (ValueError, KeyError, TypeError) as exc:
                    h._json(400, {"ok": False, "error": str(exc)})
                    return
                except OSError as exc:
                    h._settings_not_saved(exc)
                    return
                router.apply_settings()
                router.health.clear(name, router.providers[name].model)
                router._availability_cache.pop(name, None)
                if enabled is not None:
                    core.auto_growth.on_settings_change()
                verify = data.get("check", True) is not False
                if model and verify:
                    check = router.check_route(name, model)
                elif model:
                    router.health.mark_unverified(name, model)
            else:
                verify = True
                check = router.check_route(name, model)
            extra = {} if verify else {"verified": False}
            h._json(200, {"ok": True, **extra, **scrub_secrets({"check": check, **control_view(router)})})
            return

        if path == "/v1/settings/research-search":
            # LIVING-004C: Workspace permission only. Search also needs config, a server-side key and a
            # per-run consent. ADR-066: standing_consent is the person's standing receipt.
            if "standing_consent" in data and "workspace_allowed" not in data:
                try:
                    why, view = core.set_standing_consent(data.get("standing_consent"))
                except OSError as exc:
                    h._settings_not_saved(exc)
                    return
                if why is not None:
                    status = 400 if why == "STANDING_CONSENT_NOT_BOOLEAN" else 409
                    h._json(status, {"ok": False, "error": why, **view})
                    return
                h._json(200, {"ok": True, **view})
                return
            try:
                core.router.settings.update_research_search(
                    workspace_id=core.workspace_id, allowed=cast(Any, data.get("workspace_allowed"))
                )
            except (ValueError, AttributeError) as exc:
                h._json(400, {"ok": False, "error": str(exc)})
                return
            except OSError as exc:
                h._settings_not_saved(exc)
                return
            h._json(200, {"ok": True, **core.search_status()})
            return

        if path == "/v1/providers/keys":
            remove = data.get("remove") or []
            if not isinstance(remove, list):
                h._json(400, {"ok": False, "error": "remove_must_be_list"})
                return
            try:
                removed = remove_keys(remove)
                updates = {str(k): str(v) for k, v in data.items() if v is not None and k != "remove"}
                result = save_keys(updates)
                result["removed"] = removed
            except ValueError as exc:
                h._json(400, {"ok": False, "error": str(exc)})
                return
            from sai.models.provider_keys import slot_for

            # A new key lifts its provider's refusals, in the same step as the swap to that key.
            core.router.reload_keys(forgive=[slot.provider for i in result["written"] if (slot := slot_for(i))])
            core.auto_growth.on_settings_change()
            h._json(200, {**result, "runtime_reloaded": True, "prefer_mock": core.prefer_mock})
            return

    h._json(404, {"ok": False, "error": "not_found"})

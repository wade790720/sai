"""LIVING-004B/C/D research, search and consent for one SaiCore (CORE-SPLIT-001).

The service reads core state through its SaiCore at call time, so a test that
swaps ``core.search_adapter`` after start still takes effect.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from typing import Any

from sai.cognition.universe import UniverseRef
from sai.model_json import only_object
from sai.models.call_log import call_scope, stage_ended_with
from sai.models.schema import ModelResponse
from sai.runtime import research as research_mod
from sai.runtime import search as search_mod
from sai.runtime.events import EntityRef, RuntimeEventType
from sai.runtime.read_now import find_urls, link_kind
from sai.runtime.schema import SaiRequest, SaiResponse, SaiRun

_log = logging.getLogger(__name__)

#: The answer waits for the web decision, so the whole model chain gets this long.
WEB_DECISION_DEADLINE_S = 20.0


class ResearchService:
    """Research runs, web search and standing consent. SaiCore forwards its public
    research methods here."""

    def __init__(self, core: Any) -> None:
        self.core = core

    def _research_emit(self, run: SaiRun, event: RuntimeEventType, **md: Any) -> None:
        self.core._emit_event(run, event, status="ok", entity_ref=EntityRef(type="core_module", id="research"), **md)

    def _research_begin(self, run: SaiRun, request: SaiRequest) -> Any | None:
        md = request.metadata or {}
        hint = str(md["provider"]) if md.get("provider") else ("mock" if self.core.prefer_mock else None)
        trig = research_mod.research_trigger(request.input or "", md)
        standing = None
        if trig is None:
            standing = self.standing_receipt()
            if standing is None or not self.core.search_budget.has_room() or not self._model_wants_web(request, hint):
                return None
            trig = ("AUTO_STANDING_CONSENT", False)
        origin, ui = trig
        rec = research_mod.new_run(
            workspace_id=self.core.workspace_id, thread_id=md.get("_thread_id"),
            client_turn_id=md.get("_client_turn_id"), sai_run_id=run.run_id,
            trigger_origin=origin, ui_mode=ui, request_text=request.input or "",
        )
        coord = research_mod.ResearchCoordinator(
            self.core.research.store, rec, router=self.core.router, provider_hint=hint,
            allow_fallback=self.core.allow_fallback, emit=lambda ev, **kw: self._research_emit(run, ev, **kw),
        )
        coord.state("CREATED")
        self._research_emit(run, RuntimeEventType.RESEARCH_STARTED, research_run_id=rec["research_run_id"],
                            trigger_origin=origin)
        raw = md.get("_search_consent")
        if standing is not None:
            # ADR-123: the standing receipt stands in for the per-run grant, same route, smaller cap
            raw = {"granted": True, "provider": standing["provider"], "egress_host": standing["egress_host"],
                   "max_searches": min(standing["max_searches_per_run"], research_mod.AUTO_MAX_SEARCHES)}
            coord.run["search"]["standing_receipt"] = {k: standing.get(k) for k in (
                "granted_at", "provider", "egress_host", "max_searches_per_run")}
            coord.run["search"]["decided_by"] = "MODEL"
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
        if planned:
            self._research_emit(run, RuntimeEventType.RESEARCH_PLAN_COMPLETED,
                                research_run_id=rec["research_run_id"], planned=data is not None)
        return coord

    def _model_wants_web(self, request: SaiRequest, hint: str | None) -> bool:
        """ADR-123: one small model call that sees only this turn's question. Any
        failure means no search: normal chat wins."""
        from sai.models.schema import ModelRequest

        req = ModelRequest(prompt=request.input or "", system=research_mod.WEB_DECISION_SYSTEM, capability="GENERAL",
                           max_tokens=40, metadata={"research_stage": "web_decision",
                                                    "extra_body": {"response_format": {"type": "json_object"}}})
        try:
            with call_scope(stage="web_decision"):
                resp = self.core.router.generate_request(
                    req,
                    provider=hint,
                    allow_fallback=self.core.allow_fallback,
                    deadline_s=WEB_DECISION_DEADLINE_S,
                )
                stage_ended_with(resp)
        except Exception as exc:
            _log.warning("web decision failed: %s", exc)
            return False
        if resp.status != "ok" or resp.error:
            _log.warning("web decision gave no answer: %s", resp.error)
            return False
        return research_mod.wants_web(only_object(resp.text))

    def _research_record(self, coord: Any, **fields: Any) -> dict:
        entry = {"index": len(coord.run["sources"]), "state": "FAILED", "failure_code": None, "cite_id": None,
                 "included_at": None, **fields}
        coord.run["sources"].append(entry)
        return entry

    def _research_acquire(self, coord: Any, run: SaiRun, request: SaiRequest, file_reads: list | None = None) -> list:
        from sai.runtime.read_now import READ, ReadSource, link_key

        md = request.metadata or {}
        coord.enter("ACQUIRING")
        for rid in [r for r in (md.get("research_references") or []) if isinstance(r, str)][:8]:
            old = self.core.research.store.get(rid)
            if old and old.get("workspace_id") == self.core.workspace_id:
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
            now = research_mod.utc_now()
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
            if not self.core.read_now.enabled:
                self._research_record(coord, **base, failure_code="READING_DISABLED")
                coord.fail("SOURCE_FAILURE", f"{base['host']}: link reading is turned off")
                continue
            self._research_emit(run, RuntimeEventType.RESEARCH_SOURCE_ACQUIRE_STARTED,
                                research_run_id=coord.run["research_run_id"], host=base["host"])
            try:
                # u=item: an abandoned fetch thread may first run after the loop has moved on.
                src = coord.bounded(
                    "fetch",
                    lambda u=item: self.core.read_now.read(u, run_id=run.run_id, workspace_id=self.core.workspace_id),
                )
            except research_mod.Stop as stop:
                coord.stop_reason = stop.reason
                self._research_record(coord, **base, failure_code=stop.reason, abandoned=True)
                self._research_emit(
                    run,
                    RuntimeEventType.RESEARCH_SOURCE_ACQUIRE_FAILED,
                    research_run_id=coord.run["research_run_id"],
                    host=base["host"],
                    failure_code=stop.reason,
                )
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

    def _search_checks(self) -> dict[str, bool]:
        """{refusal reason: this check passes}. The person sees the first reason that fails, so the order is kept."""
        settings, adapter = getattr(self.core.router, "settings", None), self.core.search_adapter
        return {
            "SEARCH_DISABLED": bool(self.core.search_config.get("enabled")),
            "WORKSPACE_NOT_PERMITTED": bool(
                settings is not None
                and hasattr(settings, "research_search_allowed")
                and settings.research_search_allowed(self.core.workspace_id)
            ),
            "READING_DISABLED": bool(getattr(self.core.read_now, "enabled", False)),
            "NOT_CONFIGURED": bool(adapter is not None and adapter.configured()),
        }

    def _search_refusal(self) -> str | None:
        """Why no text may leave this machine for a web search, or None."""
        return next((why for why, passes in self._search_checks().items() if not passes), None)

    def search_status(self) -> dict:
        """What Settings and the consent card show. Never the key itself."""
        cfg = self.core.search_config
        checks = self._search_checks()
        return {
            "available": all(checks.values()),
            "enabled": checks["SEARCH_DISABLED"],
            "workspace_allowed": checks["WORKSPACE_NOT_PERMITTED"],
            "key_configured": checks["NOT_CONFIGURED"],
            "reading_enabled": checks["READING_DISABLED"],
            "provider": cfg["provider"],
            "egress_host": cfg["egress_host"],
            "max_searches_per_run": int(cfg["max_searches_per_run"]),
            "budget_unit": str(cfg["budget_unit"]),
            "cost_per_search": float(cfg["cost_per_search"]),
            "monthly_budget": float(cfg["monthly_budget"]),
            "spent_this_month": self.core.search_budget.spent(),
            "key_env": str(cfg["key_env"]),
            "standing_consent": self._standing_view(),
        }

    def _stored_receipt(self) -> dict | None:
        """The stored receipt; one for another route or without the Workspace
        permission is revoked here (ADR-066), so it can never re-arm by itself."""
        settings = getattr(self.core.router, "settings", None)
        rec = (
            settings.standing_consent(self.core.workspace_id)
            if (settings is not None and hasattr(settings, "standing_consent"))
            else None
        )
        if rec is None or settings is None:
            return None
        cfg = self.core.search_config
        if ((rec.get("provider"), rec.get("egress_host")) != (cfg.get("provider"), cfg.get("egress_host"))
                or not settings.research_search_allowed(self.core.workspace_id)):
            try:
                settings.set_standing_consent(workspace_id=self.core.workspace_id, receipt=None)
            except OSError:
                pass
            return None
        return rec

    def _standing_view(self) -> dict | None:
        rec = self._stored_receipt()
        if rec is None:
            return None
        return {"active": self.standing_receipt() is not None,
                **{k: rec.get(k) for k in ("granted_at", "provider", "egress_host", "max_searches_per_run")}}

    def standing_receipt(self) -> dict | None:
        """The Workspace's standing web-search receipt, only while search is
        available on the exact route it was granted for; otherwise None."""
        rec = self._stored_receipt()
        if rec is None or self._search_refusal():
            return None
        cap = int(self.core.search_config.get("max_searches_per_run") or 0)
        return {**rec, "max_searches_per_run": min(int(rec.get("max_searches_per_run") or 0), cap)}

    def set_standing_consent(self, grant: Any) -> tuple[str | None, dict]:
        """The person's explicit Settings action only. (error_code or None, status view)."""
        if not isinstance(grant, bool):
            return "STANDING_CONSENT_NOT_BOOLEAN", self.search_status()
        settings = self.core.router.settings
        if not grant:
            settings.set_standing_consent(workspace_id=self.core.workspace_id, receipt=None)
            return None, self.search_status()
        why, st = self._search_refusal(), self.search_status()
        if why:
            return why, st
        settings.set_standing_consent(workspace_id=self.core.workspace_id, receipt={
            "granted_at": search_mod._now().isoformat(timespec="seconds"), "provider": st["provider"],
            "egress_host": st["egress_host"], "max_searches_per_run": st["max_searches_per_run"]})
        return None, self.search_status()

    def _search_gate(self, coord: Any, raw: Any, request: SaiRequest) -> None:
        s = coord.run["search"]
        if raw is None:
            return
        s["requested"] = True
        why = self._search_refusal()
        consent = None if why else search_mod.consent_from_request(
            raw, config=self.core.search_config, research_run_id=coord.run["research_run_id"],
            client_turn_id=str(coord.run.get("client_turn_id") or ""), scope=request.input or "")
        if why is None and consent is None:
            why = "CONSENT_INVALID"
        if why is None and (self.core.search_adapter.provider, self.core.search_adapter.egress_host) != (
            self.core.search_config["provider"],
            self.core.search_config["egress_host"],
        ):
            consent, why = None, "CONSENT_INVALID"
        s["refused"] = why
        if consent is not None:
            from dataclasses import asdict

            s["consent"] = {k: v for k, v in asdict(consent).items() if k != "scope"}
            coord.search_consent = consent
        coord.save()

    def _private_search_texts(self, request: SaiRequest, file_reads: list) -> list[search_mod.PrivateText] | None:
        """Texts, or terms of a text, whose terms no query may carry, or None when a store could not be
        read: searching without its terms on the block list could leak them."""
        texts: list[search_mod.PrivateText] = []
        try:
            active = self.core.personal_context.list_active(
                workspace_id=self.core.workspace_id, limit=sys.maxsize, strict=True
            )
            texts += [f"{i.title} {i.content}" for i in active]
        except Exception as exc:
            _log.warning("personal context unreadable; no web search this run: %s", type(exc).__name__)
            return None
        try:
            names = []
            for b in self.core.knowledge.list_bundles(strict=True, include_leaving=True):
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
        except Exception as exc:
            _log.warning("knowledge bundles unreadable; no web search this run: %s", type(exc).__name__)
            return None
        if self.core.growth is not None:
            try:
                rows = self.core.growth.candidates.list(owner=self.core.growth.ref, limit=sys.maxsize)
                texts += [c.title for c in rows]
            except Exception as exc:
                _log.warning("knowledge candidates unreadable; no web search this run: %s", type(exc).__name__)
                return None
        try:
            from sai.knowledge.claims import ClaimStore

            texts += ClaimStore.for_library(self.core.library).all_wordings()
        except Exception as exc:
            _log.warning("claim store unreadable; no web search this run: %s", type(exc).__name__)
            return None
        for fr in file_reads:
            snap = getattr(fr, "snapshot", None)
            if snap is not None:
                texts.append(f"{getattr(snap, 'text', '')} {getattr(snap, 'description', '')}")
        return texts

    def _earlier_requests(self, request: SaiRequest) -> list[search_mod.PrivateText] | None:
        """The rest of `_private_search_texts`, apart because only a repair of the file brings it back."""
        turn = (request.metadata or {}).get("_client_turn_id")
        try:
            return [*self.core.research.store.requests(workspace_id=self.core.workspace_id, except_turn=turn)]
        except Exception as exc:
            _log.warning("research requests unreadable; no web search this run: %s", type(exc).__name__)
            return None

    def _research_search(self, coord: Any, run: SaiRun, request: SaiRequest, file_reads: list) -> list:
        s = coord.run["search"]
        consent = coord.search_consent
        if consent is None or not coord.planned_queries or not coord.enter("SEARCHING"):
            return []

        def stop() -> str | None:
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

        rid = coord.run["research_run_id"]
        texts, earlier = self._private_search_texts(request, file_reads), self._earlier_requests(request)
        if texts is None or earlier is None:
            s["refused"] = "RESEARCH_RECORD_UNREADABLE" if earlier is None else "PRIVATE_TERMS_UNAVAILABLE"
            self._research_emit(run, RuntimeEventType.RESEARCH_SEARCH_REFUSED, research_run_id=rid, reason=s["refused"])
            coord.save()
            return []
        denied = search_mod.private_terms(
            [*texts, *earlier], request.input or "", [q for q, _ in coord.planned_queries]
        )
        session = search_mod.SearchSession(consent=consent, budget=self.core.search_budget, stop=stop, invoke=invoke,
                                           audit=s["audit"], denied_terms=denied)
        candidates = []
        for query, origin in coord.planned_queries:
            out, why = search_mod.check_query(query, origin, denied_terms=denied, question=request.input or "")
            if out is None and why == "FORGED_ORIGIN" and origin == "USER_ORIGIN":
                # RESEARCH-ORIGIN-FALLBACK-001: a forged USER_ORIGIN is retried as
                # RESEARCH_DERIVED, so it must still pass grounding; every other
                # refusal stays a refusal.
                downgraded, why2 = search_mod.check_query(
                    query, "RESEARCH_DERIVED", denied_terms=denied, question=request.input or "")
                if downgraded is not None:
                    session.note_origin_downgrade(origin)
                    candidates.append((downgraded, "RESEARCH_DERIVED"))
                    continue
                why = why2 or why
            if out is None:
                session.refuse(origin, f"GATEWAY_{why}")
                self._research_emit(run, RuntimeEventType.RESEARCH_SEARCH_REFUSED, research_run_id=rid,
                                    reason=f"GATEWAY_{why}")
            else:
                candidates.append((out, origin))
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
                got, why = session.search(self.core.search_adapter, query, origin)
            except search_mod.Abandoned:
                coord.stop_reason = "TIME_BUDGET"
                s["calls"] = coord.run["usage"]["search_calls"] = session.calls
                s["cost"] = round(sum(r.get("cost") or 0 for r in s["audit"]), 6)
                s["unit"] = self.core.search_budget.unit
                self._research_emit(run, RuntimeEventType.RESEARCH_SEARCH_FAILED, research_run_id=rid,
                                    provider=consent.provider, reason="ABANDONED")
                coord.save()
                break
            s["calls"] = coord.run["usage"]["search_calls"] = session.calls
            s["cost"] = round(sum(r.get("cost") or 0 for r in s["audit"]), 6)
            s["unit"] = self.core.search_budget.unit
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
                if why in ("MONTHLY_BUDGET", "CERTIFICATE_FILE"):
                    s["refused"] = why
                if not why.startswith("GATEWAY_"):
                    break
            coord.save()
        return leads

    def _search_grounding(self, coord: Any, question: str, queries: list[str]) -> list[bool] | None:
        if coord.stop_reason in research_mod.HARD_STOPS:
            return None
        prompt = "QUESTION:\n" + question + "\n\nCANDIDATE QUERIES:\n" + "\n".join(
            f"Q{i + 1}: {q}" for i, q in enumerate(queries))
        try:
            data = coord.call("query_check", research_mod.QUERY_CHECK_SYSTEM, prompt, structured=True, max_tokens=300)
        except research_mod.Stop as stop:
            coord.stop_reason = stop.reason
            return None
        # The raw text shows every object, so a draft that disagrees with the answer fails closed.
        text = getattr(coord, "last_model_text", None)
        return research_mod.parse_verdicts(text if isinstance(text, str) else data, len(queries))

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
                s["skipped_leads"] += 1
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
                src = coord.bounded("fetch", lambda u=url: self.core.read_now.read(
                    u, run_id=run.run_id, workspace_id=self.core.workspace_id, record_failures=False))
            except research_mod.Stop as stop:
                coord.stop_reason = stop.reason
                src = None
            if src is None or src.status == "FAILED":
                s["unfetched_leads"] += 1
                self._research_emit(run, RuntimeEventType.RESEARCH_SOURCE_ACQUIRE_FAILED, research_run_id=rid,
                                    via="search", failure_code=getattr(src, "failure_code", None) or "TIME_BUDGET")
                continue
            final = src.final_url or src.url
            self._research_record(
                coord,
                url=final,
                host=_host_of(final),
                acquisition_mode="SEARCH_DISCOVERY",
                state="ACQUIRED_CURRENT_RUN",
                kind=src.kind,
                title=src.title,
                source_ref=src.ref,
                authority=src.authority,
                content_hash=src.content_hash,
                fetched_at=src.fetched_at,
                included_at=research_mod.utc_now(),
                read_status=src.status,
            )
            row["source_refs"].append(src.ref or src.content_hash)
            out.append(src)
            self._research_emit(run, RuntimeEventType.RESEARCH_SOURCE_ACQUIRE_COMPLETED, research_run_id=rid,
                                via="search", host=_host_of(final), read_status=src.status)
            coord.save()

    def _research_reinclude(self, item: dict) -> tuple[dict, str] | None:
        """I2: an earlier run's source, re-registered in this run from its immutable
        content-addressed snapshot: the same stored material, not freshly verified."""
        rid, content_hash = item.get("research_run_id"), item.get("content_hash")
        old = self.core.research.store.get(rid) if isinstance(rid, str) else None
        if not old or old.get("workspace_id") != self.core.workspace_id or not isinstance(content_hash, str):
            return None
        src = next((s for s in old.get("sources") or []
                    if s.get("content_hash") == content_hash and s.get("state") == "ACQUIRED_CURRENT_RUN"), None)
        text = self.core.read_now.store.text_for(content_hash) if src else None
        return (src, text) if src and text else None

    def _research_ledger(self, coord: Any, run: SaiRun, assembled: Any, read_sources: list) -> None:
        from sai.cognition.grounding import SourceMaterial, bounded_materials

        rec = coord.run
        catalog = list(run.citation_catalog or [])
        now = research_mod.utc_now()
        by_hash = {s.get("content_hash"): s for s in rec["sources"] if s.get("content_hash")}
        included: dict[str, str] = {}
        for entry in catalog:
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
            cand = self.core.growth.candidates.get(ref.get("id")) if self.core.growth is not None else None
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
                               or str(e.get("snippet") or ""),
                               segments=tuple(e.get("segments") or ()))
                for e in catalog])
            plan = rec.get("plan") or {}
            prompt = research_mod.ledger_prompt(plan, materials)
            data, analysed = None, False
            try:
                data = coord.call("ledger", research_mod.LEDGER_SYSTEM, prompt, structured=True, max_tokens=1800)
                analysed = True
                if data is None:
                    coord.fail("MODEL_FAILURE", "ledger: the model gave no usable ledger")
            except research_mod.Stop as stop:
                coord.stop_reason = stop.reason
            rows, claims = research_mod.evaluate_ledger(data, catalog, materials, included)
            rec["evidence_decision"] = self.core.reflex.evidence_formal(rows, run_id=run.run_id)
            if any(r.get("downgrade_reason") == "JEV_EVIDENCE" for r in rows):
                claims = research_mod.assess_claims(rows, materials)
            rec["ledger"], rec["claims"] = rows, claims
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
        rec["terminal_at"] = research_mod.utc_now()
        if model_resp.status == "ok" and not model_resp.error:
            model_resp.text = (model_resp.text or "") + research_mod.limitation_footer(
                rec, research_mod.answer_is_zh(request.input or ""), include_stop=synthesized)
        event = {"COMPLETED": RuntimeEventType.RESEARCH_COMPLETED, "PARTIAL": RuntimeEventType.RESEARCH_PARTIAL,
                  "CANCELLED": RuntimeEventType.RESEARCH_CANCELLED, "TIMED_OUT": RuntimeEventType.RESEARCH_TIMED_OUT,
                  "FAILED": RuntimeEventType.RESEARCH_FAILED}[terminal]
        self.core.events.emit(run_id=rec["sai_run_id"], event_type=event, request_id=None, status="ok",
                         entity_ref=EntityRef(type="core_module", id="research"),
                         safe_metadata={"research_run_id": rec["research_run_id"], "stop_reason": stop,
                                        "workspace_id": self.core.workspace_id},
                         source="sai.runtime.SaiCore")
        if terminal != "CANCELLED":
            thread = request.metadata.get("_thread_id")
            self.core.note_job("research", terminal in ("COMPLETED", "PARTIAL"), rec["research_run_id"],
                               {"view": "chats", **({"id": thread} if thread else {})})
        coord.save()

    def _research_summary(self, coord: Any, response: SaiResponse) -> dict:
        rec = coord.run
        rec["citations_used"] = [c.get("cite_id") for c in response.metadata.get("citations") or [] if c.get("cite_id")]
        coord.save()
        return research_summary(rec)

    def research_cancel(self, *, client_turn_id: str | None = None, research_run_id: str | None = None) -> dict | None:
        """Cooperative and idempotent. A terminal run is returned unchanged."""
        store = self.core.research.store
        rec = (store.get(research_run_id) if research_run_id
               else store.by_turn(workspace_id=self.core.workspace_id, client_turn_id=client_turn_id or ""))
        if rec is None or rec.get("workspace_id") != self.core.workspace_id:
            return None
        before = rec.get("cancellation_requested_at")
        rec = store.request_cancel(rec["research_run_id"]) or rec
        if not before and rec.get("cancellation_requested_at") and rec.get("sai_run_id"):
            self.core.events.emit(run_id=rec["sai_run_id"], event_type=RuntimeEventType.RESEARCH_CANCEL_REQUESTED,
                             request_id=None, status="ok", entity_ref=EntityRef(type="core_module", id="research"),
                             safe_metadata={"research_run_id": rec["research_run_id"],
                                            "workspace_id": self.core.workspace_id},
                             source="sai.runtime.SaiCore")
        return rec

    def research_claim_preview(self, research_run_id: str, claim_index: int, wording: str | None = None) -> dict | None:
        """LIVING-004D: what proposing this claim as Knowledge would mean, read-only.

        Everything trusted is derived here from the server-side ResearchRun
        record, never from the client (which sends only the wording): run
        eligibility, which current-run sources count as evidence, the search
        consent that applied. research_claim_propose saves (OQ-028 / ADR-057).
        A materially edited wording is the person's own statement
        (USER_STATEMENT); the checked quote and sources stay as lineage
        (revised_from), never as support for the new words. Confirming would
        mean the person adopted it, never external verification."""
        from sai.cognition.candidates import claim_text_key

        rec = self.core.research.store.get(research_run_id)
        if rec is None or rec.get("workspace_id") != self.core.workspace_id:
            return None
        claims = rec.get("claims") or []
        if isinstance(claim_index, bool) or not isinstance(claim_index, int) or not 0 <= claim_index < len(claims):
            return None
        c = claims[claim_index]
        search = rec.get("search") or {}
        consent = search.get("consent") if search.get("calls") else "NOT_APPLICABLE"
        reasons = []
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
        provenance: dict[str, Any]
        if edited:
            provenance = {"origin": "USER_STATEMENT", "research_run_id": research_run_id,
                          "revised_from": {"claim": c["claim"], "support": support, "source_refs": refs}}
        else:
            provenance = {"origin": "SOURCE_GROUNDED" if supporting else "MODEL_INFERENCE",
                          "research_run_id": research_run_id, "support": support, "source_refs": refs}
        existing = None
        try:
            from sai.knowledge.claims import ClaimStore

            existing = ClaimStore.for_library(self.core.library).find_research_claim(
                research_run_id, claim_index, text)
        except Exception:
            existing = None
        can_save = not reasons and getattr(self.core, "library", None) is not None
        return {
            "research_run_id": research_run_id, "claim_index": claim_index, "claim": c["claim"],
            "wording": text, "edited": edited, "status": c.get("status"),
            "evidence_scope": "ORIGINAL_CLAIM_ONLY" if edited else "CURRENT_WORDING",
            "supporting": supporting, "challenging": challenging, "context": context, "sources": ordered,
            "limitations": c.get("limitations") or [], "unresolved": c.get("unresolved") or [],
            "relation_origin": "MODEL_DERIVED", "external_verification": "NOT_PERFORMED",
            "confirmation_means": "USER_ADOPTION", "consent": {"search": consent or "NOT_APPLICABLE",
                                                               "knowledge_write": "EXPLICIT_USER_PROPOSAL"},
            "provenance": provenance, "would_be": {"kind": "CLAIM", "status": "candidate"},
            "eligible": not reasons, "reasons": reasons, "can_save": can_save,
            "save_blocked": None if can_save or reasons else "KNOWLEDGE_UNAVAILABLE",
            "proposed_candidate_id": existing.id if existing is not None else None,
        }

    def research_claim_propose(self, research_run_id: str, claim_index: int, wording: str | None = None) -> dict | None:
        """SAI-320 / ADR-124: save the previewed claim into the claim store,
        only for the person's explicit action on the allowed-origin local seam.
        None when the run/claim is not this Workspace's; ValueError(reason) when
        not eligible."""
        from sai.knowledge.claims import ClaimStore
        from sai.knowledge.research_claims import propose_from_research

        p = self.research_claim_preview(research_run_id, claim_index, wording)
        if p is None:
            return None
        if p["reasons"]:
            raise ValueError(p["reasons"][0])
        if getattr(self.core, "library", None) is None:
            raise ValueError("KNOWLEDGE_UNAVAILABLE")
        return propose_from_research(ClaimStore.for_library(self.core.library), p)


def _claim_source(rec: dict, cite: Any) -> dict | None:
    """LIVING-004D / OQ-028: the immutable, finalized ref of an eligible
    current-run source for this cite, or None (forged cite, historical /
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


def _host_of(url: str) -> str:
    from urllib.parse import urlsplit

    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def research_summary(rec: dict) -> dict:
    """LIVING-004B: what a message keeps about its research run, states,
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

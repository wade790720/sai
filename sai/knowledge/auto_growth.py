"""New sources grow and are refined by themselves, under one standing grant of the Owner.

    activation ──► auto_growth.jsonl ──► worker ──► guarded router ──► growth / refine
    Settings   ──► grants.jsonl ─────────────────────┘ (checked and counted before every send)

The grant is one row of grants.jsonl, purpose `library_auto_growth`. It names the provider, the models of each step,
the egress host, a token limit, an optional money limit and an expiry of at most 30 days. Only the Owner route writes
one. A new one revokes the old one. A run belongs to the grant it started under: once another grant exists it sends
nothing more.

The queue is append-only; the latest row per item wins:

- item  {id: "growth:<source id>" | "refine:<source id>", step, source_id, state, reason, origin, waiting?}
        or {id: "organize:<run>", step: organize, source_id: ""}: once the queue drains, one organise run for the
        未歸屬 sources no model was asked about yet (ADR-134 point 8). It sends on the refine models.
        or {id: "essence:region:<region id>", step: essence, source_id: ""}: the last essence a person asked for of
        that region. An older row has a random id instead, so it is counted but names no region.
        `waiting`: sends of other presses for the same region that had no answer yet when this row was written.
- send  {id, item, grant_id, tokens, source_ids?}: written before a request leaves. It counts the tokens and marks
        the item as sent. An organise send names its batch in `source_ids`, so a restart knows which sources a lost
        request asked about.
- settle {id, tokens}: what the request used. A send without one keeps its estimate.

A settle row is written only after the caller stored the answer. So an item cut off after a send without one has no
recorded answer: it becomes uncertain and is sent again only when the Owner asks.

Each request leaves once, so the calls the preview showed are the most the queue makes. An item goes back in line only
for requests that did not leave or that the provider refused.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from sai.file_lock import file_lock, try_lock
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.knowledge.auto_growth_guard import Stopped, _Guard
from sai.knowledge.auto_growth_queue import DONE, FAILED, PENDING, RETRY, SENT, SKIPPED, UNCERTAIN, _Queue, rests
from sai.knowledge.auto_organize import organise
from sai.knowledge.independence import source_independence_key
from sai.knowledge.job_rows import _stat
from sai.knowledge.library_reorg import ReorgError
from sai.knowledge.standing_grant import (
    consent_of,
    held,
    newest,
    pay_per_use,
    period_start,
    shown_grant,
    stored_list,
    used_in_period,
)
from sai.models.egress import egress_host, stays_here
from sai.models.provider_chain import CHAIN_SWITCH

PURPOSE = "library_auto_growth"
VERSION = 1
MAX_TTL_HOURS = 24 * 30
#: Covers one import of 300 files at the queue estimator (measured 7,396,200).
DEFAULT_TOKENS = 8_000_000
PLAN_DEFAULT = ""
PROMPT_ALLOWANCE = 4000
#: Tokens the Codex CLI adds to every request. Measured 2026-12: 18,000 to 20,000 in for about 10,000 characters.
CODEX_OVERHEAD = 12_000

GROWTH, REFINE, ORGANIZE = "growth", "refine", "organize"
#: Started by a person only (standing_runs.essence). The queue never sends one.
ESSENCE = "essence"
REGION_ESSENCE = f"{ESSENCE}:region:"
NEW, WAITING, ALL = "new", "waiting", "all"

SOURCE_GONE = frozenset({"source_deleted", "source_replaced", "source_not_active", "same_content"})
REFUSED_WAIT_S = 300
LOST_WAIT_S, LOST_WAIT_CAP_S = 300, 6 * 3600
BUSY_WAIT_S = 30
#: An idle queue reads the Library again after this long, also when no file it watches changed.
LOOK_AGAIN_S = 300

_log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def on_plan_default(router: Any, provider: str | None) -> bool:
    engine = (getattr(router, "providers", None) or {}).get(provider)
    return provider == "codex_subscription" and getattr(engine, "model", None) == PLAN_DEFAULT


def route(router: Any, *, prefer_mock: bool = False, wait: bool = False) -> tuple[str | None, dict[str, list[str]]]:
    """(provider, the models of each step) of the first standing provider. Cooling still counts."""
    from sai.knowledge.standing_grant import first_standing_provider
    from sai.models.provider_chain import provider_chain
    from sai.models.schema import Capability

    provider = first_standing_provider(router, prefer_mock=prefer_mock, wait=wait)
    plan = [PLAN_DEFAULT] if on_plan_default(router, provider) else []
    return provider, {
        GROWTH: provider_chain(router, provider, Capability.KNOWLEDGE_EXTRACTION.value) or plan,
        REFINE: provider_chain(router, provider, Capability.FAST.value) or plan,
    }


def _chain_of(step: str) -> str:
    """Every step but growth uses the refine models: they ask for Capability.FAST."""
    return GROWTH if step == GROWTH else REFINE


def _over(grant: dict[str, Any], tokens: int) -> str | None:
    if tokens > int(grant["max_tokens"]):
        return "token_budget"
    if grant.get("max_cost_usd") is not None and tokens / 1_000_000 * float(grant["price_per_mtok_usd"]) > float(
        grant["max_cost_usd"]
    ):
        return "cost_budget"
    return None


class AutoGrowth:
    """The grant, the queue and its one worker thread. Construction starts nothing and writes nothing."""

    def __init__(self, core: Any, *, poll_s: float = 5.0) -> None:
        self.core = core
        self.jobs = core.library_jobs
        self.library = core.library
        base = self.library.file.parent
        self.file = base / "auto_growth.jsonl"
        self._lock_file = base / "auto_growth.lock"
        self._worker_lock_file = base / "auto_growth_worker.lock"
        self._poll_s = poll_s
        self._worker_lock: Any = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._seen: Any = ()
        self._queue = _Queue([])
        self._hold: tuple[str, float | None, str] | None = None
        self._lost_in_a_row = 0
        self._grown: str | None = None
        #: The stored state at the last look, and whether it held a source to organise. `_filled`: the same for
        #: include all, which fills in what the queue never held.
        self._looked: tuple[Any, bool] = (None, False)
        self._filled: Any = None
        #: Whether a source is longer than one growth request (growth_parts.Grown).
        self.long: dict[str, bool] = {}
        #: Organise runs in a row that failed or sent nothing and left this source, and when it may go again.
        self._spaced: dict[str, tuple[int, float]] = {}
        #: The unreadable files at the last placing. A stop can come between an answer and the placing of its sources,
        #: and a suggestion for a hidden source waits for its file.
        self._placed_with: list[str] | None = None

    def queue(self) -> _Queue:
        try:
            stat = self.file.stat()
            seen: Any = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            seen = None
        if seen != self._seen:
            rows, _stats = read_jsonl_safe(self.file)
            self._queue, self._seen = _Queue([r for r in rows if r.get("v") == VERSION]), seen
        return self._queue

    def _locked(self) -> Any:
        return file_lock(self._lock_file)

    def _write(self, kind: str, row: dict[str, Any]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        append_jsonl_line(
            self.file, json.dumps({"v": VERSION, "type": kind, **row, "at": _now().isoformat()}, ensure_ascii=False)
        )

    def _set(
        self,
        item: dict[str, Any],
        state: str,
        reason: str | None = None,
        *,
        origin: str | None = None,
        waiting: Sequence[str] = (),
    ) -> None:
        self._write(
            "item",
            {
                "id": item["id"],
                "step": item["step"],
                "source_id": item["source_id"],
                "state": state,
                "reason": reason,
                "origin": origin or item["origin"],
                **({"waiting": list(waiting)} if waiting else {}),
            },
        )

    def grant(self) -> dict[str, Any] | None:
        return newest(self.jobs.grants_file, self.library.workspace_id)

    def used_tokens(self, grant: dict[str, Any] | None = None) -> int:
        """Tokens counted in the current 30-day period of this grant."""
        grant = grant or self.grant()
        if grant is None:
            return 0
        return used_in_period([row for row in read_jsonl_safe(self.file)[0] if row.get("v") == VERSION], grant)

    def problem(self, step: str | None = None, *, queued: bool = False) -> dict[str, Any] | None:
        """{reason, until} when nothing may be sent now, else None. `queued`: by the queue, not by a person."""
        grant = self.grant()
        reason = self._grant_problem(grant)
        if reason is None and grant is not None:
            reason = _over(grant, self.used_tokens(grant) + 1)
        if reason or grant is None:
            return {"reason": reason, "until": None}
        hold = self._hold
        if hold is not None:
            held, until, grant_id = hold
            if grant_id == grant["id"] and (until is None or until > time.time()):
                return {"reason": held, "until": until and datetime.fromtimestamp(until, timezone.utc).isoformat()}
        live = route(self.core.router, prefer_mock=self.core.prefer_mock)[1]
        for name in (_chain_of(step),) if step else (GROWTH, REFINE):
            cooling: list[Any] = []
            for model in live[name] or grant["chains"][name]:
                state = self.cooling(grant["provider"], model, name, queued=queued)
                if state is None:
                    cooling = []
                    break
                cooling.append(state)
                if state.last_error_code not in CHAIN_SWITCH:
                    break  # The walk stops here too (ADR-087).
            if cooling:
                first = min(cooling, key=lambda s: s.cooldown_until)
                code = first.last_error_code or "PROVIDER_ERROR"
                if code in ("AUTH_FAILED", "BILLING_REQUIRED", "INVALID_MODEL"):
                    return {"reason": code if code != "INVALID_MODEL" else "invalid_chain", "until": None}
                return {"reason": code, "until": datetime.fromtimestamp(first.cooldown_until, timezone.utc).isoformat()}
        return None

    def _grant_problem(self, grant: dict[str, Any] | None) -> str | None:
        from sai.knowledge.standing_grant import grant_ask

        if grant is None or grant.get("revoked_at"):
            return "off"
        problem = self.jobs.grant_problem(grant, paid=True)
        if problem:
            return problem
        if not self.core.growth.enabled:
            return "growth_off"
        router, provider = self.core.router, grant["provider"]
        if router is None or provider == "mock" and not self.core.prefer_mock:
            return "no_model"
        ask = grant_ask(router, grant, prefer_mock=self.core.prefer_mock)
        if ask:
            return ask
        if provider not in (router.eligible_providers() or []):
            return "no_model"
        return None

    def cooling(self, provider: str, model: str | None, step: str, *, queued: bool = False) -> Any:
        """The route's health while it cools down, else None. The queue waits longer after a rate limit."""
        from sai.models.schema import Capability

        router = self.core.router
        capability = Capability.KNOWLEDGE_EXTRACTION if step == GROWTH else Capability.FAST
        chain = router.model_chain(provider, capability.value) or [PLAN_DEFAULT]
        model = model or chain[0]
        return router.health.resting(provider, model, len(chain)) if queued else router.health.cooling(provider, model)

    def _source_check(self) -> Any:
        library = self.library
        active, withdrawn = library._active_ids(), library.withdrawn_ids(library.workspace_id)
        out = library.taken_away(active)
        index = library._lineage_index()

        def check(source_id: str) -> str | None:
            if source_id in withdrawn:
                return "source_deleted"
            chain = index["chains"].get(index["lineage_of"].get(source_id)) or [{"id": source_id}]
            if chain[-1]["id"] != source_id and chain[-1]["id"] in active:
                return "source_replaced"
            if source_id not in active or source_id in out:
                return "source_not_active"
            row = index["row_of"].get(index["content"].get(source_id))
            return "same_content" if source_id in index["hidden"] and row != source_id and row in active else None

        return check

    def _missing(self, source_ids: list[str]) -> list[dict[str, Any]]:
        """`again`: a long source of which growth read only the start (growth_parts.Grown)."""
        from sai.runtime import growth_parts, refine

        grown, refined, known = growth_parts.Grown(self), refine.source_flags(self.library, source_ids), self.queue()
        out = []
        for sid in source_ids:
            whole, again = grown.of(sid)
            for step, have, over in ((GROWTH, whole, again), (REFINE, refined[sid], False)):
                item = known.items.get(f"{step}:{sid}")
                if not have and (item is None or item["state"] == SKIPPED or over and item["state"] == DONE):
                    out.append({"id": f"{step}:{sid}", "step": step, "source_id": sid, "again": over})
        return out

    def _backfill(self) -> list[dict[str, Any]]:
        check = self._source_check()
        ids = [sid for sid in sorted(self.library._active_ids()) if check(sid) is None]
        current = set(ids)
        waiting = [
            i for i in self.queue().items.values() if i["state"] in (PENDING, SENT) and i["source_id"] in current
        ]
        return [*waiting, *self._missing(ids)]

    def _requests(self, items: list[dict[str, Any]], provider: str, window_chars: int) -> list[int]:
        from sai.runtime import growth_parts, refine, understand
        from sai.runtime import refine_structure as structure

        answers, known = understand._rows(self.library), self.queue().items
        extra = PROMPT_ALLOWANCE + (CODEX_OVERHEAD if provider == "codex_subscription" else 0)
        out = []
        for item in items:  # also one whose text another has: after an unusable answer both are asked
            segments, row = self.library.segments(item["source_id"]), known.get(str(item.get("id")), item)
            if item["step"] == GROWTH:
                held = growth_parts.answers_of(self.library, item["source_id"], answers)
                out += [n + extra for n in growth_parts.sizes(held, row, segments, self._text(segments))]
            elif not structure.skipped(segments):
                out += [
                    len(part["text"]) + refine.MAX_OUTPUT_TOKENS + extra
                    for part in understand.windows(segments, window_chars)
                ]
        return out

    def preview(self, *, wait: bool = True) -> dict[str, Any]:
        """What turning it on would allow and what the backfill would send. Sends nothing."""
        from sai.runtime import refine

        provider, chains = route(self.core.router, prefer_mock=self.core.prefer_mock, wait=wait)
        if provider == "mock" and not self.core.prefer_mock or not all(chains.values()):
            provider = None
        window_chars = refine._window_chars(self.core.router, provider, chains[REFINE]) if provider else None
        items = self._backfill() if provider else []

        def part(items: list[dict[str, Any]]) -> dict[str, Any]:
            requests = self._requests(items, provider, window_chars) if items else []
            scope = hashlib.sha256("\n".join(sorted(i["id"] for i in items)).encode("utf-8")).hexdigest()[:16]
            return {
                "sources": len({i["source_id"] for i in items}),
                "calls": len(requests),
                "tokens": sum(requests),
                "scope": scope,
            }

        return {
            "purpose": PURPOSE,
            "provider": provider,
            "chains": chains if provider else None,
            "egress_host": egress_host(self.core.router, provider) if provider else None,
            "local": stays_here(self.core.router, provider),
            "window_chars": window_chars,
            "default_tokens": DEFAULT_TOKENS,
            "max_ttl_hours": MAX_TTL_HOURS,
            "pay_per_use": pay_per_use(provider),
            "waiting": part([i for i in items if "origin" in i]),
            "backfill": part(items),
        }

    def status(self) -> dict[str, Any]:
        from sai.runtime.standing_runs import is_paused

        self.maybe_renew()
        grant, queue = self.grant(), self.queue()
        counts = dict.fromkeys((PENDING, DONE, SKIPPED, UNCERTAIN, FAILED), 0)
        for item in queue.items.values():
            counts[PENDING if item["state"] == SENT else item["state"]] += 1
        on = grant is not None and not grant.get("revoked_at")
        problem = self.problem(queued=True)
        paused = on and is_paused(problem)
        names, uncertain = self.library.region_index().names, []
        for item in queue.items.values():
            region = item["id"].removeprefix(REGION_ESSENCE) if item["id"].startswith(REGION_ESSENCE) else None
            if item["state"] == UNCERTAIN and (item["source_id"] or region in names):
                row = {"source_id": item["source_id"], "step": item["step"], "reason": item.get("reason")}
                uncertain.append({**row, "region_id": region, "region_name": names[region]} if region else row)
        return {
            "on": on,
            "problem": problem,
            "counts": counts,
            "paused": paused,
            "paused_line": "自動整理已暫停" if paused else None,
            "uncertain": uncertain,
            "grant": shown_grant(grant, self.used_tokens(grant)) if on and grant is not None else None,
        }

    def turn_on(
        self,
        consent: dict[str, Any],
        *,
        max_tokens: int | None,
        ttl_hours: float | None,
        max_cost_usd: float | None,
        price_per_mtok_usd: float | None,
        via: str = "POST /v1/library/grants",
        same_consent: bool = False,
    ) -> dict[str, Any]:
        """Called only from a person's first-run or Settings action. `same_consent`: Sai writes the grant after a
        provider change, so the older sources stay those of the consent the person gave."""
        from sai.knowledge.standing_grant import in_use, older_sources

        self.jobs._check_budgets(max_tokens, ttl_hours, max_cost_usd, price_per_mtok_usd)
        if max_cost_usd is not None and not price_per_mtok_usd:
            raise ReorgError("price_required")
        with self._locked():
            shown = self.preview(wait=False)
            if not shown["provider"]:
                raise ReorgError("no_model")
            include = consent.get("include")
            part = shown["backfill" if include == ALL else "waiting"]
            if (
                any(consent.get(k) != shown[k] for k in ("provider", "egress_host"))
                or include not in (NEW, WAITING, ALL)
                or consent.get("scope") != part["scope"]
            ):
                raise ReorgError("consent_mismatch", 409)
            if shown["pay_per_use"] and max_tokens is None:
                raise ReorgError("max_tokens_required")
            if include == ALL:
                for item in self._backfill():
                    if "origin" not in item:
                        self._set(item, PENDING, origin="backfill")
            elif include == NEW:
                for item in self.queue().pending():
                    self._set(item, SKIPPED, "before_switch")
            now = _now()
            hours = min(max(float(ttl_hours or MAX_TTL_HOURS), 0.01), MAX_TTL_HOURS)
            row = {
                "id": f"grant_{uuid4().hex[:12]}",
                "v": VERSION,
                "purpose": PURPOSE,
                "workspace_id": self.library.workspace_id,
                "provider": shown["provider"],
                "chains": shown["chains"],
                "egress_host": shown["egress_host"],
                "include": include,
                "window_chars": shown["window_chars"],
                "max_tokens": max(int(max_tokens or DEFAULT_TOKENS), 1),
                "max_cost_usd": max_cost_usd,
                "price_per_mtok_usd": price_per_mtok_usd,
                "expires_at": (now + timedelta(hours=hours)).isoformat(),
                "revoked_at": None,
                "period_started_at": now.isoformat(),
                "authorization": {
                    "actor": "owner",
                    "via": via,
                    "at": now.isoformat(),
                    "preview": {k: shown[k] for k in ("waiting", "backfill")},
                },
                "at": now.isoformat(),
            }
            old = self.grant()
            row["consent"] = consent_of(old) if same_consent and old else {"id": row["id"], "include": include}
            with self.jobs._lock:
                row["in_use"] = older_sources(self, old) if same_consent and old is not None else sorted(in_use(self))
                if old is not None:
                    self.jobs.revoke(old["id"])
                self.jobs._append(self.jobs.grants_file, row)
        self._lost_in_a_row = 0
        self._spaced.clear()
        self._wake.set()
        return row

    def from_person(
        self,
        *,
        via: str,
        include: str = NEW,
        max_tokens: int | None = None,
        max_cost_usd: float | None = None,
        price_per_mtok_usd: float | None = None,
        same_consent: bool = False,
    ) -> dict[str, Any]:
        """Write one grant from first run or Settings. Sends nothing."""
        shown = self.preview()
        if not shown["provider"]:
            raise ReorgError("no_model")
        if include not in (NEW, WAITING, ALL):
            include = NEW
        part = shown["backfill" if include == ALL else "waiting"]
        consent = {k: shown[k] for k in ("purpose", "provider", "chains", "egress_host", "window_chars")}
        consent.update(include=include, scope=part["scope"])
        return self.turn_on(
            consent,
            max_tokens=max_tokens,
            ttl_hours=None,
            max_cost_usd=max_cost_usd,
            price_per_mtok_usd=price_per_mtok_usd,
            via=via,
            same_consent=same_consent,
        )

    def on_settings_change(self) -> None:
        """A Settings change that moves the first usable provider writes a new grant.

        A pay-per-use first provider is not written here. The grant stays, status pauses, and
        Settings asks for the cap and optional price before a new grant is written.
        """
        from sai.knowledge.standing_grant import first_standing_provider, grant_ask

        grant = self.grant()
        if grant is None or grant.get("revoked_at"):
            return
        ask = grant_ask(self.core.router, grant, prefer_mock=self.core.prefer_mock)
        if ask in ("key_removed", "signed_out"):
            return
        first = first_standing_provider(self.core.router, prefer_mock=self.core.prefer_mock)
        if first is None:
            return
        host = egress_host(self.core.router, first)
        if first == grant["provider"] and host == grant["egress_host"]:
            return
        if pay_per_use(first):
            return
        try:
            self.from_person(
                via="settings",
                include=WAITING,
                max_tokens=grant.get("max_tokens"),
                max_cost_usd=grant.get("max_cost_usd"),
                price_per_mtok_usd=grant.get("price_per_mtok_usd"),
                same_consent=True,
            )
        except ReorgError:
            _log.exception("standing grant: Settings change did not write a new grant")

    def maybe_renew(self) -> dict[str, Any] | None:
        """Append one renewed row when the daily check finds the grant still in force."""
        from sai.knowledge.standing_grant import renewed_row, should_renew

        grant = self.grant()
        if grant is None or not should_renew(grant) or self._grant_problem(grant):
            return None
        with self._locked():
            grant = self.grant()
            if grant is None or not should_renew(grant) or self._grant_problem(grant):
                return None
            row = renewed_row(grant)
            with self.jobs._lock:
                self.jobs._append(self.jobs.grants_file, row)
            return row

    def on_activated(self, source_ids: list[str]) -> None:
        """Queue sources a person just activated, except those `held`. With the switch off this writes nothing."""
        try:
            with self._locked():
                grant = self.grant()
                if grant is None or grant.get("revoked_at"):
                    return
                came, left = self._came(grant), held(self, grant, source_ids)
                for item in self._missing([sid for sid in source_ids if sid not in left]):
                    if not item["again"] or came is None or item["source_id"] in came:
                        self._set(item, PENDING, origin="activation")
            for sid in source_ids:
                self._spaced.pop(sid, None)
            self._wake.set()
        except Exception:
            _log.exception("auto growth: the activated sources were not queued")

    def retry(self, source_id: str) -> dict[str, Any]:
        with self._locked():
            items = [
                i
                for i in self.queue().items.values()
                if i["source_id"] == source_id and i["state"] in (UNCERTAIN, FAILED)
            ]
            if not items or not self.library._visible(source_id):
                raise ReorgError("not_found", 404)
            for item in items:
                self._set(item, PENDING, origin=RETRY)
        self._wake.set()
        return self.source_view(source_id)

    def source_view(self, source_id: str) -> dict[str, Any]:
        """{growth, refine, region: {state, reason, until}} for the source page. State None: never queued, or for the
        region placed already, not asked and not going to be."""
        from sai.runtime import growth_parts, refine

        items, problem, grown = self.queue().items, self.problem(queued=True), growth_parts.Grown(self)
        out: dict[str, Any] = {}
        for step in (GROWTH, REFINE):
            item = items.get(f"{step}:{source_id}")
            # A step the switch left out can be done by hand since, and that run changes no item of the queue.
            have: Any = False
            if item is None or item["reason"] == "before_switch":
                note = refine.source_flags(self.library, [source_id])[source_id]
                whole = note and (item is None or note["status"] == "SUCCEEDED")
                have = grown.of(source_id)[0] if step == GROWTH else whole
            if item is None or have:
                off = not have and (problem or {}).get("reason") == "off"
                out[step] = {"state": DONE if have else None, "reason": "off" if off else None, "until": None}
            elif item["state"] in (PENDING, SENT):
                now = problem if rests(item) else self.problem()
                out[step] = {"state": PENDING, "reason": None, "until": None, **(now or {})}
            else:
                out[step] = {"state": item["state"], "reason": item["reason"], "until": None}
        out[GROWTH] = growth_parts.view(self, source_id, grown, out[GROWTH])
        return {**out, ORGANIZE: self._region_view(source_id, problem)}

    def _region_view(self, source_id: str, problem: dict[str, Any] | None) -> dict[str, Any]:
        """pending: an organise run will ask about this source. done: it was asked, and it is still under 未歸屬.
        `new_region` is the reason when the answer was a region that waits for the weekly review."""
        reorg, grant = self.core.library_reorg, self.grant()
        state = reason = None
        if source_id not in self.library.region_index().primary:
            if source_id in reorg.asked():
                state = DONE
                reason = "new_region" if any(p["source_id"] == source_id for p in reorg.pending()) else None
            elif grant is not None and not grant.get("revoked_at") and self._source_check()(source_id) is None:
                came = self._came(grant)
                state = PENDING if came is None or source_id in came else None
        return {"state": state, "reason": reason, "until": None, **((problem or {}) if state == PENDING else {})}

    def reserve(
        self,
        item: dict[str, Any],
        grant_id: str,
        model: str | None,
        request: Any,
        batch: Sequence[str] = (),
    ) -> tuple[str | None, int, str | None]:
        """(send id, counted tokens, None) when this request may leave now, else (None, 0, reason)."""
        from sai.knowledge.job_requests import estimate_tokens

        if self._stop.is_set():
            return None, 0, "stopping"
        # The jobs lock: no press may take a source of this batch between the check and the send row.
        with self._locked(), self.jobs._lock:
            grant = self.grant()
            if grant is None or grant["id"] != grant_id:
                return None, 0, "grant_changed"
            if batch and self.jobs.in_flight().intersection(batch):
                return None, 0, "already_running"
            reason = self._grant_problem(grant)
            live = route(self.core.router, prefer_mock=self.core.prefer_mock)[1]
            chain = _chain_of(item["step"])
            allowed = live[chain] or grant["chains"][chain]
            if reason is None and (model or PLAN_DEFAULT) not in allowed:
                reason = "engine_changed"
            check = self._source_check()
            for sid in item.get("source_ids") or ([item["source_id"]] if item["source_id"] else []):
                reason = reason or check(sid)
            if reason:
                return None, 0, reason
            tokens = estimate_tokens(request) + (CODEX_OVERHEAD if grant["provider"] == "codex_subscription" else 0)
            reason = _over(grant, self.used_tokens(grant) + tokens)
            if reason:
                return None, 0, reason
            send_id = f"send_{uuid4().hex[:12]}"
            row = {"id": send_id, "item": item["id"], "grant_id": grant["id"], "tokens": tokens}
            row["period"] = period_start(grant)
            self._write("send", {**row, "source_ids": list(batch)} if batch else row)
            return send_id, tokens, None

    def settle(self, send_id: str, tokens: int) -> None:
        with self._locked():
            self._write("settle", {"id": send_id, "tokens": tokens})

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Also goes on with an organise job that the last stop interrupted."""
        self.jobs.start()
        self._stop.clear()
        if not self.is_running:
            self._thread = threading.Thread(target=self._loop, name="auto-growth", daemon=True)
            self._thread.start()

    def stop(self, *, timeout: float | None = 5.0) -> bool:
        """True when the thread has ended. A request that already left is waited for up to `timeout`."""
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
        return not self.is_running

    def _loop(self) -> None:
        try:
            while not self._stop.is_set():
                try:
                    self.maybe_renew()
                    if self.run_next():
                        continue
                except Exception:
                    _log.exception("auto growth")
                if self._wake.wait(self._poll_s):
                    self._wake.clear()
        finally:
            self.release()

    def release(self) -> None:
        if self._worker_lock is not None:
            self._worker_lock.close()
            self._worker_lock = None

    def _take_queue(self) -> bool:
        if self._worker_lock is None:
            self._worker_lock = try_lock(self._worker_lock_file)
            if self._worker_lock is None:
                return False
            with self._locked():
                queue = self.queue()
                for item in [i for i in queue.items.values() if i["state"] == SENT or queue.open.get(i["id"])]:
                    if queue.open.get(item["id"]):
                        self._end_sent(item, UNCERTAIN, "interrupted")
                    elif item["step"] == ESSENCE:
                        self._set(item, DONE)
                    else:
                        self._back_in_line(item["id"])
        for item in [i for i in self.queue().items.values() if i["step"] == ORGANIZE and i["state"] == SENT]:
            with self._locked():
                self._end_sent(item, UNCERTAIN, "interrupted")
        return True

    def _end_sent(self, item: dict[str, Any], state: str, reason: str | None) -> bool:
        """End an item whose last request left and has no stored answer. The sources of an organise request are marked
        asked first. While that mark cannot be written the send stays open, so nobody sends them (in_flight), and
        the next round tries again."""
        try:
            self.core.library_reorg.mark_asked(sorted(self.queue().out_of(item["id"])))
        except OSError:
            _log.exception("auto growth: the sources of %s are not marked asked yet", item["id"])
            return False
        self._set(item, state, reason)
        return True

    def _back_in_line(self, item_id: str) -> None:
        from sai.knowledge.standing_grant import sent_before

        item, grant = self.queue().items[item_id], self.grant()
        if item["state"] != SENT:
            return
        if grant is not None and sent_before(self, grant, item["grant_id"]):
            self._set(item, SKIPPED, "before_switch")
        else:
            self._set(item, PENDING, origin=None if rests(item) else "retried")  # one press is one try

    def run_next(self) -> bool:
        """Work on the first item. False when there is nothing to do now."""
        if not self.file.exists() or not self._take_queue():
            return False
        # An item whose collection file cannot be read waits here, so it starts by itself once the file is readable.
        unread = self.library.unread(self.library.workspace_id)
        if unread.ids != self._placed_with:
            self.core.library_reorg.place_unplaced()
            self._placed_with = unread.ids
        grant = self.grant()
        if grant is not None:
            self._fill_in(grant, unread.ids)
        item = next((i for i in self.queue().pending() if not unread.hides(i["source_id"])), None)
        if item is None and grant is not None:
            item = self._queue_organize()
        if grant is None or item is None or self.problem(item["step"], queued=rests(item)):
            self._flush_grown()
            return False
        guard = _Guard(self, item, grant)
        guard.queued = rests(item)
        gone = None if item["step"] == ORGANIZE else self._source_check()(item["source_id"])
        if gone:
            state, reason = SKIPPED, gone
        else:
            step = {GROWTH: self._grow, REFINE: self._refine, ORGANIZE: self._organize}[item["step"]]
            try:
                state, reason = step(item, guard)
            except Exception as exc:
                _log.exception("auto growth: %s", item["id"])
                state, reason = (UNCERTAIN if guard.lost else FAILED), type(exc).__name__
        if state == PENDING and reason in SOURCE_GONE:
            state = SKIPPED
        ended = True
        with self._locked():
            if state == PENDING:
                self._back_in_line(item["id"])
            elif item["step"] == ORGANIZE and state != DONE and (guard.lost or guard.answered):
                ended = self._end_sent(item, state, reason)
            else:
                self._set(item, state, reason)
        if ended:
            guard.finish()
        self._pause(item, state, reason, guard)
        if item["step"] == ORGANIZE and state != PENDING:
            self._space_out(grant, guard.planned, idle=state == FAILED or not guard.left)
        self._tell_grown(item, state)
        return True

    def _space_out(self, grant: dict[str, Any], planned: list[str] | None, *, idle: bool) -> None:
        """The sources that a run which failed or sent nothing left are tried again later and later. Others do not
        wait for them. `planned`: the sources of the run, None when it failed before it chose them."""
        if not idle:
            for sid in planned or ():
                self._spaced.pop(sid, None)
            return
        for sid in [row["id"] for row in self._organize_rows(grant) if planned is None or row["id"] in planned]:
            tries = self._spaced.get(sid, (0, 0.0))[0]
            self._spaced[sid] = (tries + 1, time.monotonic() + min(BUSY_WAIT_S * 2**tries, LOST_WAIT_CAP_S))

    def _held_back(self) -> set[str]:
        """The sources that wait after a run that failed."""
        now = time.monotonic()
        return {sid for sid, (_tries, until) in list(self._spaced.items()) if until > now}

    def _stored_state(self) -> tuple[Any, ...]:
        """Changes whenever something the organise sources depend on is stored: a source, a choice, a suggestion, a
        job, a send, a grant, a source taken into or out of use, a file that became readable."""
        reorg, jobs = self.core.library_reorg, self.jobs
        files = [self.file, self.library.file, reorg.file, jobs.jobs_file, jobs.grants_file]
        return (
            *map(_stat, files),
            frozenset(self.library._active_ids()),
            tuple(self.library.unread(self.library.workspace_id).ids),
            frozenset(self._held_back()),
            int(time.monotonic() // LOOK_AGAIN_S),
        )

    def _queue_organize(self) -> dict[str, Any] | None:
        """The one place that decides whether an organise run is due: the queue drained, no job is running, and the
        stored state holds a 未歸屬 source that this grant may send and no model was asked about. Nothing else marks a
        run as due, so whatever frees a source needs no call here. An idle queue reads the Library once per state."""
        grant = self.grant()
        if grant is None or grant.get("revoked_at") or self.jobs.working():
            return None
        seen = self._stored_state()
        if seen != self._looked[0]:
            self._looked = seen, bool(self._organize_rows(grant))
        if not self._looked[1] or self._grant_problem(grant):
            return None
        item = {"id": f"organize:{uuid4().hex[:12]}", "step": ORGANIZE, "source_id": "", "origin": "drain"}
        with self._locked():
            self._set(item, PENDING)
        return self.queue().items[item["id"]]

    def _fill_in(self, grant: dict[str, Any], unread: list[str]) -> None:
        """Queue the sources of this grant of which growth read only the start, or that were copies without a row. Under
        include all also those the queue has never held: not readable, or not in use, when the grant was given."""
        active = frozenset(self.library._active_ids())
        seen = (grant["id"], tuple(unread), active)
        if grant.get("revoked_at") or seen == self._filled:
            return
        check, came = self._source_check(), self._came(grant)
        with self._locked():
            known = self.queue().items
            for item in self._missing([s for s in sorted(active) if (came is None or s in came) and check(s) is None]):
                row = known.get(item["id"])
                start_only = row is not None and row["state"] == DONE
                shown = row is not None and row["reason"] == "same_content"  # a copy that got a row of its own since
                if start_only or shown or came is None and (row is None or row["reason"] == "before_switch"):
                    self._set(item, PENDING, origin="backfill")
        self._filled = seen

    def _organize_rows(self, grant: dict[str, Any]) -> list[dict[str, Any]]:
        """The unasked 未歸屬 sources this grant may send: each passes the refine and growth source check. Only a
        grant with include all takes the older backlog; under include new or waiting a source counts when this
        grant sent one of its growth or refine items, or one was queued after the grant was given. A grant that
        does not say when it was given counts only what it sent. A source that waits after a failed run is left out."""
        check, busy = self._source_check(), self.jobs.in_flight() | self._held_back()
        rows = [
            row
            for row in self.core.library_reorg.catalogue(unasked=True)
            if row["id"] not in busy and check(row["id"]) is None
        ]
        came = self._came(grant)
        return rows if came is None else [row for row in rows if row["id"] in came]

    def _came(self, grant: dict[str, Any]) -> set[str] | None:
        """The sources that came under the consent of this grant; None: every source. One that was in use when it was
        given did not, whatever the times say, unless a grant of this consent sent it."""
        from sai.knowledge.standing_grant import same_consent

        if consent_of(grant)["include"] == ALL:
            return None
        queue, (grants, given) = self.queue(), same_consent(self, grant)
        mine = {key for one in grants for key in queue.sent_under.get(one, ())}
        older = set(stored_list(grant) or ())
        after = {
            key
            for key, at in queue.queued_at.items()
            if given and at >= given and queue.items[key]["source_id"] not in older
        }
        left = held(self, grant, [queue.items[key]["source_id"] for key in after])
        after = {key for key in after if queue.items[key]["source_id"] not in left}
        ours = [queue.items[key] for key in queue.items if key in mine | after]
        return {item["source_id"] for item in ours if item["step"] != ORGANIZE}

    def _organize(self, item: dict[str, Any], guard: _Guard) -> tuple[str, str | None]:
        """One organise run under the standing grant, then Sai places what fits an existing region.

        Each batch's sources are marked asked once its answer arrives (_Guard) or is lost (_end_sent), so none is sent
        again by itself. A batch the grant or the provider stopped before it left goes back in line with the item. A
        source a pressed job took meanwhile is left to that job. What the job does not send is due after it.
        """
        models = route(self.core.router, prefer_mock=self.core.prefer_mock)[1][REFINE] or guard.grant["chains"][REFINE]
        try:
            return organise(self, guard, list(models))
        finally:
            self.core.library_reorg.place_unplaced()

    def _tell_grown(self, item: dict[str, Any], state: str) -> None:
        if item["step"] == GROWTH and state == DONE:
            self._grown = item["source_id"]
        waiting = [
            i
            for i in self.queue().pending()
            if i["step"] == GROWTH and (item["origin"] == "backfill" or i["origin"] != "backfill")
        ]
        if self.problem(GROWTH, queued=True) or not waiting:
            self._flush_grown()

    def _flush_grown(self) -> None:
        if self._grown:
            self.core.note_job("grow", True, self._grown, {"view": "city"})
            self._grown = None

    def _pause(self, item: dict[str, Any], state: str, reason: str | None, guard: _Guard) -> None:
        grant_id = guard.grant["id"]
        if guard.answered:
            self._lost_in_a_row = 0
        elif guard.lost:
            wait = min(LOST_WAIT_S * 2**self._lost_in_a_row, LOST_WAIT_CAP_S)
            self._lost_in_a_row += 1
            self._hold = (guard.lost, time.time() + wait, grant_id)
            return
        if state != PENDING or reason == "stopping":
            return
        if reason in ("token_budget", "cost_budget"):
            self._hold = (reason, None, grant_id)
        elif self.problem(item["step"]) is None:
            wait = BUSY_WAIT_S if reason in ("already_running", "queue_busy") else REFUSED_WAIT_S
            self._hold = (reason or "PROVIDER_ERROR", time.time() + wait, grant_id)

    @staticmethod
    def _text(segments: list[Any]) -> str:
        return "\n\n".join(s.text for s in segments if (getattr(s, "text", "") or "").strip())

    def _grow(self, item: dict[str, Any], guard: _Guard) -> tuple[str, str | None]:
        from sai.runtime import growth_parts

        sid = item["source_id"]
        if growth_parts.Grown(self).of(sid)[0]:  # also by a source with the same content, since this one was queued
            return DONE, None
        segments = self.library.segments(sid)
        text = self._text(segments)
        chain = route(self.core.router, prefer_mock=self.core.prefer_mock)[1][GROWTH] or guard.grant["chains"][GROWTH]
        if growth_parts.is_long(text):
            return growth_parts.grow(self, item, guard, segments, chain)
        source = self.library._find_source(sid)
        metadata = getattr(source, "metadata", None) or {}
        outcome = self.core.growth.from_activated_source(
            run_id=growth_parts.run_id_of(sid),
            text=text,
            source_ref=source_independence_key(metadata, sid),
            title=getattr(source, "title", None),
            authority=metadata.get("transcript_authority"),
            source_origin=(metadata.get("source_envelope") or {}).get("provider"),
            grant={"provider": guard.grant["provider"], "chain": chain},
            router=guard,
        )
        if outcome.ok and (outcome.ran or outcome.already_grown):
            return DONE, None
        if guard.lost:
            return UNCERTAIN, guard.lost
        if guard.answered:
            return FAILED, "unusable_answer"
        if guard.stopped or guard.refused:
            return PENDING, guard.stopped or guard.refused
        return (SKIPPED, "no_text") if outcome.ok else (FAILED, outcome.error)

    def _refine(self, item: dict[str, Any], guard: _Guard) -> tuple[str, str | None]:
        from sai.runtime import refine
        from sai.runtime.standing_runs import refine_outcome

        sid = item["source_id"]
        saved = refine.saved(self.library, sid)
        if saved is not None and not saved.get("partial"):
            return DONE, "as_is" if saved.get("mode") == refine.AS_IS else None
        live = route(self.core.router, prefer_mock=self.core.prefer_mock)[1]
        provider, models = guard.grant["provider"], live[REFINE] or guard.grant["chains"][REFINE]
        now = refine._window_chars(self.core.router, provider, models)
        result = refine.extract(
            self.library, guard, sid, provider=provider, models=list(models), window_chars=now, extra_calls=0
        )
        return refine_outcome(result, guard)


# sai/runtime/standing_runs.py imports the states and the guard from here.
__all__ = ["DONE", "FAILED", "PENDING", "SENT", "SKIPPED", "UNCERTAIN", "AutoGrowth", "Stopped", "_Guard"]

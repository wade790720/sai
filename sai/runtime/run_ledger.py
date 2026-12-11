"""Runtime events, run ownership, run history and outcomes.

SaiCore forwards to this service (SAI-274). It reads core state through `self.core` at call
time, so a test that swaps a core attribute or `core.handle` still takes effect.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from sai.errors import PersistenceError
from sai.models.call_log import CallLog
from sai.models.call_log import summarize as summarize_calls
from sai.models.secrets import scrub_secrets
from sai.runtime import learning
from sai.runtime.events import EntityRef, RuntimeEventType
from sai.runtime.outcome import OutcomeRecord
from sai.runtime.schema import RuntimeState, SaiRun
from sai.vocabulary import DEFAULT_WORKSPACE_ID

if TYPE_CHECKING:
    from sai.runtime.core import SaiCore


class RunLedger:
    def __init__(self, core: SaiCore) -> None:
        self.core = core

    def _emit_state(self, state: RuntimeState, **metadata: Any) -> None:
        self.core.state = state
        if self.core._on_state_change is not None:
            self.core._on_state_change(state, scrub_secrets(metadata))

    def _emit_event(
        self,
        run: SaiRun,
        event_type: RuntimeEventType,
        *,
        status: str | None = None,
        entity_ref: EntityRef | None = None,
        **safe_metadata: Any,
    ) -> None:
        self.core.events.emit(
            run_id=run.run_id,
            event_type=event_type,
            request_id=run.request_id,
            status=status,
            entity_ref=entity_ref,
            # AUDIT-CORR-001 F03: the stamp makes run ownership derivable from history after a restart.
            safe_metadata={**safe_metadata, "workspace_id": self.core.workspace_id},
            source="sai.runtime.SaiCore",
        )

    def note_event(self, about_id: str, event_type: RuntimeEventType, **safe_metadata: Any) -> None:
        """ACTIVITY-REAL-EVENTS: a fact outside any chat run (a highlight, a plan, a
        review, a growth pass) on the same feed Home reads. The id it is about
        is its run id; the workspace stamp keeps it visible to its owner only."""
        self.core.events.emit(
            run_id=about_id,
            event_type=event_type,
            status="ok",
            source="sai.runtime.SaiCore",
            safe_metadata={**safe_metadata, "workspace_id": self.core.workspace_id},
        )

    def note_job(self, kind: str, ok: bool, about_id: str, open_at: dict[str, Any]) -> None:
        """SAI-474: a background job ended. `open_at` names the screen that shows it (a view and an id), never content."""
        self.note_event(
            f"job:{kind}:{about_id}",
            RuntimeEventType.JOB_FINISHED,
            job=kind,
            result="done" if ok else "failed",
            open=open_at,
        )

    def job_events(self, limit: int = 20) -> list[dict[str, Any]]:
        """The latest job endings of this Workspace, oldest first. Read from the per-run index, which keeps full
        history, so an ending is not pushed out by the shared recent feed's other events."""
        done = RuntimeEventType.JOB_FINISHED.value
        store = self.core.events.store
        ends = [
            e
            for run in store.job_run_ids()
            if self._run_visible(run)
            for e in store.get_events_for_run(run)
            if e.event_type == done
        ]
        ends.sort(key=lambda e: e.timestamp)
        return [e.to_safe_dict() for e in ends[-limit:]]

    def watch_jobs(self, listener: Any) -> Any:
        """Calls `listener` with each new job ending of this Workspace; returns the call that stops it."""
        done = RuntimeEventType.JOB_FINISHED.value

        def on(event: Any) -> None:
            if event.event_type == done and self._run_visible(event.run_id):
                listener(event.to_safe_dict())

        self.core.events.subscribe(on)
        return lambda: self.core.events.unsubscribe(on)

    def _workspace_store_status(self) -> dict[str, Any]:
        """OQ-031: record counts of THIS Workspace only, filtered before counting.
        The shared files' line/file counters span every Workspace, so they are
        omitted; store health is the single `degraded` flag."""
        ws, every = self.core.workspace_id, 10**9

        def health(stats: dict[str, Any], **counts: Any) -> dict[str, Any]:
            bad = any(int(stats.get(k) or 0) for k in ("skipped_lines", "write_errors", "skipped_files"))
            return {"persistent": bool(stats.get("persistent", True)), "degraded": bad, **counts}

        runs = [r for r in self.core.events.store.list_run_ids(None) if self._run_visible(r)]
        integrity = [self.core.events.history_integrity(r)["status"] for r in runs]
        proposals = self.core.proposals.list_recent(every, workspace_id=ws)
        threads = self.core.conversations.list_threads(workspace_id=ws, limit=every)
        bundles = self.core.knowledge.list_bundles(scope_id=ws)
        history = self.core.events.store.stats()
        return {
            "runtime_history": {
                **health(history, runs_indexed=len(runs)),
                "history_persistence_degraded": bool(history.get("history_persistence_degraded")),
                "integrity_supported": True,
                "incomplete_runs": integrity.count("INCOMPLETE"),
                "unknown_runs": integrity.count("UNKNOWN"),
            },
            "memory_store": health(
                self.core.memory.stats(), records=len(self.core.memory.list_recent(every, workspace_id=ws))
            ),
            "outcomes": health(
                self.core.outcomes.stats(), outcomes=len(self.core.outcomes.list_recent(every, workspace_id=ws))
            ),
            "self_reviews": health(
                self.core.reviews.stats(), total=len(self.core.reviews.list_recent(every, workspace_id=ws))
            ),
            "adjustment_proposals": health(
                self.core.proposals.stats(),
                total=len(proposals),
                **{
                    s: sum(1 for p in proposals if p.status.lower() == s)
                    for s in ("proposed", "approved", "rejected", "applied")
                },
            ),
            "conversations": health(
                self.core.conversations.stats(),
                threads=len(threads),
                messages=sum(len(self.core.conversations.list_messages(t.id, workspace_id=ws)) for t in threads),
            ),
            "personal_context": health(
                self.core.personal_context.stats(),
                active_items=len(self.core.personal_context.list_active(workspace_id=ws, limit=every)),
            ),
            "workspace_knowledge": health(
                self.core.knowledge.stats(), bundles=len(bundles), sources=sum(len(b.sources) for b in bundles)
            ),
            "highlights": health(
                self.core.excerpts.stats(), active=len(self.core.excerpts.list(workspace_id=ws, limit=every))
            ),
            "daily": health(
                self.core.daily.stats(),
                plans=len(self.core.daily.list_plans(ws)),
                reviews=len(self.core.daily.list_reviews(ws)),
            ),
            "skills": health(self.core.skills.stats(), skills=len(self.core.skills.list(ws))),
            "capture": health(self.core.capture.stats(), paired=self.core.capture.pairing(ws) is not None),
        }

    def get_events_for_run(self, run_id: str) -> list[dict[str, Any]]:
        if not self._run_visible(run_id):
            return []
        return [e.to_safe_dict() for e in self.core.events.get_events_for_run(run_id)]

    def recent_events(self, limit: int = 100) -> list[dict[str, Any]]:
        """The recent feed, this Workspace's runs only, filtered before the limit."""
        return [e.to_safe_dict() for e in self._visible_recent_events()[-limit:]]

    def run_summary(self, run_id: str | None = None) -> dict[str, Any]:
        rid = run_id or (self.core.last_run.run_id if self.core.last_run else None)
        if not rid:
            return {}
        if not self._run_visible(rid):
            return {**self.core.events.run_summary(""), "run_id": rid}
        summary = self.core.events.run_summary(rid)
        calls = getattr(self.core.router, "calls", None)
        if isinstance(calls, CallLog):
            summary["model_calls"] = summarize_calls(calls.for_run(rid))
        return summary

    def record_outcome(
        self,
        run_id: str,
        *,
        outcome_type: str,
        feedback: str = "",
        result: str | None = None,
        rating: float | None = None,
        user_confirmed: bool = False,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Persist an Outcome for `run_id`, then attempt trust-gated learning.

        The Outcome is always stored, even when the run's history turns out
        to be untrustworthy, only learning generation (CASE/PATTERN) stops
        in that case (MVP-004 §4/§21).
        """
        self._assert_run_owned(run_id)
        outcome_type = str(outcome_type).strip().upper() or "SUCCESS"
        record = OutcomeRecord(
            run_id=run_id,
            workspace_id=self.core.workspace_id,
            outcome_type=outcome_type,
            result=result if result is not None else outcome_type,
            feedback=feedback or "",
            rating=rating,
            user_confirmed=bool(user_confirmed),
            metadata=dict(metadata or {}),
        )
        self.core.outcomes.append(record)

        history = self.core.events.history_integrity(run_id)
        trustworthy = history["status"] == "COMPLETE"
        run_summary = self.core.events.run_summary(run_id) if trustworthy else {}
        try:
            result_payload = learning.generate_learning_from_outcome(
                outcome=record,
                trustworthy=trustworthy,
                history_status=history["status"],
                run_summary=run_summary,
                memory=self.core.memory,
            )
        except PersistenceError as exc:
            # TRACK-A A9: the outcome is stored; the learning it owes is
            # recorded as pending on the same id, never silently dropped.
            reason = f"learning persistence failed: {type(exc).__name__}"
            try:
                record = self.core.outcomes.append(
                    replace(record, metadata={**record.metadata, "learning_pending": True})
                )
            except PersistenceError:
                reason = "outcome stored; pending flag not persisted"
            result_payload = {"learning_status": "PENDING", "reason": reason, "case_id": None, "pattern_id": None}
        return {"outcome": record.to_safe_dict(), **result_payload}

    def get_outcome(self, run_id: str) -> dict[str, Any] | None:
        record = self.core.outcomes.get_latest_for_run(run_id, workspace_id=self.core.workspace_id)
        return record.to_safe_dict() if record else None

    def run_workspace_id(self, run_id: str) -> str | None:
        """Which workspace a run belongs to, or None for a run that predates
        ownership stamping (legacy data must keep loading)."""
        for event in self.core.events.get_events_for_run(run_id):
            metadata = event.get("safe_metadata") if isinstance(event, dict) else event.safe_metadata
            owner = (metadata or {}).get("workspace_id")
            if owner:
                return str(owner)
        return None

    def _run_exists(self, run_id: str) -> bool:
        """A writable run has events: they carry its owner stamp. A finalization record
        alone has no owner, so a run whose events were all lost fails closed for every
        Workspace (MVP-004's untrustworthy-history Outcome still holds while events remain)."""
        return bool(self.core.events.get_events_for_run(run_id))

    def _assert_run_owned(self, run_id: str) -> None:
        """OQ-030: write only to an existing run of this Workspace. A missing and a
        foreign run raise the same error, so a write never reveals that a run exists."""
        if not self._run_visible(run_id):
            raise PermissionError("run not found")

    def _owns(self, owner: str | None) -> bool:
        """Read and write (OQ-030). Unstamped legacy data belongs to the default
        Workspace (conversation.py's row mapping), so any other one never sees it."""
        return (owner or DEFAULT_WORKSPACE_ID) == self.core.workspace_id

    def _run_visible(self, run_id: str) -> bool:
        """Reads and writes. Only surviving events prove a run and its owner; a run with
        none (an ownerless integrity record at most) is hidden from every Workspace (B1)."""
        return self._run_exists(run_id) and self._owns(self.run_workspace_id(run_id))

    def key_resolver(self) -> Any:
        """LIB-IDEAL-004: a KeyResolver over this Workspace's activated sources; staged ones by lookup."""
        from sai.knowledge.independence import KeyResolver

        sources = [
            src
            for bundle in self.core.knowledge.list_bundles(scope_id=self.core.workspace_id)
            for src in (getattr(bundle, "sources", None) or [])
        ]
        library = getattr(self.core, "library", None)
        return KeyResolver(sources, find=library._find_source if library is not None else None)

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
        for event in self.core.events.recent(None):
            if event.run_id not in visible:
                visible[event.run_id] = self._run_visible(event.run_id)
            if visible[event.run_id]:
                out.append(event)
        return out

    def _derive_core_status(self, run_id: str | None) -> dict[str, Any]:
        if run_id is None:
            own = self._visible_recent_events()
            if not own:
                return {"sai_core": "IDLE", "state": "IDLE", "from_events": False}
            run_id = own[-1].run_id
        return self.core.events.derive_core_status(run_id=run_id)

    def get_review(self, review_id: str) -> dict[str, Any] | None:
        record = self.core.reviews.get(review_id)
        return record.to_safe_dict() if record and record.workspace_id == self.core.workspace_id else None

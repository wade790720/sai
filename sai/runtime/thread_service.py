"""Chat threads: a turn inside a thread, its replay and status, and thread list, open, rename, delete.

SaiCore forwards to this service (SAI-274). It reads core state through `self.core` at call
time, so a test that swaps a core attribute or `core.handle` still takes effect.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from sai.cognition.universe import universe_id_for_workspace
from sai.errors import PersistenceError
from sai.models.call_log import post_turn_scope, skip_post_turn, stage_failed
from sai.runtime import turns
from sai.runtime.cognition_job import PHASE_ORDER
from sai.runtime.conversation import TITLE_MAX_CHARS, MessageRole, ThreadStatus, derive_title
from sai.runtime.local_dates import local_date
from sai.runtime.schema import SaiRequest, SaiResponse
from sai.runtime.session import ConversationSession
from sai.runtime.turn_finalize import _KEPT_WHEN_SET, _about_you_used, _portrait_used, _shown_retrieval

if TYPE_CHECKING:
    from sai.runtime.core import SaiCore


class ThreadService:
    def __init__(self, core: SaiCore) -> None:
        self.core = core

    def _visible_thread(self, thread_id: str) -> Any:
        thread = self.core.conversations.get_thread(thread_id)
        if thread is None or thread.workspace_id != self.core.workspace_id:
            return None
        if thread.status == ThreadStatus.DELETED.value:
            return None
        return thread

    def _sync_session_to_thread(self, thread_id: str, *, exclude_message_id: str | None = None) -> None:
        # RUNTIME-DURABILITY-001: a resumed turn rebuilds without its saved user message, which
        # handle() adds back once.
        if self.core.active_thread_id == thread_id and exclude_message_id is None:
            return
        session = self.core._sessions.get(thread_id)
        if session is None:
            session = ConversationSession(max_turns=self.core.session.max_turns)
            self.core._sessions[thread_id] = session
        session.clear()
        recent = self.core.conversations.list_messages(
            thread_id, workspace_id=self.core.workspace_id, limit=session.max_turns
        )
        for message in recent:
            if message.id == exclude_message_id:
                continue
            role = "user" if message.role == MessageRole.USER.value else "assistant"
            session.append(role, message.content, run_id=message.run_id)
        self.core.session = session
        self.core.active_thread_id = thread_id

    def chat(
        self,
        request: SaiRequest,
        *,
        thread_id: str | None = None,
        async_cognition: bool = False,
        client_turn_id: str | None = None,
        attachment_records: list[Any] | None = None,
    ) -> tuple[SaiResponse, dict[str, Any]]:
        """Run one turn inside a persistent thread.

        Without `thread_id` a new thread is started. With one, the thread is
        reopened: its recent tail rebuilds the session, then the turn is
        appended. Raises KeyError for an unknown or foreign-workspace thread
        so the caller can 404 rather than silently starting a new one.

        WORLD-001E.2: with `async_cognition` False, post-turn cognition runs inline. With
        True, a CognitionJob is enqueued durably and the call returns at once;
        response.metadata["cognition"] then carries {job_id, status} instead of
        {growth, world, domain_formation}, and a CognitionWorker processes the queue.

        RUNTIME-DURABILITY-001: with `client_turn_id`, every retry of the same
        send converges on one logical turn (sai.runtime.turns): an answer
        already saved is replayed with no model call and no new messages; a
        saved user message without an answer is resumed, never re-appended; a
        missing cognition job is enqueued once. A different payload under the
        same key raises TurnConflict. Without a key: exactly the old behavior.
        """
        if thread_id and self._visible_thread(thread_id) is None:
            raise KeyError(thread_id)
        if not client_turn_id:
            return self._run_turn(
                request, thread_id=thread_id, async_cognition=async_cognition, attachment_records=attachment_records
            )
        fp = turns.fingerprint(request)
        with turns.turn_lock(self.core.workspace_id, client_turn_id):
            user, assistant = turns.find_turn(
                self.core.conversations, self.core.workspace_id, client_turn_id, thread_id
            )
            if user is None:
                key = {
                    "client_turn_id": client_turn_id,
                    "turn_id": turns.new_turn_id(),
                    "turn_fingerprint": fp,
                    "turn_new_thread": not thread_id,
                }
                return self._run_turn(
                    request,
                    thread_id=thread_id,
                    async_cognition=async_cognition,
                    attachment_records=attachment_records,
                    key=key,
                )
            if user.metadata.get("turn_fingerprint") != fp:
                raise turns.TurnConflict()
            if self._visible_thread(user.thread_id) is None:
                raise KeyError(user.thread_id)
            if assistant is None:
                return self._run_turn(
                    request,
                    thread_id=user.thread_id,
                    async_cognition=async_cognition,
                    attachment_records=attachment_records,
                    resume=user,
                )
            return self._replay_turn(
                user, assistant, async_cognition=async_cognition, attachment_records=attachment_records
            )

    def _run_turn(
        self,
        request: SaiRequest,
        *,
        thread_id: str | None,
        async_cognition: bool,
        attachment_records: list[Any] | None = None,
        key: dict[str, Any] | None = None,
        resume: Any | None = None,
    ) -> tuple[SaiResponse, dict[str, Any]]:
        if thread_id:
            thread = self._visible_thread(thread_id)
            if thread is None:
                raise KeyError(thread_id)
        else:
            thread = self.core.conversations.create_thread(
                workspace_id=self.core.workspace_id, title=derive_title(request.input)
            )

        if resume is not None:
            user = resume
            key = {k: user.metadata.get(k) for k in ("client_turn_id", "turn_id")}
            self._sync_session_to_thread(thread.id, exclude_message_id=user.id)
        else:
            self._sync_session_to_thread(thread.id)
            attachments = (request.metadata or {}).get("attachments") or []
            sc = request.selected_context
            user = self.core.conversations.append_message(
                thread_id=thread.id,
                role=MessageRole.USER.value,
                content=request.input,
                workspace_id=self.core.workspace_id,
                # RUNTIME-CHAT-003A: safe summaries only, no bytes, no paths.
                metadata={
                    **({"attachments": attachments} if attachments else {}),
                    **({"about": {"type": sc.type, "id": sc.id, "label": sc.label}} if sc else {}),
                    **(key or {}),
                },
            )
        if attachment_records:
            self.core.attachments.mark_referenced(attachment_records, thread.id)

        # LIVING-004B: internal keys; the HTTP layer strips any client-supplied "_" key.
        request.metadata["_thread_id"] = thread.id
        if key:
            request.metadata["_client_turn_id"] = key.get("client_turn_id")
            request.metadata["_turn_id"] = key.get("turn_id")
        response = self.core.handle(request)

        # LIVING-004D: research findings never flow into Knowledge on their own.
        # A research turn runs no post-turn growth; proposing is an explicit act.
        research_turn = bool(response.metadata.get("research"))
        stopped = bool(response.metadata.get("stopped"))
        turn_id = key.get("turn_id") if key else None
        async_post = async_cognition and response.status != "error" and not research_turn and not stopped
        try:
            assistant = self.core.conversations.append_message(
                thread_id=thread.id,
                role=MessageRole.ASSISTANT.value,
                content=response.text,
                workspace_id=self.core.workspace_id,
                run_id=response.run_id,
                metadata={
                    "status": response.status,
                    "truncated": bool(response.metadata.get("truncated")),
                    "citations": list(response.metadata.get("citations") or []),
                    "candidates_used": list(response.metadata.get("candidates_used") or []),
                    **_about_you_used(response.metadata.get("about_you_used")),
                    **_portrait_used(response.metadata.get("portrait_used")),
                    # RUNTIME-CHAT-002: the message keeps its read receipt after a reload.
                    "read_sources": list(response.metadata.get("read_sources") or []),
                    # RUNTIME-CHAT-003B: the attachment read receipt, kept on reload.
                    "attachment_reads": list(response.metadata.get("attachment_reads") or []),
                    **_shown_retrieval(response.metadata.get("retrieval")),
                    **{k: response.metadata[k] for k in _KEPT_WHEN_SET if response.metadata.get(k)},
                    # RUNTIME-DURABILITY-001: the turn's key, and what a later retry
                    # needs to enqueue a missing job with the same inputs (never served).
                    **({"client_turn_id": key["client_turn_id"], "turn_id": key["turn_id"]} if key else {}),
                    "post_turn": (
                        "skipped_stopped"
                        if stopped
                        else ("async" if async_post else ("skipped_research" if research_turn else "inline"))
                    ),
                    **(
                        {
                            "post_turn_basis": list(response.metadata.get("knowledge_basis") or []),
                            "post_turn_provider": response.provider,
                        }
                        if key and async_post
                        else {}
                    ),
                },
            )
        except PersistenceError:
            # TRACK-A A8: handle() already emitted core.run.completed, and another RuntimeEvent would
            # break the integrity counts, so the integrity record is annotated instead.
            self.core.events.integrity_store.annotate(response.run_id, transcript_persisted=False)
            skip_post_turn(self.core.router, run_id=response.run_id, turn_id=turn_id)
            raise
        # Audit H5: the answer is durable now, and nothing below may report the send as failed.
        try:
            thread = self.core.conversations.update_thread(thread.id)
        except PersistenceError:
            pass

        job = None
        enqueue_failed = False
        if response.status == "error" or research_turn or stopped:
            skip_post_turn(self.core.router, run_id=response.run_id, turn_id=turn_id)
        else:
            if async_cognition:
                try:
                    job = self.core.cognition_jobs.enqueue(
                        run_id=response.run_id,
                        thread_id=thread.id,
                        workspace_id=self.core.workspace_id,
                        universe_id=universe_id_for_workspace(self.core.workspace_id),
                        user_text=request.input,
                        assistant_text=response.text,
                        knowledge_basis=response.metadata.get("knowledge_basis") or [],
                        provider=response.provider,
                        turn_id=turn_id,
                    )
                    response.metadata["cognition"] = {"job_id": job.id, "status": job.status}
                except PersistenceError:
                    enqueue_failed = True
                    skip_post_turn(self.core.router, run_id=response.run_id, turn_id=turn_id)
                    response.metadata["cognition"] = {"job_id": None, "status": "ENQUEUE_FAILED"}
            else:
                with post_turn_scope(self.core.router, run_id=response.run_id, turn_id=turn_id):
                    cognition = self.core.run_post_turn_cognition(
                        thread_id=thread.id,
                        run_id=response.run_id,
                        user_text=request.input,
                        assistant_text=response.text,
                        knowledge_basis=response.metadata.get("knowledge_basis") or [],
                        provider=response.provider,
                    )
                    if any((cognition.get(phase) or {}).get("error") for phase in PHASE_ORDER):
                        stage_failed(None)
                response.metadata.update(cognition)

        if key:
            response.metadata["turn"] = turns.turn_view(
                user, assistant, job, replayed=False, enqueue_failed=enqueue_failed
            )
        return response, thread.to_safe_dict()

    def _replay_turn(
        self, user: Any, assistant: Any, *, async_cognition: bool, attachment_records: list[Any] | None = None
    ) -> tuple[SaiResponse, dict[str, Any]]:
        thread = self._visible_thread(user.thread_id)
        if attachment_records:
            self.core.attachments.mark_referenced(attachment_records, thread.id)
        md = assistant.metadata
        tracked = md.get("post_turn") == "async" and md.get("status") != "error"
        job = None
        reused = False
        enqueue_failed = False
        if tracked:
            job = self.core.cognition_jobs.get_for_run(assistant.run_id, workspace_id=self.core.workspace_id)
            reused = job is not None
            if job is None and async_cognition:
                try:
                    job = self.core.cognition_jobs.enqueue(
                        run_id=assistant.run_id,
                        thread_id=thread.id,
                        workspace_id=self.core.workspace_id,
                        universe_id=universe_id_for_workspace(self.core.workspace_id),
                        user_text=user.content,
                        assistant_text=assistant.content,
                        knowledge_basis=list(md.get("post_turn_basis") or []),
                        provider=md.get("post_turn_provider"),
                        turn_id=md.get("turn_id"),
                    )
                except PersistenceError:
                    enqueue_failed = True
        metadata: dict[str, Any] = {
            "truncated": bool(md.get("truncated")),
            "citations": list(md.get("citations") or []),
            "candidates_used": list(md.get("candidates_used") or []),
            **_about_you_used(md.get("about_you_used")),
            **_portrait_used(md.get("portrait_used")),
            "read_sources": list(md.get("read_sources") or []),
            "attachment_reads": list(md.get("attachment_reads") or []),
            **_shown_retrieval(md.get("retrieval")),
            **{k: md[k] for k in _KEPT_WHEN_SET if md.get(k)},
            "turn": turns.turn_view(
                user, assistant, job, replayed=True, job_reused=reused, enqueue_failed=enqueue_failed
            ),
        }
        if tracked:
            metadata["cognition"] = {
                "job_id": job.id if job else None,
                "status": job.status if job else "ENQUEUE_FAILED",
            }
        response = SaiResponse(
            run_id=assistant.run_id or "",
            text=assistant.content,
            status=str(md.get("status") or "ok"),
            metadata=metadata,
            degraded=md.get("status") in ("degraded", "error"),
        )
        return response, thread.to_safe_dict()

    def turn_status(self, client_turn_id: str, thread_id: str | None = None) -> dict[str, Any] | None:
        """Read-only: where one logical turn stands (None if unknown here)."""
        if thread_id and self._visible_thread(thread_id) is None:
            return None
        user, assistant = turns.find_turn(self.core.conversations, self.core.workspace_id, client_turn_id, thread_id)
        if user is None or self._visible_thread(user.thread_id) is None:
            return None
        job = None
        if assistant is not None and assistant.run_id:
            job = self.core.cognition_jobs.get_for_run(assistant.run_id, workspace_id=self.core.workspace_id)
        return turns.turn_view(user, assistant, job, replayed=False)

    def together(self, offset_minutes: int) -> dict[str, Any]:
        """`since` is None while the Workspace holds none, so the UI shows no span rather than a made-up one."""
        from sai.knowledge.claims import _pc_chains

        threads = self.core.list_threads(limit=1_000_000)
        items = [
            chain[0].created_at
            for chain in _pc_chains(self.core.personal_context, self.core.workspace_id).values()
            if chain[-1].status == "active"
        ]
        stamps = [t["created_at"] for t in threads] + items + [self.core.library.earliest_shelved_at()]
        days = [d for d in (local_date(str(s), offset_minutes) for s in stamps if s) if d]
        today = (datetime.now(timezone.utc) + timedelta(minutes=offset_minutes)).date()
        return {
            "since": min(days).isoformat() if days else None,
            "today": today.isoformat(),
            "conversations": len(threads),
        }

    def list_threads(
        self, *, status: str | None = None, limit: int = 50, include_empty: bool = False
    ) -> list[dict[str, Any]]:
        """Threads with at least one message. `include_empty` is for diagnostics;
        the UI never asks for it."""
        wanted = limit or 0
        fetch = max(wanted * 4, 20) if wanted else 0
        seen = 0
        while True:
            threads = self.core.conversations.list_threads(
                workspace_id=self.core.workspace_id, status=status, limit=fetch
            )
            out: list[dict[str, Any]] = []
            for t in threads:
                count = self.core.conversations.message_count(t.id)
                if count == 0 and not include_empty:
                    continue
                out.append({**t.to_safe_dict(), "message_count": count})
                if wanted and len(out) >= wanted:
                    return out
            if not wanted or len(threads) <= seen or len(threads) < fetch:
                return out
            seen = len(threads)
            fetch *= 4

    def get_thread(self, thread_id: str, *, include_messages: bool = True) -> dict[str, Any] | None:
        thread = self._visible_thread(thread_id)
        if thread is None:
            return None
        payload: dict[str, Any] = {
            **thread.to_safe_dict(),
            "message_count": self.core.conversations.message_count(thread_id),
        }
        if include_messages:
            payload["messages"] = [
                m.to_public_dict()
                for m in self.core.conversations.list_messages(thread_id, workspace_id=self.core.workspace_id)
            ]
        return payload

    def list_thread_messages(self, thread_id: str, *, limit: int | None = None) -> list[dict[str, Any]] | None:
        thread = self._visible_thread(thread_id)
        if thread is None:
            return None
        return [
            m.to_public_dict()
            for m in self.core.conversations.list_messages(thread_id, workspace_id=self.core.workspace_id, limit=limit)
        ]

    def open_thread(self, thread_id: str) -> dict[str, Any] | None:
        """Reopen a thread: rebuild the bounded session from its tail."""
        thread = self._visible_thread(thread_id)
        if thread is None:
            return None
        self.core.active_thread_id = None
        self._sync_session_to_thread(thread_id)
        return self.get_thread(thread_id)

    def update_thread(self, thread_id: str, *, title: str | None = None, status: str | None = None) -> dict[str, Any]:
        if self._visible_thread(thread_id) is None:
            raise KeyError(thread_id)
        if title is not None:
            title = " ".join(title.split())[:TITLE_MAX_CHARS]
            if not title:
                raise ValueError("title must not be empty")
        updated = self.core.conversations.update_thread(thread_id, title=title, status=status, touch=False)
        return updated.to_safe_dict()

    def delete_thread(self, thread_id: str) -> dict[str, Any]:
        """Tombstone a thread so nothing can reach it again.

        The rows stay on disk (append-only store), but every read path treats a DELETED
        thread as absent. If it was the open thread, the bounded session is
        cleared too. The model must not keep talking about a conversation the
        user just deleted.
        """
        if self._visible_thread(thread_id) is None:
            raise KeyError(thread_id)
        updated = self.core.conversations.update_thread(thread_id, status=ThreadStatus.DELETED.value, touch=False)
        if self.core.active_thread_id == thread_id:
            self.core.session.clear()
            self.core.active_thread_id = None
        return updated.to_safe_dict()
